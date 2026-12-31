"""Git process layer.

Responsibility: start Git safely and hand back its exit code and output. This
is the only module that creates a Git process. It knows nothing about commits
or refs; turning output into data belongs in ``git_parser``.

Every command run through here gets the same protection:

- An argument list, never a shell, so nothing in a path is interpreted.
- ``git -C <repo>`` instead of changing the working directory.
- No pager, no standard input, and ``LC_ALL=C`` so error messages can be
  matched in English.
- Variables that would point Git at a different repository are removed.
- Output is returned as bytes and decoded as UTF-8 by ``decode``, never with
  the locale codepage.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from .errors import GitCommandError, GitNotInstalledError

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


@dataclass(frozen=True, slots=True)
class GitResult:
    """The outcome of a short Git command. ``stderr`` is decoded and stripped."""

    returncode: int
    stdout: bytes
    stderr: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0


def decode(raw: bytes) -> str:
    """Decode Git output as UTF-8, replacing bytes that are not valid."""
    # Never the locale codepage: on Windows that silently garbles names.
    return raw.decode("utf-8", errors="replace")


def run_git(repo: Path, *args: str) -> GitResult:
    """Run a Git command whose output is small, and collect all of it.

    A non-zero exit code is returned, not raised: callers decide what a
    failure means. Use ``stream_git`` for output that can be large.
    """
    process = start_git(repo, args, subprocess.PIPE)
    stdout, stderr = process.communicate()
    return GitResult(process.returncode, stdout, decode(stderr).strip())


@contextmanager
def stream_git(repo: Path, args: Sequence[str]) -> Iterator[IO[bytes]]:
    """Run a Git command and yield its standard output as a byte stream.

    The process is stopped if the caller leaves the block early, for example
    by no longer iterating. A non-zero exit code raises ``GitCommandError``
    once the block ends normally.
    """
    # stderr goes to a file: an unread pipe could fill up and block Git.
    with tempfile.TemporaryFile() as stderr_file:
        process = start_git(repo, args, stderr_file)
        assert process.stdout is not None
        try:
            yield process.stdout
            code = process.wait()
        finally:
            # Also reached when the caller stops early or raises.
            if process.poll() is None:
                process.kill()
            process.stdout.close()
            process.wait()
        if code != 0:
            stderr_file.seek(0)
            raise GitCommandError(
                f"git {args[0]} failed in {repo}: "
                f"{decode(stderr_file.read()).strip()}"
            )


def start_git(
    repo: Path, args: Sequence[str], stderr: int | IO[bytes]
) -> subprocess.Popen[bytes]:
    """Start ``git -C repo args...`` with standard output on a pipe."""
    try:
        return subprocess.Popen(
            ["git", "--no-pager", "-C", str(repo), *args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=stderr,
            env=git_environment(),
        )
    except FileNotFoundError as exc:
        raise GitNotInstalledError(
            "Git was not found. Install it and make sure it is on PATH."
        ) from exc
    except OSError as exc:
        raise GitNotInstalledError(f"Git could not be started: {exc}") from exc


def git_environment() -> dict[str, str]:
    """The environment every Git process gets: the caller's, made safe."""
    env = {k: v for k, v in os.environ.items() if k not in _REPO_ENV_VARS}
    env["LC_ALL"] = "C"  # Error messages are matched in English.
    return env
