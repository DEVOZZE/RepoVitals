"""Insight computation layer.

Responsibility: take the records produced by ``git_parser`` (see ``models``)
and derive insights such as commit totals, contributor activity and commit
frequency.

This module never calls Git directly. It works only on parsed data, which
keeps it fast, deterministic, and easy to unit test.

Conventions shared by every metric:

- Dates are *author* dates, converted to UTC before they are compared or
  grouped, so the result does not depend on who runs the analysis or where.
- Commits without a usable date count towards totals and contributors, but
  are left out of every time-based metric.
- A contributor is identified by email, ignoring case, or by name when there
  is no email. Commits with neither are grouped under ``UNKNOWN_AUTHOR``,
  which is never counted as a contributor.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from .models import Commit, Person

UNKNOWN_AUTHOR = "Unknown"

Period = Literal["day", "week", "month"]


@dataclass(frozen=True, slots=True)
class ContributorCommits:
    """How many commits one contributor authored.

    ``name`` is the spelling used most often. ``is_known`` is false only for
    the group of commits that carry no author information.
    """

    name: str
    email: str
    commits: int
    is_known: bool = True


@dataclass(frozen=True, slots=True)
class PeriodCommits:
    """How many commits were authored in the period beginning at ``start``."""

    start: date
    commits: int


@dataclass(frozen=True, slots=True)
class RepositoryAnalysis:
    """Every metric for one repository. Dates are in UTC."""

    total_commits: int
    undated_commits: int
    contributor_count: int
    contributors: tuple[ContributorCommits, ...]
    most_active: tuple[ContributorCommits, ...]
    first_commit_at: datetime | None
    latest_commit_at: datetime | None
    average_commits_per_day: float
    commits_by_month: tuple[PeriodCommits, ...]


def analyze_commits(commits: Iterable[Commit]) -> RepositoryAnalysis:
    """Compute every metric. An empty history gives zeros and ``None`` dates."""
    commits = list(commits)
    dates = commit_dates(commits)
    contributors = count_commits_by_contributor(commits)
    return RepositoryAnalysis(
        total_commits=len(commits),
        undated_commits=len(commits) - len(dates),
        contributor_count=count_contributors(contributors),
        contributors=tuple(contributors),
        most_active=tuple(find_most_active(contributors)),
        first_commit_at=min(dates, default=None),
        latest_commit_at=max(dates, default=None),
        average_commits_per_day=average_commits_per_day(dates),
        commits_by_month=tuple(commit_frequency(dates, "month")),
    )


# --- Contributors -------------------------------------------------------


def count_commits_by_contributor(
    commits: Iterable[Commit],
) -> list[ContributorCommits]:
    """Count commits per author, most commits first, then by name.

    Commits without author information form one entry with ``is_known`` false,
    so the counts always add up to the total number of commits.
    """
    # Identity -> how often each (name, email) spelling was used.
    spellings: dict[tuple[str, str], Counter[tuple[str, str]]] = {}
    for commit in commits:
        author = commit.author
        spelling = (author.name.strip(), author.email.strip())
        spellings.setdefault(_identity(author), Counter())[spelling] += 1

    result = []
    for (kind, _), counter in spellings.items():
        # Prefer a spelling that has a name over one that is only an email.
        name, email = max(counter, key=lambda s: (bool(s[0]), counter[s]))
        result.append(
            ContributorCommits(
                name=name or email or UNKNOWN_AUTHOR,
                email=email,
                commits=counter.total(),
                is_known=kind != "unknown",
            )
        )
    return sorted(result, key=lambda c: (-c.commits, c.name.casefold(), c.email))


def count_contributors(contributors: Iterable[ContributorCommits]) -> int:
    """Count the distinct known contributors."""
    return sum(c.is_known for c in contributors)


def find_most_active(
    contributors: Iterable[ContributorCommits],
) -> list[ContributorCommits]:
    """Return the known contributor with the most commits.

    The list has several entries when there is a tie, and none when no
    contributor is known.
    """
    known = [c for c in contributors if c.is_known]
    top = max((c.commits for c in known), default=0)
    return [c for c in known if c.commits == top]


def _identity(author: Person) -> tuple[str, str]:
    email = author.email.strip().casefold()
    if email:
        return ("email", email)
    name = author.name.strip().casefold()
    if name:
        return ("name", name)
    return ("unknown", "")


# --- Time ---------------------------------------------------------------


def commit_dates(commits: Iterable[Commit]) -> list[datetime]:
    """Return the UTC author date of every commit that has a usable one."""
    dates = (_to_utc(commit.authored_at) for commit in commits)
    return [d for d in dates if d is not None]


def average_commits_per_day(dates: Sequence[datetime]) -> float:
    """Average over every calendar day from the first commit to the latest.

    Both end days count, so a history that fits in one day covers one day.
    ``dates`` must be in UTC, as returned by ``commit_dates``.
    """
    if not dates:
        return 0.0
    days = (max(dates).date() - min(dates).date()).days + 1
    return len(dates) / days


def commit_frequency(
    dates: Iterable[datetime], period: Period = "month"
) -> list[PeriodCommits]:
    """Count commits per day, week (from Monday) or month, oldest first.

    Periods without commits are included with a count of zero, so gaps in
    activity stay visible. ``dates`` must be in UTC, as returned by
    ``commit_dates``.
    """
    counts = Counter(_period_start(d.date(), period) for d in dates)
    if not counts:
        return []
    current, last = min(counts), max(counts)
    result = [PeriodCommits(current, counts[current])]
    while current < last:
        current = _next_period(current, period)
        result.append(PeriodCommits(current, counts[current]))
    return result


def _to_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.utcoffset() is None:
        # astimezone() would silently assume the timezone of this computer.
        return value.replace(tzinfo=timezone.utc)
    try:
        return value.astimezone(timezone.utc)
    except OverflowError:  # The very edge of the years 1 to 9999.
        return None


def _period_start(day: date, period: Period) -> date:
    if period == "day":
        return day
    if period == "week":
        return day - timedelta(days=day.weekday())
    if period == "month":
        return day.replace(day=1)
    raise ValueError(f"Unknown period: {period!r}")


def _next_period(start: date, period: Period) -> date:
    if period == "month":
        # 31 days after the 1st is always somewhere in the next month.
        return (start + timedelta(days=31)).replace(day=1)
    return start + timedelta(days=7 if period == "week" else 1)


# --- Report -------------------------------------------------------------


def format_summary(
    analysis: RepositoryAnalysis,
    *,
    repository: str | None = None,
    max_contributors: int = 10,
    max_months: int = 12,
) -> str:
    """Render the analysis as plain text sections, shortening long lists.

    ``repository`` is an optional label, such as a path, shown at the top.
    """
    lines = ["RepoVitals Repository Analysis"]
    if repository is not None:
        lines.append(f"Repository: {_printable(repository)}")
    lines += [
        "",
        "Overview",
        f"  Total Commits: {analysis.total_commits}",
        f"  Contributors: {analysis.contributor_count}",
        f"  Most Active Contributor: {_format_most_active(analysis.most_active)}",
        "",
        "Activity",
        f"  First Commit: {_format_date(analysis.first_commit_at)}",
        f"  Latest Commit: {_format_date(analysis.latest_commit_at)}",
        "  Average Commits Per Day: "
        f"{_format_average(analysis.average_commits_per_day)}",
    ]
    if analysis.undated_commits:
        lines.append(
            f"  Commits Without a Usable Date: {analysis.undated_commits}"
            " (not in time-based metrics)"
        )

    if analysis.contributors:
        lines += ["", "Commits by Contributor"]
        shown = analysis.contributors[:max_contributors]
        lines += [f"  {_printable(c.name)}: {c.commits}" for c in shown]
        hidden = len(analysis.contributors) - len(shown)
        if hidden:
            lines.append(f"  ... and {hidden} more")

    months = analysis.commits_by_month
    if months:
        shown_months = months[max(len(months) - max_months, 0) :]
        title = "Commits by Month"
        if len(shown_months) < len(months):
            title += f" (latest {len(shown_months)} of {len(months)})"
        lines += ["", title]
        lines += [f"  {m.start:%Y-%m}: {m.commits}" for m in shown_months]

    return "\n".join(lines)


def _format_most_active(tied: Sequence[ContributorCommits]) -> str:
    if not tied:
        return "N/A"
    text = f"{_printable(tied[0].name)} ({_plural(tied[0].commits, 'commit')}"
    if len(tied) > 1:
        text += f", tied with {_plural(len(tied) - 1, 'other')}"
    return text + ")"


def _format_date(value: datetime | None) -> str:
    return f"{value:%Y-%m-%d %H:%M} UTC" if value else "N/A"


def _format_average(value: float) -> str:
    # A quiet repository should not look like one with no commits at all.
    return "less than 0.01" if 0 < value < 0.01 else f"{value:.2f}"


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def _printable(text: str) -> str:
    # Names come from the repository and could hold terminal escape codes.
    return "".join(ch if ch.isprintable() else "?" for ch in text)
