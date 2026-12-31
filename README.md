# RepoVitals

> Turn a Git repository's history into engineering insight.

RepoVitals is a command-line tool that reads the history of a local Git
repository and reports who contributes, how often, and when. Results are shown
as a short terminal report or saved as JSON for other tools.

It needs only Python and Git: no other packages, no network access, and
no changes to the repository it reads.

**Author:** [DEVOZZE](https://github.com/DEVOZZE) ·
**Version:** 0.1.0 ([changelog](CHANGELOG.md))

![RepoVitals analyzing its own repository](docs/images/sample-output.png)

## Contents

- [Why RepoVitals?](#why-repovitals)
- [Features](#features)
- [Technology stack](#technology-stack)
- [Installation](#installation)
- [Usage](#usage)
- [JSON export](#json-export)
- [Architecture](#architecture)
- [Testing](#testing)
- [Current limitations](#current-limitations)
- [Roadmap](#roadmap)

## Why RepoVitals?

Every repository records how a codebase actually evolves. That data is rarely
examined because `git log` output is hard to read at scale. RepoVitals turns it
into structured insights a developer or team lead can act on.

## Features

- **Commit totals and dates:** total commits, first and latest commit.
- **Contributors:** commits per person, grouped by email, and the most active
  contributor, including ties.
- **Activity:** average commits per day and commits per month. Quiet months
  are shown too.
- **JSON export:** every metric plus the details of each commit.
- **Safe with real histories:** merges, empty repositories, bare repositories,
  non-English names, multi-line messages and broken dates are all handled.
- **Suitable for scripts:** clear error messages and documented exit codes.

## Technology stack

| Part | Used for |
|------|----------|
| Python 3.10+ | Standard library only at runtime |
| Git CLI | Source of all repository data |
| pytest | Tests (development only) |

## Installation

You need **Python 3.10+** and **Git** on your `PATH`. Nothing else has to be
installed to run RepoVitals:

```bash
git clone https://github.com/DEVOZZE/RepoVitals.git
cd RepoVitals
python -m src.main --version
```

On some systems the command is `python3` instead of `python`.

## Usage

Run RepoVitals from its own folder and pass the path of any local Git
repository. Put quotes around a path that contains spaces.

```bash
python -m src.main path/to/repository
python -m src.main .                                  # the current directory
python -m src.main . --export report.json             # also save as JSON
python -m src.main . --export report.json --force     # replace an existing file
```

### Commands and options

| Argument | Meaning |
|----------|---------|
| `repository` | Path to a local Git repository. Without it, the help is shown. |
| `--export FILE` | Also write the analysis to `FILE` as JSON. |
| `--force` | Let `--export` replace an existing file. |
| `--version` | Show the version. |
| `-h`, `--help` | Show the help. |

### How to read the numbers

- The report covers the history reachable from `HEAD`, including merge commits.
- Dates are author dates in UTC.
- Contributors are identified by email, ignoring upper and lower case.
- The daily average covers every calendar day from the first commit to the
  latest, including days without commits.

### Exit codes

The report goes to standard output and errors go to standard error.

| Exit code | Meaning |
|-----------|---------|
| 0 | Success, including a repository with no commits |
| 1 | The repository could not be analyzed, or a report could not be written |
| 2 | Invalid command-line arguments |
| 130 | Interrupted with Ctrl+C |

## JSON export

`--export` saves the analysis, including every commit, as UTF-8 JSON. An
existing file is never replaced unless you add `--force`, and missing folders
are not created. A shortened example:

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
  that cannot be read is `null`.
- `is_known` is `false` for the group of commits that have no author details.
- `schema_version` changes when a key is renamed, removed or changes meaning.

**Privacy:** the file contains names, email addresses, commit messages and a
local path. Check it before sharing it.

## Architecture

Data moves one way, and each module has one job:

```text
Git CLI -> git_runner.py -> git_parser.py -> analyzer.py -> main.py      terminal report
                                                        \-> exporter.py  JSON file
```

| Module | Responsibility |
|--------|----------------|
| `src/git_runner.py` | Starts Git safely and returns its output. The only module that creates a Git process. |
| `src/git_parser.py` | Chooses the Git commands and turns their output into records: commits and refs. |
| `src/models.py` | The records shared by every module: `Commit`, `Person` and `Ref`. |
| `src/errors.py` | The errors raised when a repository cannot be read. |
| `src/analyzer.py` | Computes metrics from commits and formats the terminal report. |
| `src/exporter.py` | Builds the JSON document and writes the file. |
| `src/main.py` | Handles arguments, output and exit codes. |

The reasons behind this layout are in
[docs/architecture.md](docs/architecture.md).

```text
RepoVitals/
├── src/                     # The modules above
├── tests/                   # One test file per module
├── docs/
│   ├── architecture.md      # Module layout and design decisions
│   ├── git-internals.md     # How Git stores history, and why the parser works as it does
│   ├── images/              # Pictures used in this README
│   └── releases/            # Release notes
├── CHANGELOG.md
└── requirements.txt         # Development dependencies
```

The modules can also be used from Python:

```python
from src.analyzer import analyze_commits
from src.git_parser import iter_commits

analysis = analyze_commits(iter_commits("path/to/repo"))
print(analysis.total_commits, analysis.average_commits_per_day)
```

Branches, remote branches and tags can be listed too. They are not part of
the report yet:

```python
from src.git_parser import get_refs

for ref in get_refs("path/to/repo"):
    print(ref.kind, ref.short_name, ref.commit, "(checked out)" if ref.is_head else "")
```

## Testing

```bash
# 1. Create and activate a virtual environment
python -m venv .venv
.venv\Scripts\Activate.ps1      # Windows (PowerShell)
source .venv/bin/activate       # macOS / Linux

# 2. Install the development dependencies
python -m pip install -r requirements.txt

# 3. Run the tests
python -m pytest
```

The parser and command-line tests create temporary Git repositories, so Git
must be installed.

## Current limitations

- It runs from a clone. There is no `pip install` package yet.
- Only commit metadata is analyzed, not changed files or lines.
- Only history reachable from `HEAD` is covered. Other branches are not, and a
  shallow clone gives results for the downloaded commits only.
- A person who commits with two email addresses counts as two contributors.
  `.mailmap` files are not applied.
- The whole history is held in memory, which matters for very large
  repositories.
- `--force` replaces a file in place, so a failed write, such as on a full
  disk, loses the old report.

## Roadmap

- File activity: most-changed files and churn
- Hotspots: files with a high change frequency
- Branches: inventory, staleness and merge activity
- Ownership: lines changed per contributor and knowledge silos
- A summary of repository health indicators
- An installable package with a `repovitals` command
