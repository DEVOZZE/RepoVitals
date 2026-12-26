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
│   └── test_parser.py   # Unit tests
├── sample_repo/         # Fixture repository for testing (planned)
├── docs/                # Design notes and documentation
├── requirements.txt     # Development dependencies
└── .gitignore
```

## Getting Started

```bash
# 1. Create and activate a virtual environment
python -m venv .venv
# Windows (PowerShell)
.venv\Scripts\Activate.ps1
# macOS / Linux
source .venv/bin/activate

# 2. Install development dependencies
python -m pip install -r requirements.txt

# 3. Run the CLI
python -m src.main --help
python -m src.main --version

# 4. Run the tests
python -m pytest -v
```

## Development Status

| Phase | Description | Status |
|-------|-------------|--------|
| Day 1 | Project structure, CLI skeleton, tests, docs | ✅ Complete |
| Research | Git internals research and extraction design ([docs/git-internals.md](docs/git-internals.md)) | ✅ Complete |
| Parsing | Commit history parser (`src/git_parser.py`) | ✅ Complete |
| Next | History analysis | ⏳ Planned |

The analysis engine is **not implemented yet**. The CLI currently supports
`--help` and `--version` only; the parser is available from Python:

```python
from src.git_parser import iter_commits

for commit in iter_commits("path/to/repo"):
    print(commit.short_hash, commit.author.name, commit.subject)
```
