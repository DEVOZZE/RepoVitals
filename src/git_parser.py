"""Git data extraction layer.

Responsibility: decide which Git commands to run against a repository and
turn their raw output into the records in ``models``.

Starting Git belongs in ``git_runner``; computing statistics belongs in
``analyzer``. Keeping these boundaries strict means the analyzer can be
tested with hand-built data, without a real repository.

The output formats and their pitfalls are explained in
``docs/git-internals.md``; the module layout in ``docs/architecture.md``.
"""

from __future__ import annotations

import os
import stat
from collections.abc import Generator, Iterator
from datetime import datetime
from pathlib import Path
from typing import IO

from .errors import (
    GitCommandError,
    GitNotInstalledError,
    GitParserError,
    NotAGitRepositoryError,
    RepositoryNotFoundError,
)
from .git_runner import decode, run_git, stream_git
from .models import Commit, Person, Ref, RefKind

# Re-exported so code written against earlier versions keeps working.
__all__ = [
    "Commit",
    "GitCommandError",
    "GitNotInstalledError",
    "GitParserError",
    "NotAGitRepositoryError",
    "Person",
    "Ref",
    "RefKind",
    "RepositoryNotFoundError",
    "get_commits",
    "get_refs",
    "iter_commits",
    "validate_repository",
]

# Field order must match the unpacking in ``_build_commit``.
_FIELDS = ("%H", "%P", "%an", "%ae", "%aI", "%cn", "%ce", "%cI", "%s", "%b")
_LOG_FORMAT = "%x00".join(_FIELDS)
_CHUNK_SIZE = 64 * 1024

# Field order must match the unpacking in ``_build_ref``. Ref names cannot
# contain a newline or NUL, so one line per ref is safe.
_REF_FIELDS = (
    "%(refname)",
    "%(objectname)",
    "%(objecttype)",
    "%(*objectname)",  # Set only for annotated tags: what the tag points at.
    "%(*objecttype)",
    "%(HEAD)",  # "*" for the checked-out branch.
    "%(symref)",  # Set only for aliases such as refs/remotes/origin/HEAD.
)
_REF_FORMAT = "%00".join(_REF_FIELDS)


def validate_repository(path: str | os.PathLike[str]) -> Path:
    """Return ``path`` as an absolute path if Git can read a repository there.

    Subdirectories of a repository and bare repositories are accepted.
    """
    # Path("") means the current directory, which would hide a caller's bug.
    if not os.fspath(path):
        raise RepositoryNotFoundError("Repository path is empty")
    repo = Path(path)
    # Not Path.exists(): it raises or hides permission errors, depending on
    # the Python version.
    try:
        mode = repo.stat().st_mode
    except (FileNotFoundError, NotADirectoryError) as exc:
        raise RepositoryNotFoundError(f"Path does not exist: {repo}") from exc
    except OSError as exc:
        reason = exc.strerror or exc
        raise RepositoryNotFoundError(f"Could not access {repo}: {reason}") from exc
    if not stat.S_ISDIR(mode):
        raise RepositoryNotFoundError(f"Path is not a directory: {repo}")
    repo = repo.resolve()

    result = run_git(repo, "rev-parse", "--git-dir")
    if not result.ok:
        if "not a git repository" in result.stderr.lower():
            raise NotAGitRepositoryError(f"Not a Git repository: {repo}")
        # For example, Git refusing a repository owned by another user.
        raise GitCommandError(f"Git could not open {repo}: {result.stderr}")
    return repo


def iter_commits(
    path: str | os.PathLike[str], *, all_refs: bool = False
) -> Iterator[Commit]:
    """Stream commits, in ``git log`` order (newest first by default).

    Only a small part of the output is held in memory, so this suits very
    large histories. The path is validated immediately, not on first
    iteration. An empty repository yields nothing.

    ``all_refs`` includes commits from every ref, not only those reachable
    from ``HEAD``.
    """
    repo = validate_repository(path)
    if not all_refs and not _has_head_commit(repo):
        return iter(())
    return _stream_log(repo, all_refs)


