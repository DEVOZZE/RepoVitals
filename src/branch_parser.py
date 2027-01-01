"""Branch data extraction.

Responsibility: run the Git commands that describe a repository's branches
and return a ``BranchSnapshot`` (see ``models``). Interpreting the snapshot,
such as deciding which branches are stale, belongs in ``branch_analyzer``.

Everything is read from the local repository. Nothing here fetches, pushes,
creates, moves or deletes a ref, and no command contacts a remote, so
remote-tracking branches show what the last fetch recorded. The commands and
the reasons for them are explained in ``docs/branch-analysis.md``.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path

from .errors import GitCommandError, RefNotFoundError
from .git_parser import _parse_date, validate_repository
from .git_runner import decode, run_git
from .models import BranchSnapshot, BranchTip, DefaultSource, HeadState

__all__ = [
    "find_default_branch",
    "get_branch_snapshot",
    "resolve_branch",
]

_NAMESPACES = ("refs/heads", "refs/remotes")

# Field order must match the unpacking in ``_read_branches``. Ref names
# cannot contain a newline or NUL, so one line per ref is safe.
_FIELDS = (
    "%(refname)",
    "%(objectname)",
    "%(objecttype)",
    "%(HEAD)",  # "*" for the checked-out branch.
    "%(symref)",  # Set only for aliases such as refs/remotes/origin/HEAD.
    "%(committerdate:iso-strict)",  # Empty if the ref is not a commit.
)
_FORMAT = "%00".join(_FIELDS)

# Tried in order when no remote says which branch is the default.
_CONVENTIONAL_DEFAULTS = ("main", "master")


def get_branch_snapshot(
    path: str | os.PathLike[str], base: str | None = None
) -> BranchSnapshot:
    """Read every local and remote-tracking branch of a repository.

    ``base`` names the branch the others are compared with: a short name
    such as ``main`` or ``origin/main``, or a full name such as
    ``refs/heads/main``. Without it the default branch is used, and failing
    that the checked-out branch. An unknown ``base`` raises
    ``RefNotFoundError``. An empty repository gives a snapshot with no
    branches.
    """
    repo = validate_repository(path)
    tips, aliases = _read_branches(repo)
    names = {tip.name for tip in tips}
    head = _read_head(repo)
    default, source = find_default_branch(names, aliases, _init_default(repo))

    if base is not None:
        base_name = resolve_branch(base, names)
    else:
        base_name = default or (head.branch if head.branch in names else None)

    base_tip = next((t for t in tips if t.name == base_name), None)
    measured = tuple(_measure(repo, tip, base_tip) for tip in tips)
    return BranchSnapshot(
        head=head,
        branches=measured,
        remotes=_read_remotes(repo),
        default_branch=default,
        default_source=source,
        base=base_name,
        is_shallow=_is_shallow(repo),
    )


def resolve_branch(name: str, branches: Iterable[str]) -> str:
    """Return the full name of the branch ``name`` refers to.

    A local branch wins over a remote-tracking branch with the same short
    name, as it does in Git. Raises ``RefNotFoundError`` if neither exists.
    """
    known = set(branches)
    candidates = [name] if name.startswith("refs/") else []
    candidates += [f"{namespace}/{name}" for namespace in _NAMESPACES]
    for candidate in candidates:
        if candidate in known:
            return candidate
    raise RefNotFoundError(f"No local or remote-tracking branch named {name!r}")


def find_default_branch(
    branches: Iterable[str],
    aliases: dict[str, str],
    init_default: str | None = None,
) -> tuple[str | None, DefaultSource | None]:
    """Work out the default branch from local data only.

    ``branches`` are full branch names; ``aliases`` maps symbolic refs to
    what they stand for. The sources, in order:

    1. A remote's ``HEAD`` alias, such as ``refs/remotes/origin/HEAD``,
       recorded when the repository was cloned (``origin`` first). The local
       branch of the same name is returned if there is one.
    2. The ``init.defaultBranch`` setting, if that branch exists.
    3. ``main``, then ``master``.
    4. The only local branch, if there is exactly one.

    Returns ``(None, None)`` when none of them applies.
    """
    known = set(branches)
    local = sorted(n for n in known if n.startswith("refs/heads/"))

    remote_heads = sorted(
        (alias, target)
        for alias, target in aliases.items()
        if alias.startswith("refs/remotes/") and alias.endswith("/HEAD")
    )
    # "origin" first, then the other remotes by name.
    remote_heads.sort(key=lambda item: item[0] != "refs/remotes/origin/HEAD")
    for alias, target in remote_heads:
        if target not in known:
            continue  # The alias points at a branch that was since deleted.
        remote_prefix = alias.removesuffix("HEAD")  # refs/remotes/origin/
        local_name = "refs/heads/" + target.removeprefix(remote_prefix)
        return (local_name if local_name in known else target), "remote HEAD"

    if init_default and f"refs/heads/{init_default}" in known:
        return f"refs/heads/{init_default}", "init.defaultBranch"
    for name in _CONVENTIONAL_DEFAULTS:
        if f"refs/heads/{name}" in known:
            return f"refs/heads/{name}", "conventional name"
    if len(local) == 1:
        return local[0], "only branch"
    return None, None


# --- Git commands -------------------------------------------------------


def _read_branches(repo: Path) -> tuple[list[BranchTip], dict[str, str]]:
    """List branch tips, and separately the symbolic aliases among them."""
    output = _check(
        repo, "for-each-ref", "--sort=refname", f"--format={_FORMAT}", *_NAMESPACES
    )
    tips: list[BranchTip] = []
    aliases: dict[str, str] = {}
    # Not splitlines(): ref names may contain characters such as U+2028.
    for line in output.split("\n"):
        if not line:
            continue
        fields = line.split("\0")
        if len(fields) != len(_FIELDS):
            raise GitCommandError(f"Unexpected git for-each-ref output in {repo}")
        name, target, target_type, head, symref, date = fields
        if symref:
            aliases[name] = symref
            continue
        is_commit = target_type == "commit"
        tips.append(
            BranchTip(
                name=name,
                commit=target if is_commit else None,
                committed_at=_parse_date(date) if is_commit and date else None,
                is_head=head == "*",
            )
        )
    return tips, aliases


def _read_head(repo: Path) -> HeadState:
    # --quiet: a detached HEAD exits with 1 and prints nothing.
    branch = run_git(repo, "symbolic-ref", "--quiet", "HEAD")
    if branch.returncode not in (0, 1) or (branch.returncode == 1 and branch.stderr):
        raise GitCommandError(f"Git could not read HEAD in {repo}: {branch.stderr}")
    commit = run_git(repo, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    if not commit.ok and commit.stderr:
        raise GitCommandError(f"Git could not resolve HEAD in {repo}: {commit.stderr}")
    return HeadState(
        branch=(decode(branch.stdout).strip() or None) if branch.ok else None,
        commit=(decode(commit.stdout).strip() or None) if commit.ok else None,
    )


def _measure(repo: Path, tip: BranchTip, base: BranchTip | None) -> BranchTip:
    """Add the commit count and, unless ``tip`` is the base, ahead/behind."""
    if tip.commit is None:
        return tip
    # Hashes, never names, so no branch name can be read as an option or
    # a path; the final "--" ends the revisions.
    count = int(_check(repo, "rev-list", "--count", tip.commit, "--"))
    ahead = behind = None
    if base is not None and base.commit is not None and base.name != tip.name:
        output = _check(
            repo, "rev-list", "--left-right", "--count",
            f"{base.commit}...{tip.commit}", "--",
        )
        # Left: only in the base (behind). Right: only in the branch (ahead).
        behind, ahead = (int(n) for n in output.split())
    return BranchTip(
        name=tip.name,
        commit=tip.commit,
        committed_at=tip.committed_at,
        is_head=tip.is_head,
        commit_count=count,
        ahead=ahead,
        behind=behind,
    )


def _read_remotes(repo: Path) -> tuple[str, ...]:
    # Lists the remotes in the configuration. It does not contact them.
    return tuple(sorted(n for n in _check(repo, "remote").split("\n") if n))


def _init_default(repo: Path) -> str | None:
    result = run_git(repo, "config", "--get", "init.defaultBranch")
    # Exit code 1 means the setting is not there.
    return (decode(result.stdout).strip() or None) if result.ok else None


def _is_shallow(repo: Path) -> bool:
    return _check(repo, "rev-parse", "--is-shallow-repository").strip() == "true"


def _check(repo: Path, *args: str) -> str:
    """Run a short Git command that must succeed, and return its output."""
    result = run_git(repo, *args)
    if not result.ok:
        raise GitCommandError(f"git {args[0]} failed in {repo}: {result.stderr}")
    return decode(result.stdout)
