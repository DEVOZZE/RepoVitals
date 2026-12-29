# Git Internals and the Extraction Approach

> Research notes for RepoVitals. This document explains how Git stores
> history, what each `git log` variant prints, where naive parsing breaks, and
> the structured format and data model behind the parser.
> They were written before the parser; `src/git_parser.py` is the current
> implementation. Changed files (section 5.2) are not implemented yet.

All output below is real. It comes from two repositories:

- **RepoVitals itself**: 2 commits, 1 branch, linear history.
- **A throwaway demo repo**: built on purpose to include the awkward cases
  RepoVitals will meet in real projects: a merge commit, an unmerged branch,
  a rename, a binary file, a path with spaces, a non-ASCII author and filename,
  a `|` in a commit message, and an empty commit message.

Demo repo history (`git log --all --oneline --graph --decorate`):

```
* dac213f (HEAD -> main)
*   27dfe94 Merge branch 'feature'
|\
| * acdeb09 (feature) refactor: rename app.py to main.py
| | * 5b073fb (experiment) wip: experiment only on this branch
| |/
|/|
* | cecf24e chore: add notes
|/
* 445f53c docs: add files | with pipe
* f3f54cf feat: initial app
```

---

## 1. How Git commit history works

Git is a content-addressed object store. Every object is named by the hash
of its contents. Four object types matter:

| Object | What it holds |
|--------|---------------|
| **blob** | The bytes of one file. No name, no metadata. |
| **tree** | A directory listing: mode, type, hash and name for each entry. |
| **commit** | A pointer to one tree (the full snapshot), plus metadata and parents. |
| **tag** | An annotated pointer to another object. |

A commit object is small, plain text. `git cat-file -p HEAD` on RepoVitals:

```
tree 510d7e1d803382d31fe7dc5c10489c7e80289807
parent 9ed566175f83900157a89b193f86e311946266b3
author DEVOZZE <author email> 1797866896 +0530
committer DEVOZZE <author email> 1797866896 +0530

chore: rename project from GitScope to RepoVitals
```

The demo merge commit has **two** `parent` lines:

```
tree dc4b7b5f10d7c01a14a12ca87c3741eefbc3aab4
parent cecf24e8b33fd47418ad4ee8ad31f42ba5833b10
parent acdeb096c370ad7c5d2366f161bcf6e140ef1c73
author Alice Doe <alice@example.com> 1796544000 +0000
committer Alice Doe <alice@example.com> 1796544000 +0000

Merge branch 'feature'
```

Key consequences for RepoVitals:

1. **History is a graph, not a list.** Each commit points *backwards* to
   its parents. A root commit has 0 parents, a normal commit has 1, and a
   merge has 2 or more. `git log` walks this graph from a starting point.
2. **Commits store snapshots, not diffs.** "Changed files" do not exist in
   the commit object. Git computes them on demand by diffing the commit's tree
   against its parent's tree. That is why rename detection is a heuristic and
   why merge commits have no single obvious diff.
3. **Author and committer are different people and different times.** The
   author wrote the change; the committer applied it (rebase, cherry-pick,
   `git am`). Demo commit `acdeb09` was authored on Dec 3 and committed on Dec 5.
4. **Timestamps are Unix seconds plus the author's UTC offset.** The offset
   is preserved, so we can know both the absolute instant and the author's
   local time of day.
5. **Branches are just files containing a commit hash.** A branch is a
   movable label, not a container. A commit "belongs" to every branch from
   which it is reachable.
6. **The hash covers everything** (tree, parents, metadata, message), so a
   full hash is a stable, unique commit ID. Abbreviated hashes are not:
   they get longer as the repo grows.

---

## 2. The commands, demonstrated and explained

### 2.1 `git log`

```
commit 27dfe94b215db570e308baea842db6704cc4a01e
Merge: cecf24e acdeb09
Author: Alice Doe <alice@example.com>
Date:   Sun Dec 6 08:00:00 2026 +0000

    Merge branch 'feature'
```

