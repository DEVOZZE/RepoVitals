"""Tests for package metadata, the CLI argument parser and the Git parser.

The Git tests build real throwaway repositories, so they need Git installed.
"""

import importlib
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

import src
from src import git_parser
from src.git_parser import (
    GitCommandError,
    GitNotInstalledError,
    NotAGitRepositoryError,
    Person,
    RepositoryNotFoundError,
    get_commits,
    iter_commits,
)
from src.main import PROG, build_parser, main


def test_package_exposes_semantic_version():
    assert re.fullmatch(r"\d+\.\d+\.\d+", src.__version__)


@pytest.mark.parametrize("module", ["src.main", "src.git_parser", "src.analyzer"])
def test_core_modules_are_importable(module):
    assert importlib.import_module(module) is not None


def test_parser_uses_repovitals_program_name():
    assert build_parser().prog == PROG


def test_version_flag_prints_version_and_exits_cleanly(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"{PROG} {src.__version__}"


def test_no_arguments_prints_help_and_succeeds(capsys):
    assert main([]) == 0
    assert f"usage: {PROG}" in capsys.readouterr().out


def test_unknown_argument_exits_with_usage_error(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--not-a-real-flag"])
    assert exc.value.code == 2
    assert "unrecognized arguments" in capsys.readouterr().err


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


def test_directory_that_is_not_a_repository(workdir):
    with pytest.raises(NotAGitRepositoryError):
        iter_commits(workdir)


def test_git_not_installed(workdir, monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError("git")

    monkeypatch.setattr(git_parser.subprocess, "Popen", missing)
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
