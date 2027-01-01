# Architecture and Design Decisions

How RepoVitals is put together, and why. [git-internals.md](git-internals.md)
explains the Git side: object model, output formats and parsing pitfalls.
This document covers the Python side.

## Layers

Data moves one way. Each module depends only on the ones below it:

```text
                    main.py                      arguments, output, exit codes
           /           |          \
   analyzer.py   exporter.py   branch_analyzer.py   metrics and reports | JSON
           \       /                   |
          git_parser.py  <----  branch_parser.py    which Git commands, output -> records
          /         \                  |
  git_runner.py    models.py  <--------+            starting Git | records
          \
        errors.py                                   shared exception types
```

| Module | Responsibility | Never does |
|--------|----------------|------------|
| `models.py` | Immutable records of what Git stores | Run Git, compute metrics |
| `errors.py` | The exception hierarchy, rooted at `GitParserError` | Anything else |
| `git_runner.py` | Starts Git safely; returns exit code and bytes | Know about commits or refs |
| `git_parser.py` | Chooses commands and formats; builds records | Start processes itself, compute metrics |
| `branch_parser.py` | Branch commands; builds a `BranchSnapshot` | Interpret it, contact a remote, change a ref |
| `analyzer.py` | Metrics and the terminal report | Call Git |
| `branch_analyzer.py` | Staleness, merge status and the branch report | Call Git |
| `exporter.py` | The JSON document and writing it | Call Git, compute metrics |
| `main.py` | The command line | Contain logic the others own |

## Decisions

### 1. One module starts Git

**Decision:** every Git process is created by `git_runner`, through
`run_git` (short commands, output collected) or `stream_git` (long output,
read as a stream).

**Why:** the safety rules (argument lists, `-C`, no pager, no stdin,
`LC_ALL=C`, removing `GIT_DIR` and similar variables, decoding as UTF-8)
used to be private helpers in `git_parser`, and the helper for short commands
threw standard output away. Branch, file and blame extraction will all need
Git output, so those rules now live in one place that every extractor
reuses, and none of them can forget one.

`run_git` returns failures instead of raising them, because a non-zero exit
code is often an answer (`rev-parse --verify` on an empty repository).
`stream_git` raises after the stream ends, because for `git log` a failure
means the data is incomplete.

### 2. Models in their own module

**Decision:** `Person`, `Commit`, `Ref` and the branch records
(`HeadState`, `BranchTip`, `BranchSnapshot`) live in `models.py`.
`git_parser` re-exports `Person` and `Commit`, so existing imports keep
working.

**Why:** `analyzer` and `exporter` only need the records, but used to import
them from the module that runs Git. Separating them keeps the analysis layer
free of process code, and gives later records (such as file changes) an
obvious home.

### 3. Refs are listed separately from commits

**Decision:** `get_refs()` lists refs with `git for-each-ref`. `Commit` does
not carry the refs that point at it.

**Why:**

- `for-each-ref` gives full ref names (`refs/heads/x` and
  `refs/remotes/origin/x` cannot be confused), the peeled commit of an
  annotated tag, the checked-out branch and symbolic refs, all in fixed
  fields. The `%D` decoration in `git log` gives short names that can be
  ambiguous, and it depends on `log.decorate` settings.
- Only a handful of commits are ref tips, so adding a field to every commit
  wastes memory on large histories.
- Joining the two by hash is easy where it is needed (`Ref.commit` matches
  `Commit.hash`).

Ref names cannot contain a newline or NUL, so the output is one ref per line
with NUL between fields. `--sort=refname` is explicit so `branch.sort` or
`tag.sort` settings cannot change the order.

### 4. Ref kind is derived from the name

**Decision:** `Ref.kind` (`branch`, `remote`, `tag` or `other`) and
`Ref.short_name` are properties computed from the full name, not stored
fields.

**Why:** the name already says it, so a stored kind could only disagree
with it. Unknown namespaces (`refs/stash`, `refs/notes/*`, `refs/pull/*`)
are kept as `other` instead of being dropped, so later analysis can decide
what to do with them.

### 5. Ref targets: `target` and `commit`

**Decision:** `Ref.target` is the object the ref points at, and
`Ref.commit` is the commit reached by following tags, or `None`.

**Why:** an annotated tag points at a tag object, not a commit. Branch and
release analysis need the commit, but the tag object hash is the ref's real
value. A tag on a file or tree has no commit, and `None` says so honestly.

### 6. Branch analysis is split into extraction and interpretation

**Decision:** `branch_parser` runs Git and returns a `BranchSnapshot` of
facts: tips, dates, counts, ahead/behind, `HEAD`, remotes. `branch_analyzer`
turns a snapshot into a `BranchAnalysis` (stale, merged, current, default)
and formats it. `now` and the stale threshold are parameters.

**Why:** the same split as `git_parser` and `analyzer`. Staleness and
merge rules can be tested with hand-built snapshots and a fixed date, with
no repository and no clock. Ahead and behind counts need Git's commit
graph, so they are measured during extraction, against a base chosen by
the caller; the analyzer only reads them.

The commands, the default-branch rules and the edge cases are in
[branch-analysis.md](branch-analysis.md).

### 7. Nothing contacts a remote

**Decision:** branch extraction uses only commands that read the local
repository. It never fetches, and the report labels remote-tracking
branches as "as of the last fetch".

**Why:** an analysis tool that fetches changes the repository it reads, can
hang on a password prompt or a dead network, and gives different answers
for the same repository depending on when it ran. A test records which Git
commands are started and fails if a network command appears.

### 8. Backward compatibility

- Every import used before keeps working: `from src.git_parser import
  Commit, Person, GitParserError, ...`.
- `iter_commits`, `get_commits` and `validate_repository` keep their
  signatures and behavior.
- The terminal report and the JSON document are byte-for-byte the same as
  in v0.1.0, so `schema_version` stays 1. The branch report is added only
  with `--branches`.

## Known weaknesses, not yet addressed

These are deliberate leftovers, recorded so they are fixed on purpose:

- **The whole history is held in memory.** `main` turns the commit stream
  into a list because both the analysis and the export read it, and
  `analyze_commits` makes its own list too. Every metric that is added
  makes another pass. A single-pass design, where metrics consume one
  stream, will matter for very large repositories.
- **Each extraction validates the repository again.** `get_commits`,
  `get_refs` and `get_branch_snapshot` each run `rev-parse --git-dir`. That is one extra short process
  per call: cheap now, worth a shared repository handle once there are many
  extractors.
- **Test helpers are duplicated.** `test_parser.py`, `test_cli.py` and
  `test_git_runner.py` each build repositories their own way, and only some
  of them isolate the user's Git configuration. A shared `conftest.py` would
  remove the duplication.
