"""Command-line entry point for RepoVitals.

Run from the project root with:

    python -m src.main path/to/repository

This module only handles arguments, output streams and exit codes. Reading
Git belongs in ``git_parser``; metrics and their formatting in ``analyzer``.
"""

from __future__ import annotations

import argparse
import io
import sys
from collections.abc import Sequence
from pathlib import Path

from . import __version__
from .analyzer import analyze_commits, format_summary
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

exit codes:
  {EXIT_OK:<5}success
  {EXIT_ERROR:<5}the repository could not be analyzed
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
    # Not a truth test: an empty path is a mistake to report, not a missing one.
    if args.repository is None:
        parser.print_help()
        return EXIT_OK
    try:
        return _report(args.repository)
    except GitParserError as exc:
        print(f"{PROG}: error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print(f"{PROG}: interrupted", file=sys.stderr)
        return EXIT_INTERRUPTED


def _report(path: str) -> int:
    analysis = analyze_commits(get_commits(path))
    # A redirected Windows console cannot encode every author name.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="replace")
    print(format_summary(analysis, repository=str(Path(path).resolve())))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
