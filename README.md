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
│   ├── analyzer.py      # Computes insights from parsed data
│   └── exporter.py      # Builds and writes the JSON report
├── tests/
│   ├── test_cli.py      # Command-line interface tests
│   ├── test_parser.py   # Git parser tests
│   ├── test_analyzer.py # Analytics tests
│   └── test_exporter.py # JSON export tests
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

### Export to JSON

Add `--export` to also save the analysis, including every commit, as JSON. The
normal report is still printed.

```bash
python -m src.main path/to/repository --export report.json
python -m src.main . --export "../reports/my project.json"
python -m src.main . --export report.json --force   # replace an existing file
```

An existing file is never replaced unless you add `--force`. Missing folders
are not created. A shortened example of the file:

```json
{
  "schema_version": 1,
  "repository": {
    "name": "RepoVitals",
    "path": "/home/you/projects/RepoVitals"
  },
  "summary": {
    "total_commits": 9,
    "undated_commits": 0,
    "contributor_count": 1,
    "most_active_contributors": [
      {"name": "DEVOZZE", "email": "you@example.com", "commits": 9, "is_known": true}
    ],
    "first_commit_at": "2026-12-21T15:19:00+00:00",
    "latest_commit_at": "2026-12-27T05:08:00+00:00"
  },
  "contributors": [
    {"name": "DEVOZZE", "email": "you@example.com", "commits": 9, "is_known": true}
  ],
  "commit_frequency": {
    "average_per_day": 1.2857142857142858,
    "by_month": [
      {"month": "2026-12", "commits": 9}
    ]
  },
  "commits": [
    {
      "hash": "62e7291...",
      "parents": ["8f0e775...", "efac69e..."],
      "author": {"name": "DEVOZZE", "email": "you@example.com"},
      "authored_at": "2026-12-27T10:38:00+05:30",
      "committer": {"name": "GitHub", "email": "noreply@github.com"},
      "committed_at": "2026-12-27T10:38:00+05:30",
      "subject": "Merge pull request #2",
      "body": ""
    }
  ]
}
```

- `most_active_contributors` is a list because contributors can be tied.
- Summary dates are in UTC. Commit dates keep the offset Git recorded. A date
  Git recorded incorrectly is `null`.
- `is_known` is `false` for the group of commits that have no author details.
- The file contains names, email addresses and a local path, so check it
  before sharing it.

### Scope and exit codes

The report covers the history reachable from `HEAD`. Dates are author dates in
UTC, and contributors are identified by email.

The report goes to standard output and errors go to standard error. The exit
code tells scripts what happened:

| Exit code | Meaning |
|-----------|---------|
| 0 | Success, including a repository with no commits |
| 1 | The repository could not be analyzed (bad path, not a Git repository, Git missing) or the JSON report could not be written |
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
| Export | JSON report export (`src/exporter.py`) | ✅ Complete |
| Next | File activity and hotspots | ⏳ Planned |
