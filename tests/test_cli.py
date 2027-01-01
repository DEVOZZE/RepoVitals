"""Tests for the command-line interface: arguments, output and exit codes."""

import json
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


# --- Branches -----------------------------------------------------------


def test_branch_report_is_added_only_when_asked_for(repo, capsys):
    add_commits(repo)
    assert main([str(repo)]) == 0
    normal = capsys.readouterr().out
    assert "Branch Analysis" not in normal

    assert main([str(repo), "--branches", "--stale-days", "30"]) == 0
    out = capsys.readouterr().out
    assert out.startswith(normal.rstrip("\n") + "\n\nBranch Analysis\n")
    assert "  Total Local Branches: 1" in out
    assert "  Current Branch: main" in out
    assert "(no commits in 30 days)" in out
    assert "  Remotes: none" in out


def test_branch_report_for_an_empty_repository(repo, capsys):
    assert main([str(repo), "--branches"]) == 0
    assert "  Current Branch: main (no commits yet)" in capsys.readouterr().out


def test_unknown_base_fails_before_anything_is_exported(repo, tmp_path, capsys):
    add_commits(repo)
    target = tmp_path / "report.json"
    argv = [str(repo), "--branches", "--base", "nope", "--export", str(target)]
    assert_fails(argv, "No local or remote-tracking branch named 'nope'", capsys)
    assert not target.exists()


@pytest.mark.parametrize(
    "argv, message",
    [
        ([".", "--base", "main"], "--base requires --branches"),
        ([".", "--stale-days", "9"], "--stale-days requires --branches"),
        ([".", "--branches", "--stale-days", "0"], "must be at least 1"),
        ([".", "--branches", "--stale-days", "soon"], "not a whole number"),
    ],
)
def test_invalid_branch_arguments_are_usage_errors(argv, message, capsys):
    with pytest.raises(SystemExit) as exc:
        main(argv)
    assert exc.value.code == 2
    assert message in capsys.readouterr().err


# --- Export -------------------------------------------------------------


def test_export_writes_json_and_keeps_the_normal_report(repo, tmp_path, capsys):
    add_commits(repo)
    assert main([str(repo)]) == 0
    normal = capsys.readouterr().out

    target = tmp_path / "my report.json"
    assert main([str(repo), "--export", str(target)]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert captured.out == f"{normal}\nJSON report written to: {target.resolve()}\n"

    report = json.loads(target.read_bytes())
    assert report["repository"] == {"name": "my repo", "path": str(repo.resolve())}
    assert report["summary"]["total_commits"] == len(report["commits"]) == 2
    # The offset recorded by Git is kept for individual commits.
    assert report["commits"][1]["authored_at"] == "2024-01-01T05:30:00+05:30"


def test_export_of_an_empty_repository(repo, tmp_path):
    target = tmp_path / "report.json"
    assert main([str(repo), "--export", str(target)]) == 0
    report = json.loads(target.read_bytes())
    assert report["summary"]["total_commits"] == 0
    assert report["commits"] == []


def test_export_round_trips_contributors_and_unusual_messages(repo, tmp_path):
    messages = [
        'quotes " \' and back\\slash \\n',
        "caf\u00e9 \u65e5\u672c\u8a9e \U0001f680",
        "tab\there \x1b[31mescape\u2028",
        "</script> {\"json\": null}\n\nbody line 1\n\nbody line 2",
        "",
    ]
    authors = ["Jos\u00e9 <jose@example.com>", "Ada <ada@example.com>"]
    stream = b""
    for n, message in enumerate(messages):
        data = message.encode("utf-8")
        stream += b"commit refs/heads/main\ncommitter %s %d +0000\ndata %d\n%s\n" % (
            authors[n % 2].encode("utf-8"), 1704067200 + n, len(data), data,
        )
    subprocess.run(
        ["git", "-C", str(repo), "fast-import", "--quiet"], input=stream, check=True
    )

    target = tmp_path / "report.json"
    assert main([str(repo), "--export", str(target)]) == 0
    report = json.loads(target.read_bytes())

    exported = [
        c["subject"] + ("\n\n" + c["body"] if c["body"] else "")
        for c in reversed(report["commits"])
    ]
    assert exported == messages
    assert [(c["name"], c["commits"]) for c in report["contributors"]] == [
        ("Jos\u00e9", 3), ("Ada", 2),
    ]


def test_export_replaces_an_existing_file_only_with_force(repo, tmp_path, capsys):
    target = tmp_path / "report.json"
    target.write_text("precious")
    argv = [str(repo), "--export", str(target)]
    assert_fails(argv, "already exists", capsys)
    assert target.read_text() == "precious"

    assert main([*argv, "--force"]) == 0
    assert json.loads(target.read_bytes())["commits"] == []


def test_export_to_an_unusable_path_is_reported(repo, tmp_path, capsys):
    missing = tmp_path / "missing" / "report.json"
    assert_fails([str(repo), "--export", str(missing)], "does not exist", capsys)
    assert_fails([str(repo), "--export", str(tmp_path)], "is a directory", capsys)
    assert_fails([str(repo), "--export", ""], "Export path is empty", capsys)


def test_failed_analysis_does_not_create_an_export(tmp_path, capsys):
    target = tmp_path / "report.json"
    argv = [str(tmp_path / "missing"), "--export", str(target)]
    assert_fails(argv, "Path does not exist", capsys)
    assert not target.exists()


@pytest.mark.parametrize(
    "argv, message",
    [
        (["--export", "report.json"], "--export requires a repository"),
        ([".", "--force"], "--force requires --export"),
        ([".", "--export"], "expected one argument"),
    ],
)
def test_incomplete_export_arguments_are_usage_errors(argv, message, capsys):
    with pytest.raises(SystemExit) as exc:
        main(argv)
    assert exc.value.code == 2
    assert message in capsys.readouterr().err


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


def test_reader_that_stops_early_is_not_an_error(repo):
    process = subprocess.Popen(
        [sys.executable, "-m", "src.main", str(repo)],
        cwd=PROJECT_ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    process.stdout.close()  # What `head` does, but without the timing.
    with process.stderr:
        assert process.stderr.read() == b""
    assert process.wait() == 0


@pytest.mark.skipif(not Path("/dev/full").exists(), reason="needs /dev/full")
def test_output_that_cannot_be_written_is_reported(repo):
    with open("/dev/full", "w") as full:
        result = subprocess.run(
            [sys.executable, "-m", "src.main", str(repo)],
            cwd=PROJECT_ROOT, stdout=full, stderr=subprocess.PIPE, text=True,
        )
    assert result.returncode == 1
    assert "Could not print the report: No space left" in result.stderr
    assert "Exception ignored" not in result.stderr
