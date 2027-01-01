"""Tests for branch analysis. They use hand-built snapshots and never run Git."""

from datetime import datetime, timedelta, timezone

import pytest

from src.branch_analyzer import (
    DEFAULT_STALE_DAYS,
    analyze_branches,
    days_since,
    format_branch_report,
    is_stale,
)
from src.models import BranchSnapshot, BranchTip, HeadState

NOW = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)
IST = timezone(timedelta(hours=5, minutes=30))


def ago(days, hours=0):
    return NOW - timedelta(days=days, hours=hours)


def tip(name, days=1, *, ahead=None, behind=None, count=10, head=False):
    return BranchTip(
        name=name,
        commit="a" * 40,
        committed_at=None if days is None else ago(days),
        is_head=head,
        commit_count=count,
        ahead=ahead,
        behind=behind,
    )


def snapshot(*tips, base="refs/heads/main", head="refs/heads/main", **kwargs):
    kwargs.setdefault("default_branch", base)
    kwargs.setdefault("default_source", "conventional name" if base else None)
    return BranchSnapshot(
        head=HeadState(branch=head, commit="a" * 40), branches=tips, base=base, **kwargs
    )


@pytest.fixture
def typical():
    return snapshot(
        tip("refs/heads/main", 0, count=40, head=True),
        tip("refs/heads/feature/parser", 5, ahead=12, behind=3, count=49),
        tip("refs/heads/old-merged", 200, ahead=0, behind=30),
        tip("refs/heads/old-unmerged", 120, ahead=4, behind=50),
        tip("refs/remotes/origin/main", 2, ahead=0, behind=1),
        tip("refs/remotes/origin/abandoned", 400, ahead=1, behind=90),
        remotes=("origin",),
    )


# --- Metrics ------------------------------------------------------------


def test_summary_counts(typical):
    analysis = analyze_branches(typical, now=NOW)
    assert len(analysis.local) == 4
    assert len(analysis.remote_tracking) == 2
    assert analysis.current_branch == "main"
    assert analysis.base_branch == "main"
    assert [b.short_name for b in analysis.stale] == ["old-merged", "old-unmerged"]
    assert [b.short_name for b in analysis.stale_remote_tracking] == ["origin/abandoned"]
    assert [b.short_name for b in analysis.merged] == ["old-merged"]
    assert analysis.stale_days == DEFAULT_STALE_DAYS


def test_per_branch_report(typical):
    analysis = analyze_branches(typical, now=NOW)
    feature = next(b for b in analysis.local if b.short_name == "feature/parser")
    assert (feature.ahead, feature.behind, feature.commits) == (12, 3, 49)
    assert feature.age_days == 5
    assert feature.merged_into_base is False
    assert not feature.is_stale and not feature.is_remote

    main = analysis.local[0]
    assert main.is_base and main.is_current and main.is_default
    assert main.merged_into_base is None  # Never compared with itself.
    assert analysis.remote_tracking[0].is_remote


def test_stale_threshold_is_configurable(typical):
    analysis = analyze_branches(typical, now=NOW, stale_days=3)
    assert "feature/parser" in [b.short_name for b in analysis.stale]
    assert "main" not in [b.short_name for b in analysis.stale]


@pytest.mark.parametrize("bad", [0, -5])
def test_stale_threshold_must_be_positive(typical, bad):
    with pytest.raises(ValueError, match="at least 1"):
        analyze_branches(typical, now=NOW, stale_days=bad)


def test_now_must_be_timezone_aware(typical):
    with pytest.raises(ValueError, match="timezone-aware"):
        analyze_branches(typical, now=datetime(2027, 1, 1))


def test_stale_boundary_counts_whole_days():
    assert not is_stale(ago(89, hours=23), NOW, 90)
    assert is_stale(ago(90), NOW, 90)
    assert not is_stale(None, NOW, 90)  # No date, no evidence.
    assert not is_stale(NOW + timedelta(days=400), NOW, 90)  # Clock skew.


def test_days_since_compares_instants_not_local_dates():
    # 2027-01-01 05:00 in India is 2026-12-31 23:30 UTC: 12.5 hours before NOW.
    assert days_since(datetime(2027, 1, 1, 5, 0, tzinfo=IST), NOW) == 0
    assert days_since(NOW + timedelta(hours=1), NOW) == -1
    assert days_since(None, NOW) is None


def test_dates_are_reported_in_utc():
    local = BranchTip("refs/heads/main", "a" * 40, datetime(2026, 12, 30, 1, 0, tzinfo=IST))
    analysis = analyze_branches(snapshot(local), now=NOW)
    assert analysis.local[0].last_activity == datetime(2026, 12, 29, 19, 30, tzinfo=timezone.utc)


