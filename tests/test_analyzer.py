"""Tests for the analytics engine.

Almost everything here uses hand-built commits, so no Git is needed. Only the
command-line tests at the end read a real repository.
"""

import subprocess
from datetime import date, datetime, timedelta, timezone

import pytest

from src.analyzer import (
    UNKNOWN_AUTHOR,
    ContributorCommits,
    PeriodCommits,
    analyze_commits,
    average_commits_per_day,
    commit_dates,
    commit_frequency,
    count_commits_by_contributor,
    count_contributors,
    find_most_active,
    format_summary,
)
from src.git_parser import Commit, Person
from src.main import main

UTC = timezone.utc
IST = timezone(timedelta(hours=5, minutes=30))
PST = timezone(timedelta(hours=-8))


def make_commit(name="Ada", email="ada@example.com", at=datetime(2024, 1, 1, tzinfo=UTC)):
    person = Person(name, email)
    return Commit(
        hash="0" * 40, parents=(), author=person, authored_at=at,
        committer=person, committed_at=at, subject="", body="",
    )


def utc(*args):
    return datetime(*args, tzinfo=UTC)


# --- Contributors -------------------------------------------------------


def test_contributors_are_counted_and_sorted():
    commits = [
        make_commit("Zed", "zed@example.com"),
        make_commit("Bob", "bob@example.com"),
        make_commit(),
        make_commit(),
    ]
    assert count_commits_by_contributor(commits) == [
        ContributorCommits("Ada", "ada@example.com", 2),
        ContributorCommits("Bob", "bob@example.com", 1),
        ContributorCommits("Zed", "zed@example.com", 1),
    ]


def test_same_email_is_one_contributor_with_the_most_used_name():
    commits = [
        make_commit("ada", "Ada@Example.com"),
        make_commit("Ada Lovelace"),
        make_commit("Ada Lovelace"),
    ]
    [ada] = count_commits_by_contributor(commits)
    assert (ada.name, ada.commits) == ("Ada Lovelace", 3)


def test_same_name_with_different_emails_stays_separate():
    commits = [make_commit("Sam", "sam@a.com"), make_commit("Sam", "sam@b.com")]
    assert count_contributors(count_commits_by_contributor(commits)) == 2


def test_partly_missing_author_information():
    commits = [
        make_commit("", "bot@example.com"),
        make_commit("No Email", ""),
        make_commit("no email", "  "),
    ]
    result = count_commits_by_contributor(commits)
    assert [(c.name, c.commits, c.is_known) for c in result] == [
        ("No Email", 2, True),
        ("bot@example.com", 1, True),
    ]


def test_a_real_name_is_preferred_over_a_missing_one():
    commits = [make_commit(name=""), make_commit(name=""), make_commit(name="Ada")]
    [ada] = count_commits_by_contributor(commits)
    assert (ada.name, ada.commits) == ("Ada", 3)


def test_unknown_authors_are_listed_but_are_not_contributors():
    commits = [make_commit("", ""), make_commit(" ", ""), make_commit()]
    result = count_commits_by_contributor(commits)

    assert result[0] == ContributorCommits(UNKNOWN_AUTHOR, "", 2, is_known=False)
    assert sum(c.commits for c in result) == len(commits)
    assert count_contributors(result) == 1
    assert [c.name for c in find_most_active(result)] == ["Ada"]


def test_a_person_named_unknown_is_still_a_contributor():
    result = count_commits_by_contributor([make_commit(UNKNOWN_AUTHOR, "u@example.com")])
    assert count_contributors(result) == 1


def test_most_active_reports_ties():
    contributors = [
        ContributorCommits("Ada", "", 3),
        ContributorCommits("Bob", "", 3),
        ContributorCommits("Cy", "", 1),
    ]
    assert find_most_active(contributors) == contributors[:2]
    assert find_most_active([]) == []


# --- Time ---------------------------------------------------------------


def test_dates_are_converted_to_utc_and_missing_ones_skipped():
    commits = [
        make_commit(at=datetime(2024, 1, 2, 3, 0, tzinfo=IST)),
        make_commit(at=None),
        make_commit(at=datetime(2024, 1, 1, 20, 0, tzinfo=PST)),
    ]
    dates = commit_dates(commits)
    assert dates == [utc(2024, 1, 1, 21, 30), utc(2024, 1, 2, 4, 0)]
    assert all(d.tzinfo is UTC for d in dates)


def test_naive_dates_are_read_as_utc():
    naive = datetime(2024, 1, 1, 12, 0)
    assert commit_dates([make_commit(at=naive)]) == [utc(2024, 1, 1, 12, 0)]


def test_date_that_does_not_fit_in_utc_is_skipped():
    edge = datetime(9999, 12, 31, 23, 0, tzinfo=PST)
    assert commit_dates([make_commit(at=edge)]) == []


@pytest.mark.parametrize(
    "dates, expected",
    [
        ([], 0.0),
        ([utc(2024, 1, 1)], 1.0),
        ([utc(2024, 1, 1, 1), utc(2024, 1, 1, 23)], 2.0),
        # Two minutes apart, but on two calendar days.
        ([utc(2024, 1, 1, 23, 59), utc(2024, 1, 2, 0, 1)], 1.0),
        # Order must not matter: Git history is not sorted by author date.
        ([utc(2024, 1, 10), utc(2024, 1, 1), utc(2024, 1, 5)], 0.3),
    ],
)
def test_average_commits_per_day(dates, expected):
    assert average_commits_per_day(dates) == pytest.approx(expected)


def test_frequency_by_day_fills_gaps():
    dates = [utc(2024, 3, 1), utc(2024, 2, 28, 9), utc(2024, 2, 28, 10)]
    assert commit_frequency(dates, "day") == [
        PeriodCommits(date(2024, 2, 28), 2),
        PeriodCommits(date(2024, 2, 29), 0),
        PeriodCommits(date(2024, 3, 1), 1),
    ]


