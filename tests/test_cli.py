"""Tests for the command-line interface: arguments, output and exit codes."""

import subprocess
import sys
from pathlib import Path

import pytest

import src
from src import main as cli
from src.git_parser import GitNotInstalledError
from src.main import PROG, build_parser, main

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def repo(tmp_path):
    """An empty repository, in a folder whose name contains a space."""
    path = tmp_path / "my repo"
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    return path


def add_commits(repo):
    subprocess.run(
        ["git", "-C", str(repo), "fast-import", "--quiet"],
        input=(
            b"commit refs/heads/main\n"
            b"committer Ada <ada@example.com> 1704067200 +0530\ndata 0\n"
            # Git allows both the name and the email to be empty.
            b"commit refs/heads/main\n"
            b"committer <> 1704153600 +0000\ndata 0\n"
        ),
        check=True,
    )


# --- Arguments ----------------------------------------------------------


def test_parser_uses_repovitals_program_name():
    assert build_parser().prog == PROG


def test_version_flag_prints_version_and_exits_cleanly(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"{PROG} {src.__version__}"


def test_help_describes_usage_examples_and_exit_codes(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    for text in (f"usage: {PROG}", "repository", "examples:", "exit codes:"):
        assert text in out


def test_no_arguments_prints_help_and_succeeds(capsys):
    assert main([]) == 0
    assert f"usage: {PROG}" in capsys.readouterr().out


@pytest.mark.parametrize("argv", [["--not-a-real-flag"], ["one", "two"]])
def test_invalid_arguments_exit_with_usage_error(argv, capsys):
    with pytest.raises(SystemExit) as exc:
        main(argv)
    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "unrecognized arguments" in captured.err


# --- Analysis -----------------------------------------------------------


def test_report_for_a_real_repository(repo, capsys):
    add_commits(repo)
    assert main([str(repo)]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert f"Repository: {repo.resolve()}" in captured.out
    assert "Total Commits: 2" in captured.out
    assert "Contributors: 1" in captured.out
    assert "First Commit: 2024-01-01 00:00 UTC" in captured.out
    assert "  Unknown: 1" in captured.out


def test_relative_path_is_shown_in_full(repo, capsys, monkeypatch):
    monkeypatch.chdir(repo)
    assert main(["."]) == 0
    assert f"Repository: {repo.resolve()}" in capsys.readouterr().out


def test_empty_repository_is_not_an_error(repo, capsys):
    assert main([str(repo)]) == 0
    assert "Total Commits: 0" in capsys.readouterr().out


# --- Errors -------------------------------------------------------------


def assert_fails(argv, message, capsys):
    assert main(argv) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith(f"{PROG}: error: ")
    assert message in captured.err


def test_unusable_paths_are_reported(tmp_path, capsys, monkeypatch):
    # Keeps Git from finding a repository above the temporary directory.
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    file = tmp_path / "file.txt"
    file.touch()
    assert_fails([str(tmp_path / "missing")], "Path does not exist", capsys)
    assert_fails([str(file)], "Path is not a directory", capsys)
    assert_fails([str(tmp_path)], "Not a Git repository", capsys)
    assert_fails([""], "Repository path is empty", capsys)


def test_missing_git_is_reported(capsys, monkeypatch):
    def fail(path):
        raise GitNotInstalledError("Git was not found.")

    monkeypatch.setattr(cli, "get_commits", fail)
    assert_fails(["."], "Git was not found.", capsys)


def test_ctrl_c_exits_without_a_traceback(capsys, monkeypatch):
    def interrupt(path):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "get_commits", interrupt)
    assert main(["."]) == 130
    assert capsys.readouterr().err == f"{PROG}: interrupted\n"


def test_exit_code_reaches_the_shell(tmp_path):
    result = subprocess.run(
        [sys.executable, "-m", "src.main", str(tmp_path / "missing")],
        cwd=PROJECT_ROOT, capture_output=True, text=True,
    )
    assert result.returncode == 1
    assert "Path does not exist" in result.stderr
    assert "Traceback" not in result.stderr