def test_without_a_base_nothing_is_compared():
    tips = (tip("refs/heads/dev"), tip("refs/heads/qa"))
    analysis = analyze_branches(snapshot(*tips, base=None, head=None), now=NOW)
    assert analysis.base_branch is None and analysis.default_branch is None
    assert all(b.merged_into_base is None for b in analysis.local)
    assert analysis.merged == ()


def test_empty_repository():
    empty = BranchSnapshot(head=HeadState("refs/heads/main", None), branches=())
    analysis = analyze_branches(empty, now=NOW)
    assert analysis.local == analysis.remote_tracking == ()
    assert analysis.head_is_unborn and analysis.current_branch == "main"
    assert analysis.detached_at is None


def test_detached_head():
    detached = BranchSnapshot(
        head=HeadState(None, "b" * 40), branches=(tip("refs/heads/main"),)
    )
    analysis = analyze_branches(detached, now=NOW)
    assert analysis.current_branch is None
    assert analysis.detached_at == "b" * 40


def test_now_defaults_to_the_current_time(typical):
    analysis = analyze_branches(typical)
    assert abs(analysis.analyzed_at - datetime.now(timezone.utc)) < timedelta(minutes=1)


# --- Report -------------------------------------------------------------


def test_report_layout(typical):
    text = format_branch_report(analyze_branches(typical, now=NOW))
    assert text.startswith("Branch Analysis\n")
    for line in [
        "  Total Local Branches: 4",
        "  Remote-Tracking Branches: 2",
        "  Current Branch: main",
        "  Default Branch: main (from conventional name)",
        "  Base Branch: main",
        "  Stale Branches: 2 (no commits in 90 days)",
        "  Merged Into Base: 1",
        "  Remotes: origin",
    ]:
        assert line + "\n" in text
    assert "does not contact remotes" in text
    assert (
        "  Branch: feature/parser\n"
        "    Commits: 49\n"
        "    Ahead: 12\n"
        "    Behind: 3\n"
        "    Last Activity: 5 days ago (2026-12-27)\n"
        "    Merged Into Base: No\n"
    ) in text
    assert "  Branch: main\n    Status: current, default, base\n" in text
    assert "    Ahead/Behind: N/A (this is the base branch)" in text
    assert "    Status: stale\n" in text
    assert "Remote-Tracking Branches (as of the last fetch)" in text


def test_report_for_an_empty_repository():
    empty = BranchSnapshot(head=HeadState("refs/heads/main", None), branches=())
    text = format_branch_report(analyze_branches(empty, now=NOW))
    assert "  Current Branch: main (no commits yet)" in text
    assert "  Default Branch: N/A (could not be determined locally)" in text
    assert "  Remotes: none" in text
    assert "\nLocal Branches" not in text
    assert "does not contact remotes" not in text


def test_report_for_detached_head_and_shallow_clone():
    state = BranchSnapshot(
        head=HeadState(None, "0123456789" * 4),
        branches=(tip("refs/heads/main"),),
        is_shallow=True,
    )
    text = format_branch_report(analyze_branches(state, now=NOW))
    assert "  Current Branch: none (detached HEAD at 0123456)" in text
    assert "shallow clone" in text
    assert "Ahead/Behind: N/A (no base branch)" in text


@pytest.mark.parametrize(
    "days, shown",
    [(0, "today"), (1, "1 day ago"), (30, "30 days ago"), (-2, "in the future"),
     (None, "N/A")],
)
def test_last_activity_wording(days, shown):
    state = snapshot(tip("refs/heads/main", days))
    if days is not None and days < 0:
        state = snapshot(BranchTip("refs/heads/main", "a" * 40, NOW + timedelta(days=2)))
    text = format_branch_report(analyze_branches(state, now=NOW))
    assert f"    Last Activity: {shown}" in text


def test_names_cannot_inject_terminal_codes():
    # Ref names cannot hold ASCII control characters, but they can hold
    # invisible Unicode such as a right-to-left override.
    state = snapshot(tip("refs/heads/evil\u202ename"), base=None, remotes=("o\u202e",))
    text = format_branch_report(analyze_branches(state, now=NOW))
    assert "\u202e" not in text
    assert "Branch: evil?name" in text


def test_long_lists_are_shortened():
    many = tuple(tip(f"refs/heads/b{n:02}") for n in range(30))
    text = format_branch_report(
        analyze_branches(snapshot(*many, base=None), now=NOW), max_branches=5
    )
    assert text.count("  Branch: ") == 5
    assert "  ... and 25 more" in text
    assert "  Total Local Branches: 30" in text