def test_frequency_by_week_starts_on_monday():
    # Sunday, then the Monday right after it.
    assert commit_frequency([utc(2024, 1, 7), utc(2024, 1, 8)], "week") == [
        PeriodCommits(date(2024, 1, 1), 1),
        PeriodCommits(date(2024, 1, 8), 1),
    ]


def test_frequency_by_month_crosses_years_and_short_months():
    result = commit_frequency([utc(2023, 12, 31), utc(2024, 3, 31)], "month")
    assert [(p.start, p.commits) for p in result] == [
        (date(2023, 12, 1), 1),
        (date(2024, 1, 1), 0),
        (date(2024, 2, 1), 0),
        (date(2024, 3, 1), 1),
    ]


@pytest.mark.parametrize("period", ["day", "week", "month"])
def test_frequency_edge_cases(period):
    assert commit_frequency([], period) == []
    assert len(commit_frequency([utc(1, 1, 1)], period)) == 1
    assert len(commit_frequency([utc(9999, 12, 31)], period)) == 1


def test_unknown_period_is_rejected():
    with pytest.raises(ValueError, match="year"):
        commit_frequency([utc(2024, 1, 1)], "year")


# --- Whole analysis and report ------------------------------------------


def test_analysis_combines_every_metric():
    commits = [
        make_commit(at=utc(2024, 1, 4)),
        make_commit("Bob", "bob@example.com", at=None),
        # 1 February in India, but still 31 January in UTC.
        make_commit(at=datetime(2024, 2, 1, 2, 0, tzinfo=IST)),
        make_commit(at=utc(2024, 1, 2)),
    ]
    result = analyze_commits(iter(commits))

    assert result.total_commits == 4
    assert result.undated_commits == 1
    assert result.contributor_count == 2
    assert [c.name for c in result.most_active] == ["Ada"]
    assert result.first_commit_at == utc(2024, 1, 2)
    assert result.latest_commit_at == utc(2024, 1, 31, 20, 30)
    assert result.average_commits_per_day == pytest.approx(3 / 30)
    assert result.commits_by_month == (PeriodCommits(date(2024, 1, 1), 3),)


def test_summary():
    commits = [
        make_commit(at=utc(2024, 1, 1, 9, 5)),
        make_commit(at=utc(2024, 1, 2)),
        make_commit("Bob", "bob@example.com", at=utc(2024, 1, 2, 10)),
    ]
    assert format_summary(analyze_commits(commits)) == (
        "RepoVitals Repository Analysis\n"
        "\n"
        "Total Commits: 3\n"
        "Contributors: 2\n"
        "Most Active Contributor: Ada (2 commits)\n"
        "First Commit: 2024-01-01 09:05 UTC\n"
        "Latest Commit: 2024-01-02 10:00 UTC\n"
        "Average Commits Per Day: 1.50\n"
        "\n"
        "Commits by Contributor\n"
        "  Ada: 2\n"
        "  Bob: 1\n"
        "\n"
        "Commits by Month\n"
        "  2024-01: 3"
    )


def test_summary_of_an_empty_history():
    assert format_summary(analyze_commits([])) == (
        "RepoVitals Repository Analysis\n"
        "\n"
        "Total Commits: 0\n"
        "Contributors: 0\n"
        "Most Active Contributor: N/A\n"
        "First Commit: N/A\n"
        "Latest Commit: N/A\n"
        "Average Commits Per Day: 0.00"
    )


def test_summary_shortens_long_lists_and_mentions_special_cases():
    commits = [make_commit(f"P{n}", f"p{n}@example.com") for n in range(3)]
    commits.append(make_commit("P0", "p0@example.com", at=utc(2025, 1, 1)))
    commits.append(make_commit("P1", "p1@example.com", at=None))
    text = format_summary(analyze_commits(commits), max_contributors=1, max_months=2)

    assert "Most Active Contributor: P0 (2 commits, tied with 1 other)" in text
    assert "Commits Without a Usable Date: 1" in text
    assert "  P0: 2\n  ... and 2 more" in text
    assert "Commits by Month (latest 2 of 13)\n  2024-12: 0\n  2025-01: 1" in text


def test_summary_does_not_round_a_low_average_to_zero():
    commits = [make_commit(at=utc(2000, 1, 1)), make_commit(at=utc(2020, 1, 1))]
    text = format_summary(analyze_commits(commits))
    assert "Average Commits Per Day: less than 0.01" in text


def test_summary_neutralizes_terminal_escape_codes():
    text = format_summary(analyze_commits([make_commit("\x1b[31mEve")]))
    assert "\x1b" not in text
    assert "?[31mEve" in text


# --- Command line -------------------------------------------------------


def test_analyze_command_reads_a_real_repository(tmp_path, capsys):
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    subprocess.run(
        ["git", "-C", str(tmp_path), "fast-import", "--quiet"],
        input=(
            b"commit refs/heads/main\n"
            b"committer Ada <ada@example.com> 1704067200 +0530\ndata 0\n"
            # Git allows both the name and the email to be empty.
            b"commit refs/heads/main\n"
            b"committer <> 1704153600 +0000\ndata 0\n"
        ),
        check=True,
    )
    assert main(["analyze", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "Total Commits: 2" in out
    assert "Contributors: 1" in out
    assert "First Commit: 2024-01-01 00:00 UTC" in out
    assert "  Unknown: 1" in out


def test_analyze_command_reports_a_bad_path(tmp_path, capsys):
    assert main(["analyze", str(tmp_path / "missing")]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Path does not exist" in captured.err
