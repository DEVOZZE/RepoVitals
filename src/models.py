"""Data models shared by every layer.

These are plain, immutable records of what Git stores. ``git_parser`` builds
them, and ``analyzer`` and ``exporter`` read them. Keeping them here means
the analysis and export layers do not depend on the module that runs Git.

``git_parser`` re-exports ``Person`` and ``Commit``, so existing imports such
as ``from src.git_parser import Commit`` keep working.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

RefKind = Literal["branch", "remote", "tag", "other"]

# Ref name prefix -> kind. Checked in order; anything else is "other",
# such as refs/stash, refs/notes/* or refs/pull/* on some hosts.
_REF_PREFIXES: tuple[tuple[str, RefKind], ...] = (
    ("refs/heads/", "branch"),
    ("refs/remotes/", "remote"),
    ("refs/tags/", "tag"),
)


@dataclass(frozen=True, slots=True)
class Person:
    """An author or committer identity as recorded in the commit."""

    name: str
    email: str


@dataclass(frozen=True, slots=True)
class Commit:
    """A single commit, as extracted from ``git log``.

    The author wrote the change and the committer recorded it; they differ
    after a rebase, a cherry-pick or a patch applied by someone else. Dates
    are timezone-aware and keep the offset Git recorded. They are ``None`` in
    the rare case where the recorded date cannot be represented, such as a
    corrupt timezone offset.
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
        """Whether the commit joins two or more lines of history."""
        return len(self.parents) > 1

    @property
    def is_root(self) -> bool:
        """Whether the commit has no parent, such as the first commit."""
        return not self.parents

    @property
    def message(self) -> str:
        """The subject and body joined back together."""
        return f"{self.subject}\n\n{self.body}" if self.body else self.subject


@dataclass(frozen=True, slots=True)
class Ref:
    """A named pointer into history: a branch, remote branch, tag or other.

    ``name`` is the full name, such as ``refs/heads/main``, so a local branch
    and a remote branch with the same short name cannot be confused.

    ``target`` is the object the ref points at. For a branch that is a
    commit; for an annotated tag it is the tag object. ``commit`` is the
    commit reached by following tags, or ``None`` when the ref does not lead
    to a commit, such as a tag on a file.

    ``is_head`` is true for the branch that is checked out. When ``HEAD`` is
    detached, no ref has it. ``symbolic_target`` is set for an alias such as
    ``refs/remotes/origin/HEAD``, and names the ref it stands for.
    """

    name: str
    target: str
    commit: str | None
    is_head: bool = False
    symbolic_target: str | None = None

    @property
    def kind(self) -> RefKind:
        for prefix, kind in _REF_PREFIXES:
            if self.name.startswith(prefix):
                return kind
        return "other"

    @property
    def short_name(self) -> str:
        """The name without its namespace, such as ``main`` or ``origin/main``."""
        for prefix, _ in _REF_PREFIXES:
            if self.name.startswith(prefix):
                return self.name[len(prefix) :]
        return self.name.removeprefix("refs/")

    @property
    def is_symbolic(self) -> bool:
        return self.symbolic_target is not None