- `commit <full hash>`: the 40-hex SHA-1 ID.
- `Merge:` only appears on merges, and shows *abbreviated* parent hashes.
  Normal commits do not show their parent at all.
- `Author:` is name and email. The committer is hidden by default.
- `Date:` is the **author** date in a human format that is locale-like and
  not ISO.
- The message is indented by 4 spaces, with the subject first, then a blank
  line, then the body.
- By default it walks **only from `HEAD`**. Commit `5b073fb` (on
  `experiment`) is not shown.

Verdict: designed for humans. Fine for reading, bad for parsing.

### 2.2 `git log --oneline`

```
dac213f
27dfe94 Merge branch 'feature'
acdeb09 refactor: rename app.py to main.py
cecf24e chore: add notes
445f53c docs: add files | with pipe
f3f54cf feat: initial app
```

This prints an abbreviated hash plus the subject line only. There is no
author, date, body or parents. Note the first line: the empty-message commit
prints a hash and a trailing space, so its subject is `""`.

Verdict: good for a quick look and for counting. It loses most of the data
we need.

### 2.3 `git log --all`

```
dac213f
5b073fb wip: experiment only on this branch      <- now visible
27dfe94 Merge branch 'feature'
...
```

`--all` starts the walk from **every ref** (all branches, remote-tracking
branches and tags) instead of just `HEAD`. Each commit is still printed
once. Demo: `git rev-list --count HEAD` is 6, and
`git rev-list --all --count` is 7.

Verdict: RepoVitals needs a deliberate choice here. Commit stats for "the
project" usually mean the default branch (`HEAD`). Contributor and branch
health reports need `--all`. Make this a parser option and don't hard-code it.

### 2.4 `git log --stat`

```
commit acdeb096c370ad7c5d2366f161bcf6e140ef1c73
Author: Bob <bob@example.com>
Date:   Thu Dec 3 12:00:00 2026 +0000

    refactor: rename app.py to main.py

 app.py  | 1 -
 main.py | 2 ++
 2 files changed, 2 insertions(+), 1 deletion(-)
```

This adds a per-file diffstat: path, total lines changed, and a `+`/`-`
histogram scaled to the terminal width, then a summary line.

Observations:

- The histogram is visual. Long paths get truncated with `...` to fit the
  width. The numbers are shown, but the bar is not data.
- **Merge commits show no stat at all** (see `27dfe94`, which prints nothing
  under its message). Git does not know which parent to diff against.
- A rename here showed up as delete + add, because the file changed too much
  for the default 50% similarity threshold (see 4.7).

Verdict: use `--numstat` (machine-readable) instead. See section 5.

### 2.5 `git branch -a`

```
$ git branch -a            # RepoVitals
* main
  remotes/origin/HEAD -> origin/main
  remotes/origin/main

$ git branch -a -vv        # demo
  experiment 5b073fb wip: experiment only on this branch
  feature    acdeb09 refactor: rename app.py to main.py
* main       dac213f
```

- `*` marks the checked-out branch. It is a display marker, not part of the
  name.
- `remotes/...` lines are remote-tracking branches. `origin/HEAD -> origin/main`
  is a **symbolic ref** (an alias), not a real branch.
- `-vv` adds the tip hash, upstream info and subject.
- Detached HEAD prints as `* (HEAD detached at ...)`.

Verdict: also a human format. For branches use
`git for-each-ref --format=... refs/heads refs/remotes` (planned for the
branch phase). The fields there are explicit and nothing has to be stripped.

### 2.6 `git log --pretty=format:...`

This is the important one. You choose exactly which fields Git prints and
what separates them:

```
$ git log --pretty=format:'%H|%P|%an|%ae|%aI|%cI|%s'      # RepoVitals
8d0a3b97...0e32cb|9ed56617...6266b3|DEVOZZE|<email>|2026-12-21T20:58:16+05:30|2026-12-21T20:58:16+05:30|chore: rename project from GitScope to RepoVitals
9ed56617...6266b3||DEVOZZE|<email>|2026-12-21T20:49:14+05:30|2026-12-21T20:49:14+05:30|chore: initialize GitScope project structure
```

