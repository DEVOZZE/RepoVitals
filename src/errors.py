"""Errors raised on purpose while reading a repository.

They live in their own module so that ``git_runner`` and ``git_parser`` can
share them without importing each other. ``git_parser`` re-exports every one,
so ``from src.git_parser import GitParserError`` keeps working.
"""

from __future__ import annotations


class GitParserError(Exception):
    """Base class for every error raised while reading a repository."""


class RepositoryNotFoundError(GitParserError):
    """The path does not exist, is not a directory or cannot be accessed."""


class NotAGitRepositoryError(GitParserError):
    """The directory exists but is not inside a Git repository."""


class GitNotInstalledError(GitParserError):
    """The ``git`` executable could not be started."""


class GitCommandError(GitParserError):
    """Git ran but failed, or produced output that could not be understood."""


class RefNotFoundError(GitParserError):
    """A branch or other ref that was asked for does not exist locally."""
