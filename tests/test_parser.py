"""Tests for package metadata and the Git parser.

The Git tests build real throwaway repositories, so they need Git installed.
"""

import errno
import importlib
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

import src
from src import git_parser, git_runner
from src.git_parser import (
    GitCommandError,
    GitNotInstalledError,
    NotAGitRepositoryError,
    Person,
    Ref,
    RepositoryNotFoundError,
    get_commits,
    get_refs,
    iter_commits,
)


def test_package_exposes_semantic_version():
    assert re.fullmatch(r"\d+\.\d+\.\d+", src.__version__)


@pytest.mark.parametrize(
    "module",
    [
        "src.main", "src.git_parser", "src.git_runner", "src.models",
        "src.errors", "src.analyzer", "src.exporter",
        "src.branch_parser", "src.branch_analyzer",
    ],
)
def test_core_modules_are_importable(module):
    assert importlib.import_module(module) is not None


# --- Git parser ---------------------------------------------------------


def git(repo, *args, stdin=None):
    result = subprocess.run(
        ["git", "-C", str(repo), *args], input=stdin, capture_output=True, check=True
    )
    return result.stdout.decode("utf-8").strip()


def commit(repo, message, *args):
    """Create an empty commit from a UTF-8 message and return its hash."""
    git(
        repo, "commit", "--allow-empty", "--allow-empty-message",
        "--cleanup=verbatim", "-F", "-", *args, stdin=message.encode("utf-8"),
    )
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def workdir(tmp_path, monkeypatch):
    """A directory isolated from the user's Git config and other repos."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", f"Test {role.title()}")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", f"{role.lower()}@example.com")
        monkeypatch.setenv(f"GIT_{role}_DATE", "2024-01-02T03:04:05+05:30")
    path = tmp_path / "work"
    path.mkdir()
    return path


@pytest.fixture
def repo(workdir):
    git(workdir, "init", "-q", "-b", "main")
    return workdir


def test_commit_fields_are_extracted(repo):
    expected_hash = commit(repo, "feat: add parser\n\nFirst line.\n\nSecond.\n")

    [parsed] = get_commits(repo)

    assert parsed.hash == expected_hash
    assert parsed.author == Person("Test Author", "author@example.com")
    assert parsed.committer == Person("Test Committer", "committer@example.com")
    assert parsed.authored_at == datetime(
        2024, 1, 2, 3, 4, 5, tzinfo=timezone(timedelta(hours=5, minutes=30))
    )
    assert parsed.authored_at.utcoffset() == timedelta(hours=5, minutes=30)
    assert parsed.subject == "feat: add parser"
    assert parsed.body == "First line.\n\nSecond."
    assert parsed.message == "feat: add parser\n\nFirst line.\n\nSecond."
    assert parsed.is_root


def test_utc_dates_are_parsed(repo, monkeypatch):
    monkeypatch.setenv("GIT_AUTHOR_DATE", "2024-01-02T03:04:05+00:00")
    commit(repo, "utc")
    assert get_commits(repo)[0].authored_at == datetime(
        2024, 1, 2, 3, 4, 5, tzinfo=timezone.utc
    )


def test_unrepresentable_date_becomes_none():
    assert git_parser._parse_date("2024-01-02T03:04:05+518:00") is None


def test_multiple_commits_are_newest_first_with_parents(repo):
    hashes = [commit(repo, f"commit {n}") for n in range(3)]

    commits = get_commits(repo)

    assert [c.hash for c in commits] == hashes[::-1]
    assert [c.parents for c in commits] == [(hashes[1],), (hashes[0],), ()]


def test_merge_commit_and_all_refs(repo):
    base = commit(repo, "base")
    git(repo, "switch", "-q", "-c", "feature")
    feature = commit(repo, "feature")
    git(repo, "switch", "-q", "main")
    main_tip = commit(repo, "main work")

    assert feature not in {c.hash for c in iter_commits(repo)}
    assert {c.hash for c in iter_commits(repo, all_refs=True)} == {
        base, feature, main_tip,
    }

    git(repo, "merge", "-q", "--no-ff", "-m", "merge", "feature")
    merge = get_commits(repo)[0]
    assert merge.is_merge
    assert merge.parents == (main_tip, feature)


def test_author_and_committer_identities_and_dates_differ(repo, monkeypatch):
    # As after a rebase or a patch applied by someone else.
    monkeypatch.setenv("GIT_AUTHOR_DATE", "2024-01-02T03:04:05-08:00")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "Rebaser")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "rebaser@example.com")
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2024-03-04T05:06:07+09:00")
    commit(repo, "rebased")

    [parsed] = get_commits(repo)

    assert parsed.author == Person("Test Author", "author@example.com")
    assert parsed.committer == Person("Rebaser", "rebaser@example.com")
    assert parsed.authored_at == datetime(
        2024, 1, 2, 3, 4, 5, tzinfo=timezone(timedelta(hours=-8))
    )
    assert parsed.committed_at == datetime(
        2024, 3, 4, 5, 6, 7, tzinfo=timezone(timedelta(hours=9))
    )
    assert parsed.committed_at.utcoffset() == timedelta(hours=9)


def test_octopus_merge_keeps_every_parent_in_order(repo):
    commit(repo, "base")
    tips = []
    for name in ("one", "two", "three"):
        git(repo, "switch", "-q", "-c", name, "main")
        tips.append(commit(repo, name))
    git(repo, "switch", "-q", "main")
    main_tip = commit(repo, "main work")
    git(repo, "merge", "-q", "--no-ff", "-m", "octopus", *("one", "two", "three"))

    merge = get_commits(repo)[0]

    assert merge.is_merge and not merge.is_root
    assert merge.parents == (main_tip, *tips)


@pytest.mark.parametrize(
    "subject",
    [
        "pipes | and , commas ; %H %x00 %n",
        "quotes \" ' ` and back\\slash \\n $(echo hi) && rm",
        "caf\u00e9 \u65e5\u672c\u8a9e \U0001f680",
        "tab\there and \x1b[31mescape\x1e\x1f",
        "",
    ],
)
def test_special_characters_do_not_shift_fields(repo, subject):
    commit(repo, "before")
    expected_hash = commit(repo, subject)
    commit(repo, "after")

    commits = get_commits(repo)

    assert [c.subject for c in commits] == ["after", subject, "before"]
    assert commits[1].hash == expected_hash
    assert commits[1].body == ""


def test_non_ascii_author(repo, monkeypatch):
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Jos\u00e9 M\u00fcller | Dev")
    commit(repo, "hello")
    assert get_commits(repo)[0].author.name == "Jos\u00e9 M\u00fcller | Dev"


def test_user_config_does_not_change_the_result(repo):
    commit(repo, "caf\u00e9")
    expected = get_commits(repo)
    git(repo, "config", "color.ui", "always")
    git(repo, "config", "log.showSignature", "true")
    git(repo, "config", "log.decorate", "full")
    git(repo, "config", "i18n.logOutputEncoding", "ISO-8859-1")
    assert get_commits(repo) == expected


def test_inherited_git_dir_is_ignored(repo, tmp_path, monkeypatch):
    commit(repo, "wanted")
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "elsewhere"))
    assert [c.subject for c in iter_commits(repo)] == ["wanted"]


def test_subdirectory_and_bare_repository(repo, tmp_path):
    expected_hash = commit(repo, "one")
    (repo / "sub").mkdir()
    bare = tmp_path / "bare.git"
    git(repo, "clone", "-q", "--bare", str(repo), str(bare))
    assert get_commits(repo / "sub")[0].hash == expected_hash
    assert get_commits(str(bare))[0].hash == expected_hash


@pytest.mark.parametrize("all_refs", [False, True])
def test_empty_repository_has_no_commits(repo, all_refs):
    assert get_commits(repo, all_refs=all_refs) == []


def test_large_history_streams_and_can_stop_early(repo):
    count = 5000
    git(
        repo, "fast-import", "--quiet",
        stdin=b"".join(
            b"commit refs/heads/main\n"
            b"committer Bulk <bulk@example.com> %d +0000\n"
            b"data <<END\ncommit %d\nEND\n\n" % (1700000000 + n, n)
            for n in range(count)
        ),
    )

    commits = get_commits(repo)
    assert len({c.hash for c in commits}) == count
    assert [c.subject for c in commits] == [
        f"commit {n}" for n in reversed(range(count))
    ]

    stream = iter_commits(repo)
    assert next(stream).subject == f"commit {count - 1}"
    stream.close()


def test_invalid_paths(workdir):
    a_file = workdir / "file.txt"
    a_file.write_text("x")
    for bad in (workdir / "missing", a_file, ""):
        with pytest.raises(RepositoryNotFoundError):
            iter_commits(bad)


def test_inaccessible_path(workdir, monkeypatch):
    def deny(self, **kwargs):
        raise PermissionError(errno.EACCES, "Permission denied")

    monkeypatch.setattr(git_parser.Path, "stat", deny)
    with pytest.raises(RepositoryNotFoundError, match="Could not access .*denied"):
        iter_commits(workdir)


def test_directory_that_is_not_a_repository(workdir):
    with pytest.raises(NotAGitRepositoryError):
        iter_commits(workdir)


def test_git_not_installed(workdir, monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError("git")

    monkeypatch.setattr(git_runner.subprocess, "Popen", missing)
    with pytest.raises(GitNotInstalledError):
        iter_commits(workdir)


def test_corrupt_history_raises_instead_of_truncating(repo):
    first = commit(repo, "first")
    commit(repo, "second")
    blob = repo / ".git" / "objects" / first[:2] / first[2:]
    blob.chmod(0o644)
    blob.unlink()
    with pytest.raises(GitCommandError, match="git log failed"):
        get_commits(repo)


# --- Refs ---------------------------------------------------------------


def refs_by_name(repo):
    return {ref.name: ref for ref in get_refs(repo)}


def test_branches_and_the_checked_out_one(repo):
    first = commit(repo, "first")
    git(repo, "branch", "feature/login")
    second = commit(repo, "second")

    refs = get_refs(repo)

    assert refs == [
        Ref("refs/heads/feature/login", first, first),
        Ref("refs/heads/main", second, second, is_head=True),
    ]
    assert [(r.kind, r.short_name) for r in refs] == [
        ("branch", "feature/login"), ("branch", "main"),
    ]


def test_non_ascii_branch_names(repo):
    tip = commit(repo, "first")
    names = ["caf\u00e9", "line\u2028separator", "next\u0085line"]
    for name in names:
        git(repo, "branch", name)
    short_names = [ref.short_name for ref in get_refs(repo)]
    assert sorted(short_names) == sorted([*names, "main"])
    assert {ref.commit for ref in get_refs(repo)} == {tip}


def test_detached_head_marks_no_branch(repo):
    commit(repo, "first")
    git(repo, "switch", "-q", "--detach")
    assert not any(ref.is_head for ref in get_refs(repo))


def test_lightweight_and_annotated_tags_lead_to_the_commit(repo):
    tip = commit(repo, "release")
    git(repo, "tag", "light")
    git(repo, "tag", "-a", "v1.0", "-m", "Version 1.0")
    tag_object = git(repo, "rev-parse", "refs/tags/v1.0")

    refs = refs_by_name(repo)

    assert refs["refs/tags/light"] == Ref("refs/tags/light", tip, tip)
    assert refs["refs/tags/v1.0"] == Ref("refs/tags/v1.0", tag_object, tip)
    assert tag_object != tip
    assert refs["refs/tags/v1.0"].kind == "tag"


def test_tag_that_does_not_lead_to_a_commit(repo):
    commit(repo, "first")
    blob = git(repo, "hash-object", "-w", "--stdin", stdin=b"data")
    git(repo, "tag", "a-file", blob)
    assert refs_by_name(repo)["refs/tags/a-file"] == Ref("refs/tags/a-file", blob, None)


def test_remote_branches_and_the_remote_head_alias(repo, tmp_path):
    tip = commit(repo, "shared")
    clone = tmp_path / "clone"
    git(repo, "clone", "-q", str(repo), str(clone))

    refs = refs_by_name(clone)

    assert refs["refs/heads/main"].is_head
    remote = refs["refs/remotes/origin/main"]
    assert (remote.kind, remote.short_name, remote.commit) == ("remote", "origin/main", tip)
    assert not remote.is_head
    alias = refs["refs/remotes/origin/HEAD"]
    assert alias.symbolic_target == "refs/remotes/origin/main"
    assert alias.commit == tip


def test_other_refs_are_listed_as_other(repo):
    commit(repo, "first")
    (repo / "file.txt").write_text("work in progress")
    git(repo, "stash", "push", "-q", "--include-untracked")
    assert refs_by_name(repo)["refs/stash"].kind == "other"


def test_bare_repository_refs(repo, tmp_path):
    tip = commit(repo, "one")
    bare = tmp_path / "bare.git"
    git(repo, "clone", "-q", "--bare", str(repo), str(bare))
    assert get_refs(bare) == [Ref("refs/heads/main", tip, tip, is_head=True)]


def test_empty_repository_has_no_refs(repo):
    assert get_refs(repo) == []


def test_refs_ignore_user_config(repo):
    commit(repo, "first")
    git(repo, "tag", "v1")
    expected = get_refs(repo)
    git(repo, "config", "color.ui", "always")
    git(repo, "config", "tag.sort", "-refname")
    git(repo, "config", "branch.sort", "-refname")
    assert get_refs(repo) == expected


def test_refs_of_an_invalid_path(workdir):
    with pytest.raises(RepositoryNotFoundError):
        get_refs(workdir / "missing")
    with pytest.raises(NotAGitRepositoryError):
        get_refs(workdir)
