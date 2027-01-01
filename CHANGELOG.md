# Changelog

Notable changes to RepoVitals. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Branch analysis with `--branches`: local and remote-tracking branches,
  the current branch or a detached `HEAD`, the default branch (and how it
  was found), commits per branch, commits ahead of and behind a base
  branch, last activity, stale branches and branches fully merged into the
  base. It reads local data only and never fetches or changes a ref.
- `--base BRANCH` to choose the comparison branch and `--stale-days DAYS`
  to set the inactivity threshold (default 90).
- `branch_parser` and `branch_analyzer` modules, usable from Python, and a
  document on the commands and rules (`docs/branch-analysis.md`).

- `get_refs()` lists branches, remote branches, tags and other refs, with the
  checked-out branch, the commit an annotated tag points at, and aliases such
  as `origin/HEAD`.
- A `Ref` record, and a design document on the module layout
  (`docs/architecture.md`).

### Changed

- Starting Git now happens in one module, `git_runner`, which every Git
  command goes through and which also returns Git's output.
- `Commit` and `Person` moved to a shared `models` module. Importing them
  from `git_parser` still works, and the report and JSON export are
  unchanged.

## [0.1.0] - 2026-12-29

First public release.

### Added

- Git history parser that streams `git log` output and handles merges, empty
  and bare repositories, non-English text and unreadable dates.
- Commit and contributor metrics: totals, commits per contributor, most active
  contributor, first and latest commit, daily average and commits per month.
- Command-line interface with a terminal report and documented exit codes.
- JSON export with `--export`, and `--force` to replace an existing file.
- Research notes on Git internals and the extraction format.

### Fixed

Problems found while preparing the release:

- Piping the report to a program that stops reading early, such as `head`, no
  longer prints a Python error.
- A report that cannot be printed, for example because the disk is full, now
  gives a clear error and exit code 1.
- A repository path that cannot be accessed is reported as an error instead of
  causing a traceback on some Python versions.
- An export file name that is too long is no longer reported as a missing
  folder on Windows.
