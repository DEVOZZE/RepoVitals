"""Tests for the Git process layer. They run real Git commands."""

import os
import subprocess

import pytest

from src import git_runner
from src.errors import GitCommandError, GitNotInstalledError
from src.git_runner import decode, git_environment, run_git, stream_git


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    path = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    return path


def test_run_git_returns_output_as_bytes(repo):
    result = run_git(repo, "rev-parse", "--is-inside-work-tree")
    assert result.ok
    assert result.stdout == b"true\n"
    assert result.stderr == ""


def test_run_git_returns_failures_instead_of_raising(repo):
    result = run_git(repo, "rev-parse", "--verify", "no-such-ref")
    assert not result.ok
    assert result.returncode != 0
    assert "Needed a single revision" in result.stderr  # In English.


def test_stream_git_yields_output(repo):
    with stream_git(repo, ["rev-parse", "--git-dir"]) as stdout:
        assert stdout.read().strip() == b".git"


def test_stream_git_reports_failure_after_the_block(repo):
    with pytest.raises(GitCommandError, match="git log failed in .*does not have"):
        with stream_git(repo, ["log"]) as stdout:
            stdout.read()


def test_stream_git_stops_git_when_the_block_is_left_early(repo, monkeypatch):
    started = []
    real_start = git_runner.start_git

    def spy(*args, **kwargs):
        started.append(real_start(*args, **kwargs))
        return started[-1]

    monkeypatch.setattr(git_runner, "start_git", spy)
    with pytest.raises(RuntimeError):
        with stream_git(repo, ["cat-file", "--batch"]):  # Waits for input.
            raise RuntimeError
    assert started[0].poll() is not None


def test_environment_cannot_redirect_git(monkeypatch):
    monkeypatch.setenv("GIT_DIR", "/elsewhere")
    monkeypatch.setenv("GIT_WORK_TREE", "/elsewhere")
    monkeypatch.setenv("KEEP_ME", "yes")
    env = git_environment()
    assert "GIT_DIR" not in env and "GIT_WORK_TREE" not in env
    assert env["KEEP_ME"] == "yes"
    assert env["LC_ALL"] == "C"


def test_git_that_cannot_start(tmp_path, monkeypatch):
    def broken(*args, **kwargs):
        raise PermissionError("not allowed")

    monkeypatch.setattr(git_runner.subprocess, "Popen", broken)
    with pytest.raises(GitNotInstalledError, match="could not be started"):
        run_git(tmp_path, "status")


def test_decode_never_uses_the_locale():
    assert decode("Jos\u00e9".encode("utf-8")) == "Jos\u00e9"
    assert decode(b"bad \xff byte") == "bad \ufffd byte"


def test_paths_with_spaces_need_no_quoting(tmp_path, repo):
    spaced = tmp_path / "with space"
    subprocess.run(["git", "init", "-q", str(spaced)], check=True)
    assert run_git(spaced, "rev-parse", "--git-dir").ok