def get_commits(
    path: str | os.PathLike[str], *, all_refs: bool = False
) -> list[Commit]:
    """Return the whole history as a list. See ``iter_commits``."""
    return list(iter_commits(path, all_refs=all_refs))


def get_refs(path: str | os.PathLike[str]) -> list[Ref]:
    """Return every ref in the repository, sorted by full name.

    This includes local branches, remote-tracking branches, tags and other
    refs such as ``refs/stash``; ``Ref.kind`` tells them apart. An empty
    repository has none. ``HEAD`` itself is not a ref here: the checked-out
    branch has ``is_head`` set instead.
    """
    repo = validate_repository(path)
    result = run_git(
        repo, "for-each-ref", "--sort=refname", f"--format={_REF_FORMAT}"
    )
    if not result.ok:
        raise GitCommandError(f"git for-each-ref failed in {repo}: {result.stderr}")
    # Not splitlines(): ref names may contain characters such as U+2028.
    lines = decode(result.stdout).split("\n")
    return [_build_ref(line, repo) for line in lines if line]


def _build_ref(line: str, repo: Path) -> Ref:
    fields = line.split("\0")
    if len(fields) != len(_REF_FIELDS):
        raise GitCommandError(f"Unexpected git for-each-ref output in {repo}")
    name, target, target_type, peeled, peeled_type, head, symref = fields
    if target_type == "commit":
        commit = target
    elif peeled_type == "commit":
        commit = peeled
    else:
        commit = None
    return Ref(
        name=name,
        target=target,
        commit=commit,
        is_head=head == "*",
        symbolic_target=symref or None,
    )


def _has_head_commit(repo: Path) -> bool:
    """Tell whether ``HEAD`` points at a commit (false in an empty repo)."""
    result = run_git(repo, "rev-parse", "--verify", "--quiet", "HEAD")
    if not result.ok and result.stderr:
        raise GitCommandError(
            f"Git could not resolve HEAD in {repo}: {result.stderr}"
        )
    return result.ok


def _stream_log(repo: Path, all_refs: bool) -> Iterator[Commit]:
    args = [
        "log",
        "-z",
        "--no-color",
        "--no-show-signature",
        "--encoding=UTF-8",
        f"--format={_LOG_FORMAT}",
    ]
    if all_refs:
        args.append("--all")

    with stream_git(repo, args) as stdout:
        leftover = yield from _parse_log(stdout)
    if leftover:
        raise GitCommandError(f"git log output was incomplete in {repo}")


def _parse_log(stream: IO[bytes]) -> Generator[Commit, None, bool]:
    """Parse NUL-terminated fields into commits, reading in chunks.

    Returns whether an incomplete commit was left at the end.
    """
    pending: list[bytes] = []
    tail = b""
    while chunk := stream.read(_CHUNK_SIZE):
        *complete, tail = (tail + chunk).split(b"\0")
        pending.extend(complete)
        usable = len(pending) - len(pending) % len(_FIELDS)
        for start in range(0, usable, len(_FIELDS)):
            yield _build_commit(pending[start : start + len(_FIELDS)])
        del pending[:usable]
    return bool(pending or tail)


def _build_commit(raw_fields: list[bytes]) -> Commit:
    fields = [decode(raw) for raw in raw_fields]
    (
        commit_hash, parents,
        author_name, author_email, authored_at,
        committer_name, committer_email, committed_at,
        subject, body,
    ) = fields
    return Commit(
        hash=commit_hash,
        parents=tuple(parents.split()),
        author=Person(author_name, author_email),
        authored_at=_parse_date(authored_at),
        committer=Person(committer_name, committer_email),
        committed_at=_parse_date(committed_at),
        subject=subject,
        body=body.rstrip("\n"),
    )


def _parse_date(value: str) -> datetime | None:
    # Git writes UTC as "Z", which fromisoformat only accepts from 3.11.
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None
