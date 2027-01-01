"""Tests for branch extraction. They build real throwaway repositories.

Remotes in these tests are other folders on disk, so nothing touches the
network. Git configuration from the user's machine is ignored.
"""

import os
import subprocess
from datetime import datetime, timezone

import pytest

from src import git_runner
from src.branch_parser import find_default_branch, get_branch_snapshot, resolve_branch
from src.errors import NotAGitRepositoryError, RefNotFoundError

DAY = 86400
T0 = 1_767_225_600  # 2026-01-01 00:00 UTC


@pytest.fixture(autouse=True)
def isolated_git(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Ada")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "ada@example.com")


def git(repo, *args, when=None):
    env = None
    if when is not None:
        stamp = f"@{when} +0000"
        env = {**os.environ, "GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp}
    result = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, check=True, env=env
    )
    return result.stdout.decode("utf-8").strip()


def commit(repo, message, when):
    git(repo, "commit", "-q", "--allow-empty", "-m", message, when=when)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    return path


@pytest.fixture
def branchy(repo):
    """main: 3 commits. feature/parser: 2 of its own, forked after 1. done: merged."""
    commit(repo, "one", T0)
    git(repo, "branch", "feature/parser")
    git(repo, "branch", "done")
    commit(repo, "two", T0 + DAY)
    commit(repo, "three", T0 + 2 * DAY)
    git(repo, "switch", "-q", "feature/parser")
    commit(repo, "f1", T0 + 3 * DAY)
    commit(repo, "f2", T0 + 4 * DAY)
    git(repo, "switch", "-q", "main")
    return repo


def by_name(snapshot):
    return {tip.name: tip for tip in snapshot.branches}


# --- Repository shapes --------------------------------------------------


def test_empty_repository(repo):
    snapshot = get_branch_snapshot(repo)
    assert snapshot.branches == ()
    assert snapshot.head.branch == "refs/heads/main"
    assert snapshot.head.is_unborn and not snapshot.head.is_detached
    assert snapshot.default_branch is None and snapshot.base is None
    assert snapshot.remotes == ()
    assert not snapshot.is_shallow


def test_single_branch_without_a_remote(repo):
    tip_hash = commit(repo, "only", T0)
    snapshot = get_branch_snapshot(repo)
    (tip,) = snapshot.branches
    assert tip.name == "refs/heads/main" and tip.kind == "branch"
    assert tip.commit == tip_hash and tip.is_head
    assert tip.commit_count == 1
    assert tip.committed_at == datetime(2026, 1, 1, tzinfo=timezone.utc)
    # The base is never compared with itself.
    assert tip.ahead is None and tip.behind is None
    assert snapshot.base == "refs/heads/main"
    assert snapshot.remotes == ()


def test_ahead_behind_and_counts(branchy):
    tips = by_name(get_branch_snapshot(branchy))
    feature = tips["refs/heads/feature/parser"]
    assert (feature.commit_count, feature.ahead, feature.behind) == (3, 2, 2)
    done = tips["refs/heads/done"]
    assert (done.commit_count, done.ahead, done.behind) == (1, 0, 2)
    assert tips["refs/heads/main"].commit_count == 3
    assert tips["refs/heads/main"].is_head


def test_explicit_base_changes_the_comparison(branchy):
    snapshot = get_branch_snapshot(branchy, base="feature/parser")
    assert snapshot.base == "refs/heads/feature/parser"
    main = by_name(snapshot)["refs/heads/main"]
    assert (main.ahead, main.behind) == (2, 2)


def test_unknown_base_is_an_error(branchy):
    with pytest.raises(RefNotFoundError, match="no-such-branch"):
        get_branch_snapshot(branchy, base="no-such-branch")


def test_detached_head(branchy):
    first = git(branchy, "rev-list", "--max-parents=0", "HEAD")
    git(branchy, "switch", "-q", "--detach", first)
    snapshot = get_branch_snapshot(branchy)
    assert snapshot.head.is_detached
    assert snapshot.head.commit == first and snapshot.head.branch is None
    assert not any(tip.is_head for tip in snapshot.branches)
    assert snapshot.base == "refs/heads/main"  # Found by name, not from HEAD.


def test_orphan_branch_with_no_commits_yet(branchy):
    git(branchy, "switch", "-q", "--orphan", "fresh")
    snapshot = get_branch_snapshot(branchy)
    assert snapshot.head.is_unborn and snapshot.head.branch == "refs/heads/fresh"
    assert "refs/heads/fresh" not in by_name(snapshot)


def test_not_a_repository(tmp_path):
    with pytest.raises(NotAGitRepositoryError):
        get_branch_snapshot(tmp_path)


@pytest.mark.parametrize(
    "name",
    [
        "feature/\u00fcn\u00efc\u00f6d\u00e9",
        "-starts-with-dash",
        "release/v1.0#hotfix@home",
        "deep/ly/nest.ed/name_with-symbols+$",
        "\u65e5\u672c\u8a9e/\U0001f680",
    ],
)
def test_unusual_branch_names(repo, name):
    commit(repo, "one", T0)
    git(repo, "update-ref", f"refs/heads/{name}", "HEAD")
    snapshot = get_branch_snapshot(repo, base=name)
    tip = by_name(snapshot)[f"refs/heads/{name}"]
    assert tip.short_name == name and tip.commit_count == 1
    assert snapshot.base == f"refs/heads/{name}"


def test_file_named_like_a_branch_is_not_confused_with_it(branchy):
    (branchy / "main").write_text("not a branch")
    (branchy / "done").write_text("not a branch")
    tips = by_name(get_branch_snapshot(branchy))
    assert tips["refs/heads/done"].behind == 2


# --- Remotes ------------------------------------------------------------


@pytest.fixture
def clone(branchy, tmp_path):
    path = tmp_path / "clone"
    subprocess.run(
        ["git", "clone", "-q", str(branchy), str(path)], check=True, capture_output=True
    )
    return path


def test_clone_has_remote_tracking_branches_and_default(clone):
    snapshot = get_branch_snapshot(clone)
    names = set(by_name(snapshot))
    assert {
        "refs/remotes/origin/main",
        "refs/remotes/origin/feature/parser",
        "refs/remotes/origin/done",
    } <= names
    # The origin/HEAD alias is used for the default, not listed as a branch.
    assert "refs/remotes/origin/HEAD" not in names
    assert snapshot.default_branch == "refs/heads/main"
    assert snapshot.default_source == "remote HEAD"
    assert snapshot.remotes == ("origin",)
    remote_feature = by_name(snapshot)["refs/remotes/origin/feature/parser"]
    assert remote_feature.kind == "remote"
    assert (remote_feature.ahead, remote_feature.behind) == (2, 2)


def test_remote_tracking_base(clone):
    snapshot = get_branch_snapshot(clone, base="origin/feature/parser")
    assert snapshot.base == "refs/remotes/origin/feature/parser"


def test_remote_tracking_data_is_not_refreshed(branchy, clone):
    """New commits on the remote are invisible until the user fetches."""
    before = by_name(get_branch_snapshot(clone))["refs/remotes/origin/main"].commit
    commit(branchy, "four", T0 + 9 * DAY)
    after = by_name(get_branch_snapshot(clone))["refs/remotes/origin/main"].commit
    assert after == before


def test_unreachable_remote_is_never_contacted(branchy, tmp_path, monkeypatch):
    git(branchy, "remote", "add", "upstream", str(tmp_path / "does-not-exist"))
    commands = []
    real_start = git_runner.start_git

    def spy(repo, args, stderr):
        commands.append(args[0])
        return real_start(repo, args, stderr)

    monkeypatch.setattr(git_runner, "start_git", spy)
    snapshot = get_branch_snapshot(branchy)
    assert snapshot.remotes == ("upstream",)
    assert not {"fetch", "pull", "push", "ls-remote", "remote update"} & set(commands)
    assert set(commands) <= {"rev-parse", "for-each-ref", "symbolic-ref", "config",
                             "rev-list", "remote"}


def test_analysis_changes_nothing(clone):
    def state():
        return git(clone, "for-each-ref", "--format=%(refname) %(objectname)")

    before = state()
    get_branch_snapshot(clone)
    assert state() == before


def test_shallow_clone_is_reported(branchy, tmp_path):
    path = tmp_path / "shallow"
    subprocess.run(
        ["git", "clone", "-q", "--depth", "1", branchy.as_uri(), str(path)],
        check=True, capture_output=True,
    )
    snapshot = get_branch_snapshot(path)
    assert snapshot.is_shallow
    assert by_name(snapshot)["refs/heads/main"].commit_count == 1


# --- Pure helpers -------------------------------------------------------


def test_resolve_branch_prefers_local_and_accepts_full_names():
    known = ["refs/heads/main", "refs/remotes/main", "refs/remotes/origin/main"]
    assert resolve_branch("main", known) == "refs/heads/main"
    assert resolve_branch("origin/main", known) == "refs/remotes/origin/main"
    assert resolve_branch("refs/remotes/main", known) == "refs/remotes/main"
    with pytest.raises(RefNotFoundError):
        resolve_branch("refs/tags/v1", known)


@pytest.mark.parametrize(
    "branches, aliases, init, expected",
    [
        # A remote's HEAD wins, mapped to the local branch if there is one.
        (["refs/heads/dev", "refs/remotes/origin/dev", "refs/heads/main"],
         {"refs/remotes/origin/HEAD": "refs/remotes/origin/dev"}, None,
         ("refs/heads/dev", "remote HEAD")),
        # Without a local copy, the remote-tracking branch is the default.
        (["refs/heads/x", "refs/remotes/origin/trunk"],
         {"refs/remotes/origin/HEAD": "refs/remotes/origin/trunk"}, None,
         ("refs/remotes/origin/trunk", "remote HEAD")),
        # origin is preferred over other remotes; remote names may hold "/".
        (["refs/remotes/a/b/one", "refs/remotes/origin/two"],
         {"refs/remotes/a/b/HEAD": "refs/remotes/a/b/one",
          "refs/remotes/origin/HEAD": "refs/remotes/origin/two"}, None,
         ("refs/remotes/origin/two", "remote HEAD")),
        # The remote is "a/b", so its branch "one" is the local "one".
        (["refs/heads/one", "refs/heads/b/one", "refs/remotes/a/b/one"],
         {"refs/remotes/a/b/HEAD": "refs/remotes/a/b/one"}, None,
         ("refs/heads/one", "remote HEAD")),
        # An alias to a deleted branch is ignored.
        (["refs/heads/main"], {"refs/remotes/origin/HEAD": "refs/remotes/origin/gone"},
         None, ("refs/heads/main", "conventional name")),
        (["refs/heads/trunk", "refs/heads/main"], {}, "trunk",
         ("refs/heads/trunk", "init.defaultBranch")),
        (["refs/heads/master", "refs/heads/dev"], {}, "trunk",
         ("refs/heads/master", "conventional name")),
        (["refs/heads/dev"], {}, None, ("refs/heads/dev", "only branch")),
        (["refs/heads/dev", "refs/heads/qa"], {}, None, (None, None)),
        ([], {}, None, (None, None)),
    ],
)
def test_find_default_branch(branches, aliases, init, expected):
    assert find_default_branch(branches, aliases, init) == expected
