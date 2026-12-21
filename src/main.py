"""Command-line entry point for RepoVitals.

Run from the project root with:

    python -m src.main --help

Analysis subcommands are added here as each development phase lands.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from . import __version__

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
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return a process exit code.

    ``argv`` defaults to ``sys.argv[1:]``; passing a list makes this testable.
    """
    parser = build_parser()
    parser.parse_args(argv)
    # No analysis commands exist yet, so show the user what is available.
    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
