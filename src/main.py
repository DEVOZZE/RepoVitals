"""Command-line entry point for RepoVitals.

Run from the project root with:

    python -m src.main --help

Analysis subcommands are added here as each development phase lands.
"""

from __future__ import annotations

import argparse
import io
import sys
from collections.abc import Sequence

from . import __version__
from .analyzer import analyze_commits, format_summary
from .git_parser import GitParserError, get_commits

PROG = "repovitals"


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level argument parser.

    Kept separate from ``main`` so tests can inspect the parser directly.
    """
    parser = argparse.ArgumentParser(
        prog=PROG,
        description="Analyze Git repositories and extract engineering insights.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    commands = parser.add_subparsers(dest="command", metavar="command")
    analyze = commands.add_parser(
        "analyze", help="print a summary of a repository's commit history"
    )
    analyze.add_argument(
        "path", nargs="?", default=".", help="repository to read (default: .)"
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return a process exit code.

    ``argv`` defaults to ``sys.argv[1:]``; passing a list makes this testable.
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "analyze":
        return _analyze(args.path)
    parser.print_help()
    return 0


def _analyze(path: str) -> int:
    try:
        commits = get_commits(path)
    except GitParserError as exc:
        print(f"{PROG}: error: {exc}", file=sys.stderr)
        return 1
    # A redirected Windows console cannot encode every author name.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="replace")
    print(format_summary(analyze_commits(commits)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
