"""Tests for the JSON export layer.

Everything here uses hand-built commits, so no Git is needed. Exports of real
repositories are covered in ``test_cli.py``.
"""

import errno
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from src import exporter
from src.analyzer import analyze_commits
from src.exporter import SCHEMA_VERSION, ExportError, build_report, write_report
from src.git_parser import Commit, Person

IST = timezone(timedelta(hours=5, minutes=30))
ADA = Person("Ada", "ada@example.com")
BOB = Person("Bob", "bob@example.com")


def make_commit(author=ADA, at=datetime(2024, 1, 1, 3, 0, tzinfo=IST), **fields):
    values = dict(
        hash="a" * 40, parents=(), author=author, authored_at=at,
        committer=BOB, committed_at=at, subject="subject", body="",
    )
    return Commit(**(values | fields))


def report_for(*commits, repository=Path("project")):
    return build_report(analyze_commits(commits), commits, repository)


# --- Structure ----------------------------------------------------------


def test_complete_report():
    ada = {"name": "Ada", "email": "ada@example.com", "commits": 1, "is_known": True}
    commit = make_commit(parents=("b" * 40, "c" * 40), body="details")
    assert report_for(commit) == {
        "schema_version": SCHEMA_VERSION,
        "repository": {"name": "project", "path": "project"},
        "summary": {
            "total_commits": 1,
            "undated_commits": 0,
            "contributor_count": 1,
            "most_active_contributors": [ada],
            "first_commit_at": "2023-12-31T21:30:00+00:00",
            "latest_commit_at": "2023-12-31T21:30:00+00:00",
        },
        "contributors": [ada],
        "commit_frequency": {
            "average_per_day": 1.0,
            "by_month": [{"month": "2023-12", "commits": 1}],
        },
        "commits": [
            {
                "hash": "a" * 40,
                "parents": ["b" * 40, "c" * 40],
                "author": {"name": "Ada", "email": "ada@example.com"},
                "authored_at": "2024-01-01T03:00:00+05:30",
                "committer": {"name": "Bob", "email": "bob@example.com"},
                "committed_at": "2024-01-01T03:00:00+05:30",
                "subject": "subject",
                "body": "details",
            }
        ],
    }


def test_empty_history_keeps_every_key():
    empty, full = report_for(), report_for(make_commit())
    assert empty.keys() == full.keys()
    assert empty["summary"] == {
        "total_commits": 0,
        "undated_commits": 0,
        "contributor_count": 0,
        "most_active_contributors": [],
        "first_commit_at": None,
        "latest_commit_at": None,
    }
    assert empty["commit_frequency"] == {"average_per_day": 0.0, "by_month": []}
    assert empty["contributors"] == empty["commits"] == []


def test_several_contributors_with_a_tie():
    cy = Person("Cy", "cy@example.com")
    report = report_for(*map(make_commit, [ADA, BOB, cy, BOB, ADA]))
    assert [(c["name"], c["commits"]) for c in report["contributors"]] == [
        ("Ada", 2), ("Bob", 2), ("Cy", 1),
    ]
    tied = report["summary"]["most_active_contributors"]
    assert [c["name"] for c in tied] == ["Ada", "Bob"]


def test_unusable_dates_become_null():
    report = report_for(make_commit(at=None))
    assert report["commits"][0]["authored_at"] is None
    assert report["commits"][0]["committed_at"] is None
    assert report["summary"]["undated_commits"] == 1


# --- Writing ------------------------------------------------------------


def test_file_is_readable_utf8_and_round_trips(tmp_path):
    report = report_for(make_commit(subject="caf\u00e9 \U0001f680 \"\\ \x00\x1b"))
    target = tmp_path / "report.json"
    assert write_report(report, target) == target.resolve()

    text = target.read_bytes().decode("utf-8")
    assert json.loads(text) == report
    assert "caf\u00e9 \U0001f680" in text
    assert text.startswith('{\n  "schema_version"')
    assert text.endswith("}\n")


def test_repository_path_that_is_not_valid_utf8(tmp_path):
    # How Python represents the byte 0xFF in a file name on Linux.
    report = report_for(repository=Path("bad\udcff"))
    target = write_report(report, tmp_path / "report.json")
    assert json.loads(target.read_bytes()) == report


def test_relative_path_is_resolved_from_the_current_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert write_report({}, "report.json") == (tmp_path / "report.json").resolve()


def test_existing_file_needs_overwrite(tmp_path):
    target = tmp_path / "report.json"
    target.write_text("a much longer text than the report")
    with pytest.raises(ExportError, match="already exists"):
        write_report({}, target)
    assert target.read_text() == "a much longer text than the report"

    write_report({}, target, overwrite=True)
    assert target.read_text() == "{}\n"


@pytest.mark.parametrize("overwrite", [False, True])
def test_unusable_paths(tmp_path, overwrite):
    for path, message in [
        ("", "path is empty"),
        (tmp_path, "is a directory"),
        (tmp_path / "missing" / "report.json", "folder does not exist"),
    ]:
        with pytest.raises(ExportError, match=message):
            write_report({}, path, overwrite=overwrite)
    assert list(tmp_path.iterdir()) == []


def test_file_name_that_is_too_long(tmp_path):
    with pytest.raises(ExportError, match="Could not write"):
        write_report({}, tmp_path / ("a" * 300 + ".json"))


def test_permission_error_is_reported(tmp_path, monkeypatch):
    def deny(*args, **kwargs):
        raise PermissionError(errno.EACCES, "Permission denied")

    monkeypatch.setattr(exporter, "open", deny, raising=False)
    with pytest.raises(ExportError, match="Could not write .*Permission denied"):
        write_report({}, tmp_path / "report.json")


def test_failed_write_leaves_no_partial_file(tmp_path, monkeypatch):
    def open_full_disk(*args):
        file = open(*args)

        class FullDisk:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                file.close()

            def write(self, data):
                file.write(data[:1])
                raise OSError(errno.ENOSPC, "No space left on device")

            close = file.close

        return FullDisk()

    monkeypatch.setattr(exporter, "open", open_full_disk, raising=False)
    target = tmp_path / "report.json"
    with pytest.raises(ExportError, match="No space left"):
        write_report({}, target)
    assert not target.exists()


def test_data_that_is_not_json_does_not_touch_the_file(tmp_path):
    target = tmp_path / "report.json"
    target.write_text("old")
    with pytest.raises(TypeError):
        write_report({"date": datetime(2024, 1, 1)}, target, overwrite=True)
    assert target.read_text() == "old"