Placeholders RepoVitals needs:

| Placeholder | Meaning | Example |
|-------------|---------|---------|
| `%H` | Full commit hash | `445f53ce43e4588f8a00ff2cd4a0bf275f6fee8a` |
| `%P` | Full parent hashes, space-separated (empty for root) | `cecf24e8... acdeb096...` |
| `%an` / `%ae` | Author name / email | `José Müller` / `jose@example.com` |
| `%aN` / `%aE` | Same, with `.mailmap` applied (merges a person's aliases) | |
| `%aI` | Author date, strict ISO 8601 with offset | `2026-12-02T09:00:00-08:00` |
| `%at` | Author date, Unix seconds | `1796230800` |
| `%cn` / `%ce` / `%cI` | Committer name / email / date | |
| `%s` | Subject (first paragraph, joined onto one line) | |
| `%b` | Body (everything after the subject) | |
| `%B` | Raw full message (subject + body) | |
| `%x00` | A NUL byte. `%xNN` prints any byte by its hex code. | |

The same date in three formats:

```
%ad  Wed Dec 2 09:00:00 2026 -0800      <- default, depends on --date, human
%aI  2026-12-02T09:00:00-08:00          <- strict ISO: datetime.fromisoformat() parses it
%at  1796230800                         <- no offset, timezone lost
```

Verdict: the right tool. The only question left is **which separator**,
covered next.

---

## 3. Extracting the seven target fields

| # | Field | Source | Notes |
|---|-------|--------|-------|
| 1 | Full hash | `%H` | Never use `%h` as an ID. |
| 2 | Author name | `%an` (or `%aN`) | Free text: may contain spaces, unicode, `\|`, `<`. |
| 3 | Author email | `%ae` (or `%aE`) | May be empty or not a real email (`noreply`, bots). |
| 4 | Commit date | `%aI` (+ `%cI`) | Keep both author and committer dates. |
| 5 | Message | `%s` + `%b` | Body can be multi-line and empty. Subject can be empty. |
| 6 | Parents | `%P` | `.split()` gives 0, 1 or N hashes. |
| 7 | Changed files | `--numstat -M -z` | Research only: see section 5. |

---

## 4. Parsing problems found

Each of these was reproduced in the demo repo.

1. **Delimiters inside fields.** Commit `445f53c` has the subject
   `docs: add files | with pipe`. Splitting `'%H|%an|%s'` on `|` gives
   **4 fields, not 3**. Names, subjects and bodies are free text, so no
   printable character is safe as a separator.
2. **Multi-line messages.** Bodies contain newlines, so "one commit per line"
   breaks as soon as anyone writes a body (like RepoVitals' own first commit).
3. **Empty fields.** The root commit has an empty `%P`. Commit `dac213f`
   has an empty subject *and* body. A parser that skips empty lines or
   `strip()`s too eagerly will lose fields and shift every value after them.
4. **Merge commits.** Merges have 2+ parents and **produce no file changes by
   default** in `--stat`/`--numstat`. With `-m` they repeat once per parent,
   and `27dfe94` showed both the feature diff and `notes.md`. With
   `--diff-merges=first-parent` they show only what the merge brought in.
   Counting merges naively double-counts churn.
5. **Encoding (a real Windows trap).** Git emits UTF-8 bytes. In Python on
   Windows, `subprocess.run(..., text=True)` decodes with the locale codepage
   (cp1252 here), which turns `José Müller` into `JosÃ© MÃ¼ller` **silently**,
   with no exception. We must capture bytes and decode explicitly with
   `.decode("utf-8", errors="replace")`. Separately, printing to a cp1252
   console can garble correct strings, so tests should compare strings and
   not console output.
6. **Quoted paths.** Non-ASCII or unusual filenames are C-quoted:
   `"r\303\251sum\303\251.txt"`. Spaces are *not* quoted (`my docs/read me.txt`),
   so a path can't be found by splitting on spaces either. `-z` turns quoting
   off and gives raw bytes: `résumé.txt`.
7. **Renames are heuristic.** Without detection a rename looks like delete
   plus add. With `-M` (default 50% similarity) our rename still looked like
   delete + add because the small file changed a lot. At `-M30%` it showed as
   `app.py => main.py`. Without `-z`, renames use display syntax such as
   `{old => new}` or `src/{a => b}/x.py`, which is ambiguous to parse. With
   `-z` numstat gives `added\tdeleted\t\0old\0new\0`.
8. **Binary files.** `--numstat` prints `-\t-\tlogo.bin`. The counts are
   `-`, not numbers, so `int()` crashes.
9. **`-z` adds a trailing terminator.** `--format` uses terminator
   semantics, so `git log -z` output ends with one extra NUL. Splitting gives
   one empty trailing element, which broke our first spike (65 parts instead
   of 64). Strip exactly one trailing NUL before splitting.
10. **User config changes output.** `log.showSignature`, `log.decorate`,
    `color.ui=always`, `i18n.logOutputEncoding`, `core.quotepath` and pagers
    all alter "default" output. Explicit `--format`, `--no-color` and
    `-c` overrides make output independent of the user's config.
11. **Abbreviated hashes are unstable.** `%h` and the `Merge:` line grow
    longer as the repo grows. Store full hashes only.
12. **Timezones.** `%ad` depends on `--date`, and `%at` throws away the
    offset. Only `%aI` / `%cI` keep both the instant and the local time.
13. **Scale.** Large repos have 100k+ commits. Output should be streamed
    rather than buffered as one giant string (a later concern).

---

## 5. Recommended structured output format

### 5.1 Commit metadata: NUL-separated fixed fields

```bash
git -c core.quotepath=false -c log.showSignature=false \
    log --no-color -z \
    --format='%H%x00%P%x00%an%x00%ae%x00%aI%x00%cn%x00%ce%x00%cI%x00%s%x00%b'
```

How it parses:

- Each field is separated by NUL (`%x00`), and each commit is terminated by
  NUL (`-z`). Every commit therefore yields **exactly 10 values**, so the
  output is a flat list split into chunks of 10.
- **Why NUL is safe:** a NUL byte cannot appear in a path, and `git commit`
  will not store one in a name, email or message. NUL is the only separator
  guaranteed not to collide with the data.
- Empty fields stay as empty strings in their fixed position, so nothing
  shifts.
- Fields stay in a fixed order and are mapped by position, with a sanity
  check: `len(parts) % 10 == 0`.

The spike (throwaway, not committed) that validated this ran across all 8
demo commits and both RepoVitals commits. It handled the root commit (0
parents), the merge (2 parents), `|` in the subject, the multi-line body, the
empty message and the non-ASCII author.

**Why not JSON straight from Git?** Git has no JSON output. Templates like
`--format='{"hash":"%H","subject":"%s"}'` break on any message with a `"` or
`\`. The safe route is NUL-delimited output from Git, built into a
dataclass in Python and serialized to JSON only at export.

**Why not `git cat-file --batch` / reading `.git` directly?** Both are
possible, but they need you to walk the graph, decompress and parse objects,
and compute diffs yourself. `git log` already does that correctly. The
README commits to "Git CLI, standard library only", and this format keeps
to it.

### 5.2 Changed files (research only, for a later phase)

```bash
git log -z --no-color -M --numstat --diff-merges=first-parent \
    --format='%x1e%H'
```

- `--numstat` gives `added<TAB>deleted<TAB>path`, plain numbers with no
  histogram. Binary files show `-`.
- `-z` makes paths raw and unquoted, and splits renames into separate old
  and new paths.
- `-M` turns on rename detection, with a threshold we choose.
- `--diff-merges=first-parent` gives merges one well-defined diff.
- `%x1e` (record separator) marks where each commit's file list starts.

Open decisions for that phase:

- One pass (metadata + numstat together) versus two passes joined by hash.
  Two passes are simpler to parse and test.
- Merge policy: default to first-parent, or skip merges for churn metrics.
- Rename threshold: Git's default 50% versus something lower.

### 5.3 Parser rules

1. Use `subprocess.run([...list...], capture_output=True, check=True)`:
   never `shell=True`, never `text=True`.
2. Decode with `.decode("utf-8", errors="replace")`.
3. Pass `-C <repo path>` rather than changing the working directory.
4. Always use an explicit `--format`, plus `--no-color` and the `-c`
   overrides above.
5. Strip one trailing NUL, split on NUL, check the field count, chunk.
6. Parse dates with `datetime.fromisoformat()` and split parents with
   `str.split()`.

---

## 6. Python data model

Standard library only, immutable, typed. Python 3.10+, which matches the
README.

```python
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True, slots=True)
class Person:
    """An author or committer identity as recorded in the commit."""

    name: str
    email: str


@dataclass(frozen=True, slots=True)
class FileChange:
    """One file touched by a commit. Populated in a later phase."""

    path: str                  # new path (after a rename)
    old_path: str | None       # set only for renames/copies
    added: int | None          # None for binary files ("-" in numstat)
    deleted: int | None

    @property
    def is_binary(self) -> bool:
        return self.added is None


@dataclass(frozen=True, slots=True)
class Commit:
    """A single commit, as extracted from `git log`."""

    hash: str                          # full 40-hex (64 for SHA-256 repos)
    parents: tuple[str, ...]           # () root, 1 normal, 2+ merge
    author: Person
    authored_at: datetime              # tz-aware, from %aI
    committer: Person
    committed_at: datetime             # tz-aware, from %cI
    subject: str                       # may be ""
    body: str                          # may be ""
    files: tuple[FileChange, ...] = field(default=())  # filled later

    @property
    def short_hash(self) -> str:
        return self.hash[:7]           # display only, never as an ID

    @property
    def is_merge(self) -> bool:
        return len(self.parents) > 1

    @property
    def is_root(self) -> bool:
        return not self.parents

    @property
    def message(self) -> str:
        return f"{self.subject}\n\n{self.body}".rstrip() if self.body else self.subject
```

Design choices:

- **`frozen=True`**: commits are historical facts and never change. Frozen
  objects are hashable and safe to share across the analyzer.
- **`slots=True`**: lower memory use when there are 100k+ commits.
- **`tuple` rather than `list`**: keeps the object genuinely immutable.
- **`Person` as its own type**: keeps author and committer symmetric, and
  gives `.mailmap` normalization one place to happen later.
- **tz-aware `datetime`**: keeps the author's offset. The analyzer can
  convert to UTC for ordering and use local time for "time of day" metrics.
- **Author *and* committer**: they differ after rebases and cherry-picks.
  Dropping one would be lossy and hard to add back later.
- **`added: int | None`**: binary files are modeled honestly instead of
  being turned into a fake `0`.
- **`files` defaults to empty**: metadata extraction and file
  extraction (later) can ship separately.
- **`subject` / `body` kept separate**: they map 1:1 to `%s` / `%b`, and
  `message` rebuilds the full text.
- **No behavior beyond properties**: computation belongs in `analyzer.py`,
  as the module boundary in `git_parser.py` already says.

---

## 7. Summary

| Decision | Choice |
|----------|--------|
| Data source | `git log` via `subprocess`, list args, bytes output |
| Format | Explicit `--format` with `%x00` field separator and `-z` record terminator |
| Dates | `%aI` / `%cI`, parsed with `datetime.fromisoformat` |
| Parents | `%P`, split on whitespace |
| Changed files | `--numstat -M -z --diff-merges=first-parent` (later phase) |
| Scope | `HEAD` by default, `--all` as an option |
| Model | Frozen, slotted dataclasses: `Commit`, `Person`, `FileChange` |
