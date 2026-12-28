# RepoVitals

> Turn a Git repository's history into engineering insight.

RepoVitals is a command-line developer tool that analyzes Git repositories and
extracts insights from commit history, contributors, branches, file activity,
code hotspots, and overall repository health.

**Author:** [DEVOZZE](https://github.com/DEVOZZE)

---

## Why RepoVitals?

Every repository records how a codebase actually evolves: who changes what,
how often, and where the churn concentrates. That data is rarely examined
because `git log` output is hard to read at scale. RepoVitals turns it into
structured insights a developer or team lead can act on.

## Objectives

- Parse Git history reliably through the Git CLI, with no heavy dependencies.
- Compute clear, verifiable metrics about contributors, files, and activity.
- Surface risk signals such as hotspots and knowledge silos.
- Export results as JSON for use in other tools and pipelines.
- Stay modular, tested, and easy to extend one phase at a time.

## Planned Features

| Area | Feature |
|------|---------|
| Commits | Commit counts, timelines, and activity over time |
| Contributors | Per-author commits, lines changed, ownership |
| Branches | Branch inventory, staleness, merge activity |
| Files | Most-changed files and churn per file |
| Hotspots | Files with high change frequency (likely risk areas) |
| Health | A summary of repository health indicators |
| Export | Machine-readable JSON reports |

## Technology Stack

- **Python 3.10+**: standard library only at runtime
- **Git CLI**: the source of all repository data
- **argparse**: command-line interface
- **json**: data export
- **pytest**: testing

## Project Structure

```
RepoVitals/
├── src/
│   ├── __init__.py      # Package metadata (version, author)
│   ├── main.py          # CLI entry point (argparse)
│   ├── git_parser.py    # Runs Git commands, parses raw output
│   └── analyzer.py      # Computes insights from parsed data
├── tests/
│   ├── test_cli.py      # Command-line interface tests
│   ├── test_parser.py   # Git parser tests
│   └── test_analyzer.py # Analytics tests
├── sample_repo/         # Fixture repository for testing (planned)
├── docs/                # Design notes and documentation
├── requirements.txt     # Development dependencies
└── .gitignore
```

## Installation

RepoVitals needs **Python 3.10+** and **Git** on your `PATH`. It has no other
runtime dependencies, so cloning the repository is enough to run it.

```bash
git clone https://github.com/DEVOZZE/RepoVitals.git
cd RepoVitals
```

## Usage

Run these from the RepoVitals folder and pass the path of any local Git
repository:

```bash
python -m src.main path/to/repository
python -m src.main .            # the current directory
python -m src.main --help
python -m src.main --version
```

Put quotes around a path that contains spaces. Example output:

```text
RepoVitals Repository Analysis
Repository: /home/you/projects/RepoVitals

Overview
  Total Commits: 9
  Contributors: 1
  Most Active Contributor: DEVOZZE (9 commits)

Activity
  First Commit: 2026-12-21 15:19 UTC
  Latest Commit: 2026-12-27 05:08 UTC
  Average Commits Per Day: 1.29

Commits by Contributor
  DEVOZZE: 9

Commits by Month
  2026-12: 9
```

The report covers the history reachable from `HEAD`. Dates are author dates in
UTC, and contributors are identified by email.

The report goes to standard output and errors go to standard error. The exit
code tells scripts what happened:

| Exit code | Meaning |
|-----------|---------|
| 0 | Success, including a repository with no commits |
| 1 | The repository could not be analyzed (bad path, not a Git repository, Git missing) |
| 2 | Invalid command-line arguments |
| 130 | Interrupted with Ctrl+C |

### Use from Python

```python
from src.analyzer import analyze_commits
from src.git_parser import iter_commits

analysis = analyze_commits(iter_commits("path/to/repo"))
print(analysis.total_commits, analysis.average_commits_per_day)
```

## Development

```bash
# 1. Create and activate a virtual environment
python -m venv .venv
# Windows (PowerShell)
.venv\Scripts\Activate.ps1
# macOS / Linux
source .venv/bin/activate

# 2. Install development dependencies
python -m pip install -r requirements.txt

# 3. Run the tests
python -m pytest -v
```

## Development Status

| Phase | Description | Status |
|-------|-------------|--------|
| Day 1 | Project structure, CLI skeleton, tests, docs | ✅ Complete |
| Research | Git internals research and extraction design ([docs/git-internals.md](docs/git-internals.md)) | ✅ Complete |
| Parsing | Commit history parser (`src/git_parser.py`) | ✅ Complete |
| Analytics | Commit and contributor metrics (`src/analyzer.py`) | ✅ Complete |
| CLI | Command-line interface (`src/main.py`) | ✅ Complete |
| Next | File activity and hotspots | ⏳ Planned |
