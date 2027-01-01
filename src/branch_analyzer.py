"""Branch analysis.

Responsibility: interpret a ``BranchSnapshot`` built by ``branch_parser``:
which branches are stale, which are merged into the base branch, what is
checked out, and how to show it in the terminal.

Like ``analyzer``, this module never calls Git. ``now`` can be passed in, so
every result can be tested with hand-built snapshots and fixed dates.

Conventions:

- A branch's last activity is the committer date of its tip commit, in UTC.
- A branch is stale when its last activity is at least ``stale_days`` whole
  days before ``now``. A branch without a usable date, or with a date in the
  future, is not stale: there is no evidence that it is.
- A branch is merged into the base when it has no commits the base lacks
  (``ahead == 0``). A branch merged by squashing or rebasing still has its
  own commits, so it is reported as not merged.
- Remote-tracking branches describe the remote as of the last fetch.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from .analyzer import _printable
from .models import BranchSnapshot, BranchTip, DefaultSource, ref_short_name

DEFAULT_STALE_DAYS = 90


@dataclass(frozen=True, slots=True)
class BranchReport:
    """The analysis of one branch.

    ``ahead``, ``behind`` and ``merged_into_base`` are ``None`` for the base
    branch itself and when there is no base to compare with.
    ``age_days`` is the number of whole days since the last activity.
    """

    name: str
    short_name: str
    is_remote: bool
    commit: str | None
    commits: int | None
    ahead: int | None
    behind: int | None
    last_activity: datetime | None
    age_days: int | None
    is_stale: bool
    merged_into_base: bool | None
    is_current: bool = False
    is_base: bool = False
    is_default: bool = False


@dataclass(frozen=True, slots=True)
class BranchAnalysis:
    """Every branch metric for one repository. Dates are in UTC."""

    analyzed_at: datetime
    stale_days: int
    local: tuple[BranchReport, ...]
    remote_tracking: tuple[BranchReport, ...]
    current_branch: str | None
    detached_at: str | None
    head_is_unborn: bool
    default_branch: str | None
    default_source: DefaultSource | None
    base_branch: str | None
    remotes: tuple[str, ...]
    is_shallow: bool

    @property
    def stale(self) -> tuple[BranchReport, ...]:
        """Local branches that are stale."""
        return tuple(b for b in self.local if b.is_stale)

    @property
    def stale_remote_tracking(self) -> tuple[BranchReport, ...]:
        return tuple(b for b in self.remote_tracking if b.is_stale)

    @property
    def merged(self) -> tuple[BranchReport, ...]:
        """Local branches, other than the base, fully merged into the base."""
        return tuple(b for b in self.local if b.merged_into_base)


def analyze_branches(
    snapshot: BranchSnapshot,
    *,
    now: datetime | None = None,
    stale_days: int = DEFAULT_STALE_DAYS,
) -> BranchAnalysis:
    """Analyze every branch in ``snapshot``.

    ``now`` defaults to the current time and must be timezone-aware.
    ``stale_days`` must be at least 1.
    """
    if stale_days < 1:
        raise ValueError(f"stale_days must be at least 1, not {stale_days}")
    if now is None:
        now = datetime.now(timezone.utc)
    elif now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(timezone.utc)

    reports = [_report(tip, snapshot, now, stale_days) for tip in snapshot.branches]
    head = snapshot.head
    return BranchAnalysis(
        analyzed_at=now,
        stale_days=stale_days,
        local=tuple(r for r in reports if not r.is_remote),
        remote_tracking=tuple(r for r in reports if r.is_remote),
        current_branch=_short(head.branch),
        detached_at=head.commit if head.is_detached else None,
        head_is_unborn=head.is_unborn,
        default_branch=_short(snapshot.default_branch),
        default_source=snapshot.default_source,
        base_branch=_short(snapshot.base),
        remotes=snapshot.remotes,
        is_shallow=snapshot.is_shallow,
    )


def days_since(moment: datetime | None, now: datetime) -> int | None:
    """Whole days from ``moment`` to ``now``; negative if in the future."""
    if moment is None:
        return None
    try:
        seconds = (now - moment).total_seconds()
    except OverflowError:  # pragma: no cover - the edge of years 1 to 9999
        return None
    return int(seconds // 86400)


def is_stale(moment: datetime | None, now: datetime, stale_days: int) -> bool:
    """Whether ``moment`` is at least ``stale_days`` whole days before ``now``."""
    age = days_since(moment, now)
    return age is not None and age >= stale_days


def _report(
    tip: BranchTip, snapshot: BranchSnapshot, now: datetime, stale_days: int
) -> BranchReport:
    last = tip.committed_at.astimezone(timezone.utc) if tip.committed_at else None
    is_base = tip.name == snapshot.base
    return BranchReport(
        name=tip.name,
        short_name=tip.short_name,
        is_remote=tip.kind == "remote",
        commit=tip.commit,
        commits=tip.commit_count,
        ahead=tip.ahead,
        behind=tip.behind,
        last_activity=last,
        age_days=days_since(last, now),
        is_stale=is_stale(last, now, stale_days),
        merged_into_base=None if is_base or tip.ahead is None else tip.ahead == 0,
        is_current=tip.is_head,
        is_base=is_base,
        is_default=tip.name == snapshot.default_branch,
    )


def _short(name: str | None) -> str | None:
    return None if name is None else ref_short_name(name)


# --- Report -------------------------------------------------------------


def format_branch_report(analysis: BranchAnalysis, *, max_branches: int = 25) -> str:
    """Render the branch analysis as plain text, shortening long lists."""
    lines = [
        "Branch Analysis",
        f"  Total Local Branches: {len(analysis.local)}",
        f"  Remote-Tracking Branches: {len(analysis.remote_tracking)}",
        f"  Current Branch: {_format_head(analysis)}",
        f"  Default Branch: {_format_default(analysis)}",
        f"  Base Branch: {_name_or(analysis.base_branch, 'N/A (nothing to compare with)')}",
        f"  Stale Branches: {len(analysis.stale)}"
        f" (no commits in {analysis.stale_days} days)",
        f"  Merged Into Base: {len(analysis.merged)}",
        f"  Remotes: {', '.join(map(_printable, analysis.remotes)) or 'none'}",
    ]
    if analysis.remotes:
        lines.append(
            "  Note: remote-tracking branches are local copies from the last"
            " fetch. RepoVitals does not contact remotes."
        )
    if analysis.is_shallow:
        lines.append(
            "  Note: this is a shallow clone, so commit counts cover only the"
            " downloaded history."
        )

    for title, branches in (
        ("Local Branches", analysis.local),
        ("Remote-Tracking Branches (as of the last fetch)", analysis.remote_tracking),
    ):
        if not branches:
            continue
        lines += ["", title]
        shown = branches[:max_branches]
        for branch in shown:
            lines += ["", *_format_branch(branch, analysis)]
        hidden = len(branches) - len(shown)
        if hidden:
            lines += ["", f"  ... and {hidden} more"]
    return "\n".join(lines)


def _format_branch(branch: BranchReport, analysis: BranchAnalysis) -> list[str]:
    lines = [f"  Branch: {_printable(branch.short_name)}"]
    tags = [
        label
        for label, flag in (
            ("current", branch.is_current),
            ("default", branch.is_default),
            ("base", branch.is_base),
            ("stale", branch.is_stale),
        )
        if flag
    ]
    if tags:
        lines.append(f"    Status: {', '.join(tags)}")
    lines.append(f"    Commits: {_number(branch.commits)}")
    if branch.is_base:
        lines.append("    Ahead/Behind: N/A (this is the base branch)")
    elif analysis.base_branch is None or branch.ahead is None:
        lines.append("    Ahead/Behind: N/A (no base branch)")
    else:
        lines += [f"    Ahead: {branch.ahead}", f"    Behind: {branch.behind}"]
    lines.append(f"    Last Activity: {_format_age(branch)}")
    merged = branch.merged_into_base
    lines.append(
        f"    Merged Into Base: {'N/A' if merged is None else 'Yes' if merged else 'No'}"
    )
    return lines


def _format_head(analysis: BranchAnalysis) -> str:
    if analysis.detached_at is not None:
        return f"none (detached HEAD at {analysis.detached_at[:7]})"
    if analysis.current_branch is None:
        return "N/A"
    name = _printable(analysis.current_branch)
    return f"{name} (no commits yet)" if analysis.head_is_unborn else name


def _format_default(analysis: BranchAnalysis) -> str:
    if analysis.default_branch is None:
        return "N/A (could not be determined locally)"
    return f"{_printable(analysis.default_branch)} (from {analysis.default_source})"


def _format_age(branch: BranchReport) -> str:
    if branch.last_activity is None or branch.age_days is None:
        return "N/A"
    day = f"{branch.last_activity:%Y-%m-%d}"
    age = branch.age_days
    if age < 0:
        return f"in the future ({day})"
    if age == 0:
        return f"today ({day})"
    if age == 1:
        return f"1 day ago ({day})"
    return f"{age} days ago ({day})"


def _name_or(name: str | None, fallback: str) -> str:
    return fallback if name is None else _printable(name)


def _number(value: int | None) -> str:
    return "N/A" if value is None else str(value)
