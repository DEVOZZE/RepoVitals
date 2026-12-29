"""Git data extraction layer.

Responsibility: run Git CLI commands against a repository and turn their raw
output into plain Python data structures.

This module talks to Git and nothing else. It does not compute statistics;
that belongs in ``analyzer``. Keeping the boundary strict means the analyzer
can be tested with hand-built data, without a real repository.

The output format and its pitfalls are explained in ``docs/git-internals.md``.
"""

from __future__ import annotations

import os
import stat
import subprocess
import tempfile
from collections.abc import Generator, Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import IO

# Field order must match the unpacking in ``_build_commit``.
_FIELDS = ("%H", "%P", "%an", "%ae", "%aI", "%cn", "%ce", "%cI", "%s", "%b")
_LOG_FORMAT = "%x00".join(_FIELDS)
_CHUNK_SIZE = 64 * 1024

# These variables (set inside Git hooks, for example) would make Git read a
# different repository from the one the caller asked for.
_REPO_ENV_VARS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_COMMON_DIR",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_NAMESPACE",
)


class GitParserError(Exception):
    """Base class for every error this module raises on purpose."""


class RepositoryNotFoundError(GitParserError):
    """The path does not exist, is not a directory or cannot be accessed."""


class NotAGitRepositoryError(GitParserError):
    """The directory exists but is not inside a Git repository."""


class GitNotInstalledError(GitParserError):
    """The ``git`` executable could not be started."""


class GitCommandError(GitParserError):
    """Git ran but failed, or produced output that could not be understood."""


@dataclass(frozen=True, slots=True)
class Person:
    """An author or committer identity as recorded in the commit."""

    name: str
    email: str


@dataclass(frozen=True, slots=True)
class Commit:
    """A single commit, as extracted from ``git log``.

    Dates are timezone-aware. They are ``None`` in the rare case where the
    recorded date cannot be represented, such as a corrupt timezone offset.
    """

    hash: str
    parents: tuple[str, ...]
    author: Person
    authored_at: datetime | None
    committer: Person
    committed_at: datetime | None
    subject: str
    body: str

    @property
    def short_hash(self) -> str:
        """Shortened hash for display only, never as an identifier."""
        return self.hash[:7]

    @property
    def is_merge(self) -> bool:
        return len(self.parents) > 1

    @property
    def is_root(self) -> bool:
        return not self.parents

    @property
    def message(self) -> str:
        """The subject and body joined back together."""
        return f"{self.subject}\n\n{self.body}" if self.body else self.subject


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

    code, stderr = _run_git(repo, "rev-parse", "--git-dir")
    if code != 0:
        if "not a git repository" in stderr.lower():
            raise NotAGitRepositoryError(f"Not a Git repository: {repo}")
        # For example, Git refusing a repository owned by another user.
        raise GitCommandError(f"Git could not open {repo}: {stderr}")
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


def _has_head_commit(repo: Path) -> bool:
    """Tell whether ``HEAD`` points at a commit (false in an empty repo)."""
    code, stderr = _run_git(repo, "rev-parse", "--verify", "--quiet", "HEAD")
    if code != 0 and stderr:
        raise GitCommandError(f"Git could not resolve HEAD in {repo}: {stderr}")
    return code == 0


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

    # stderr goes to a file: an unread pipe could fill up and block Git.
    with tempfile.TemporaryFile() as stderr_file:
        process = _start_git(repo, args, stderr_file)
        assert process.stdout is not None
        try:
            leftover = yield from _parse_log(process.stdout)
            code = process.wait()
        finally:
            # Also reached when the caller stops iterating early.
            if process.poll() is None:
                process.kill()
            process.stdout.close()
            process.wait()
        if code != 0:
            stderr_file.seek(0)
            raise GitCommandError(
                f"git log failed in {repo}: {_decode(stderr_file.read()).strip()}"
            )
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
    fields = [_decode(raw) for raw in raw_fields]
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


def _decode(raw: bytes) -> str:
    # Never the locale codepage: on Windows that silently garbles names.
    return raw.decode("utf-8", errors="replace")


def _run_git(repo: Path, *args: str) -> tuple[int, str]:
    """Run a short Git command and return its exit code and stderr."""
    process = _start_git(repo, list(args), subprocess.PIPE)
    _, stderr = process.communicate()
    return process.returncode, _decode(stderr).strip()


def _start_git(
    repo: Path, args: list[str], stderr: int | IO[bytes]
) -> subprocess.Popen[bytes]:
    env = {k: v for k, v in os.environ.items() if k not in _REPO_ENV_VARS}
    env["LC_ALL"] = "C"  # Error messages are matched in English.
    try:
        return subprocess.Popen(
            ["git", "--no-pager", "-C", str(repo), *args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=stderr,
            env=env,
        )
    except FileNotFoundError as exc:
        raise GitNotInstalledError(
            "Git was not found. Install it and make sure it is on PATH."
        ) from exc
    except OSError as exc:
        raise GitNotInstalledError(f"Git could not be started: {exc}") from exc
