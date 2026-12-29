"""JSON export layer.

Responsibility: turn an analysis and its commits into a JSON document, and
write that document to disk. This module never calls Git and computes no
metrics; those belong in ``git_parser`` and ``analyzer``.

Conventions of the document:

- Dates are ISO 8601 strings with an offset, or ``null`` when unknown. Summary
  dates are in UTC, as in ``analyzer``. Dates of individual commits keep the
  offset that Git recorded.
- ``SCHEMA_VERSION`` changes when a key is renamed, removed or changes meaning,
  not when one is added.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

from .analyzer import ContributorCommits, RepositoryAnalysis
from .git_parser import Commit, Person

SCHEMA_VERSION = 1


class ExportError(Exception):
    """The report could not be written."""


def build_report(
    analysis: RepositoryAnalysis, commits: Iterable[Commit], repository: Path
) -> dict[str, Any]:
    """Arrange the results as plain data that ``json`` can serialize.

    ``commits`` should be the ones ``analysis`` was computed from; their order
    is kept.
    """
    return {
        "schema_version": SCHEMA_VERSION,
        "repository": {"name": repository.name, "path": str(repository)},
        "summary": {
            "total_commits": analysis.total_commits,
            "undated_commits": analysis.undated_commits,
            "contributor_count": analysis.contributor_count,
            # A list, because several contributors can be tied.
            "most_active_contributors": [
                _contributor(c) for c in analysis.most_active
            ],
            "first_commit_at": _date(analysis.first_commit_at),
            "latest_commit_at": _date(analysis.latest_commit_at),
        },
        "contributors": [_contributor(c) for c in analysis.contributors],
        "commit_frequency": {
            "average_per_day": analysis.average_commits_per_day,
            "by_month": [
                # isoformat pads the year to four digits; strftime may not.
                {"month": m.start.isoformat()[:7], "commits": m.commits}
                for m in analysis.commits_by_month
            ],
        },
        "commits": [_commit(c) for c in commits],
    }


def write_report(
    report: dict[str, Any], path: str | os.PathLike[str], *, overwrite: bool = False
) -> Path:
    """Write ``report`` as indented UTF-8 JSON and return its absolute path.

    An existing file is left alone unless ``overwrite`` is true. Missing
    folders are not created. Every failure to write raises ``ExportError``.
    """
    if not os.fspath(path):
        raise ExportError("Export path is empty")
    target = Path(path)
    # Serialized before the file is opened, so a failure here cannot damage it.
    # A path that is not valid UTF-8 holds lone surrogates, which
    # backslashreplace turns into valid JSON escapes.
    text = json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False)
    data = (text + "\n").encode("utf-8", errors="backslashreplace")

    try:
        if target.is_dir():
            raise ExportError(f"Export path is a directory: {target}")
        # "x" checks and creates in one step, so no file can slip in between.
        with open(target, "wb" if overwrite else "xb") as file:
            try:
                file.write(data)
                file.flush()
            except BaseException:
                if not overwrite:  # Then the partial file is ours to remove.
                    file.close()
                    target.unlink(missing_ok=True)
                raise
        return target.resolve()
    except FileExistsError as exc:
        raise ExportError(f"Export file already exists: {target}") from exc
    except OSError as exc:
        # Windows also reports a file name that is too long as "not found".
        if isinstance(exc, FileNotFoundError) and not target.parent.is_dir():
            raise ExportError(
                f"Export folder does not exist: {target.parent}"
            ) from exc
        reason = exc.strerror or exc
        raise ExportError(f"Could not write {target}: {reason}") from exc


def _contributor(contributor: ContributorCommits) -> dict[str, Any]:
    return {
        "name": contributor.name,
        "email": contributor.email,
        "commits": contributor.commits,
        "is_known": contributor.is_known,
    }


def _commit(commit: Commit) -> dict[str, Any]:
    return {
        "hash": commit.hash,
        "parents": list(commit.parents),
        "author": _person(commit.author),
        "authored_at": _date(commit.authored_at),
        "committer": _person(commit.committer),
        "committed_at": _date(commit.committed_at),
        "subject": commit.subject,
        "body": commit.body,
    }


def _person(person: Person) -> dict[str, str]:
    return {"name": person.name, "email": person.email}


def _date(value: datetime | None) -> str | None:
    return value.isoformat() if value else None
