"""Command-line entry point for RepoVitals.

Run from the project root with:

    python -m src.main path/to/repository

This module only handles arguments, output streams and exit codes. Reading
Git belongs in ``git_parser`` and ``branch_parser``; metrics and their
formatting in ``analyzer`` and ``branch_analyzer``; the JSON report in
``exporter``.
"""

from __future__ import annotations

import argparse
import errno
import io
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from . import __version__
from .analyzer import analyze_commits, format_summary
from .branch_analyzer import DEFAULT_STALE_DAYS, analyze_branches, format_branch_report
from .branch_parser import get_branch_snapshot
from .exporter import ExportError, build_report, write_report
from .git_parser import GitParserError, get_commits

PROG = "repovitals"

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2  # Used by argparse itself; listed here for reference.
EXIT_INTERRUPTED = 130  # The shell convention for Ctrl+C.

_EPILOG = f"""\
examples:
  python -m src.main .                    analyze the current directory
  python -m src.main path/to/repository   analyze another repository
  python -m src.main . --export report.json
                                          also save the analysis as JSON
  python -m src.main . --branches         also analyze branches
  python -m src.main . --branches --base develop --stale-days 30
                                          compare with develop, stale after 30 days

exit codes:
  {EXIT_OK:<5}success
  {EXIT_ERROR:<5}the repository could not be analyzed or a report not written
  {EXIT_USAGE:<5}invalid command-line arguments
  {EXIT_INTERRUPTED:<5}interrupted with Ctrl+C
"""


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser.

    Kept separate from ``main`` so tests can inspect the parser directly.
    """
    parser = argparse.ArgumentParser(
        prog=PROG,
        description="Analyze a local Git repository and summarize its history.",
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "repository",
        nargs="?",
        help="path to a local Git repository; without it, this help is shown",
    )
    parser.add_argument(
        "--export",
        metavar="FILE",
        help="also write the analysis to FILE as JSON; an existing file is kept",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="let --export replace an existing file",
    )
    branches = parser.add_argument_group("branch analysis")
    branches.add_argument(
        "--branches",
        action="store_true",
        help="also analyze local and remote-tracking branches (never fetches)",
    )
    branches.add_argument(
        "--base",
        metavar="BRANCH",
        help="branch to compare the others with; default: the default branch",
    )
    branches.add_argument(
        "--stale-days",
        metavar="DAYS",
        type=_positive_int,
        default=None,
        help=f"days without commits before a branch is stale (default {DEFAULT_STALE_DAYS})",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return a process exit code.

    ``argv`` defaults to ``sys.argv[1:]``; passing a list makes this testable.
    Invalid arguments make argparse raise ``SystemExit(2)``.
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.force and args.export is None:
        parser.error("--force requires --export")
    for option, value in (("--base", args.base), ("--stale-days", args.stale_days)):
        if value is not None and not args.branches:
            parser.error(f"{option} requires --branches")
    # Not a truth test: an empty path is a mistake to report, not a missing one.
    if args.repository is None:
        if args.export is not None:
            parser.error("--export requires a repository")
        parser.print_help()
        return EXIT_OK
    try:
        return _report(args)
    except (GitParserError, ExportError) as exc:
        print(f"{PROG}: error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print(f"{PROG}: interrupted", file=sys.stderr)
        return EXIT_INTERRUPTED


def _report(args: argparse.Namespace) -> int:
    path, export, force = args.repository, args.export, args.force
    commits = get_commits(path)
    analysis = analyze_commits(commits)
    # Read before exporting, so an unknown --base leaves no file behind.
    branches = None
    if args.branches:
        snapshot = get_branch_snapshot(path, base=args.base)
        stale_days = args.stale_days or DEFAULT_STALE_DAYS
        branches = analyze_branches(snapshot, stale_days=stale_days)
    repository = Path(path).resolve()
    # Exported first, so a failure leaves standard output empty.
    exported = None
    if export is not None:
        report = build_report(analysis, commits, repository)
        exported = write_report(report, export, overwrite=force)
    # A redirected Windows console cannot encode every author name.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="replace")
    text = format_summary(analysis, repository=str(repository))
    if branches is not None:
        text += "\n\n" + format_branch_report(branches)
    if exported is not None:
        text += f"\n\nJSON report written to: {exported}"
    return _print_report(text)


def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a whole number: {value!r}") from None
    if number < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1, not {number}")
    return number


def _print_report(text: str) -> int:
    try:
        # Flushed here, because an error at exit could no longer be handled.
        print(text, flush=True)
    except OSError as exc:
        # Python flushes again at exit; this keeps it from failing again.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        if _is_closed_pipe(exc):
            return EXIT_OK  # The reader, such as `head`, has seen enough.
        reason = exc.strerror or exc
        print(f"{PROG}: error: Could not print the report: {reason}", file=sys.stderr)
        return EXIT_ERROR
    return EXIT_OK


def _is_closed_pipe(exc: OSError) -> bool:
    # Windows reports a closed pipe as an invalid argument.
    return isinstance(exc, BrokenPipeError) or (
        sys.platform == "win32" and exc.errno == errno.EINVAL
    )


if __name__ == "__main__":
    sys.exit(main())
