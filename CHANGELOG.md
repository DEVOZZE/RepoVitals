# Changelog

Notable changes to RepoVitals. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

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
