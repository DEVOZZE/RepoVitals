# Branch Analysis

How RepoVitals reads branches, which Git commands it runs, and what the
numbers mean. The module layout is in [architecture.md](architecture.md).

## What is reported

| Metric | Meaning |
|--------|---------|
| Local branches | Every ref under `refs/heads/` |
| Remote-tracking branches | Every ref under `refs/remotes/`, except aliases such as `origin/HEAD` |
| Current branch | The branch `HEAD` names, or a detached `HEAD` and its commit |
| Default branch | Worked out from local data only, see below |
| Base branch | The branch every other branch is compared with |
| Commits | Commits reachable from the branch tip, including merges |
| Ahead / Behind | Commits only on the branch / only on the base |
| Last activity | Committer date of the tip commit |
| Stale | Last activity at least `--stale-days` whole days ago (default 90) |
| Merged into base | The branch has no commits the base lacks (`ahead == 0`) |

## Local data only

Everything comes from the repository on disk. RepoVitals never fetches,
pushes, creates, moves or deletes a ref, and none of its commands contact a
remote.

That makes remote-tracking branches a **record of the last fetch**, not the
remote's current state. If someone pushed to `origin/main` after your last
`git fetch`, RepoVitals does not know. The report says so whenever a remote is
configured. To compare against the live remote, run `git fetch` yourself
first: that is your decision, not the tool's.

A repository with no remote simply has no remote-tracking branches, and the
report shows `Remotes: none`. A remote that is configured but was never
fetched appears under `Remotes` with no remote-tracking branches.

## Git commands

All commands are run through `git_runner`, with argument lists, no shell, no
pager and `LC_ALL=C`.

| Command | Used for |
|---------|----------|
| `git rev-parse --git-dir` | Checking that the path is a repository |
| `git for-each-ref --sort=refname --format=... refs/heads refs/remotes` | Every branch: full name, tip hash, object type, checked-out marker, symbolic target, tip committer date |
| `git symbolic-ref --quiet HEAD` | The checked-out branch. Exit code 1 with no message means a detached `HEAD` |
| `git rev-parse --verify --quiet HEAD^{commit}` | The commit `HEAD` points at. Fails quietly when the branch has no commits yet |
| `git config --get init.defaultBranch` | A fallback for the default branch |
| `git remote` | The configured remote names. Reads configuration; contacts nothing |
| `git rev-parse --is-shallow-repository` | Whether counts can be incomplete |
| `git rev-list --count <tip> --` | Commits reachable from one branch |
| `git rev-list --left-right --count <base>...<tip> --` | Behind (left) and ahead (right) in one command |

### Why these commands

- **`for-each-ref` instead of `git branch`.** `git branch` output is meant
  for people: its layout, colors and sort order depend on user settings such
  as `branch.sort` and `color.branch`. `for-each-ref` gives fixed fields
  separated by NUL, full ref names so `refs/heads/x` and
  `refs/remotes/origin/x` cannot be confused, and the tip date in the same
  call.
- **Hashes, not names, in `rev-list`.** Branch names can start with `-`
  (`git update-ref` allows it) or match a file in the working tree. The tip
  hashes from `for-each-ref` cannot be read as options or paths, and the
  final `--` stops Git from looking for files. This also means every count
  refers to the same tip that was listed, even if a branch moves during the
  analysis.
- **The symmetric difference `base...tip`.** With `--left-right --count`,
  Git walks both sides once and reports both numbers, instead of two
  separate `rev-list` runs.
- **Merged from `ahead == 0`.** A branch is fully merged exactly when its tip
  is an ancestor of the base, which is what `git merge-base --is-ancestor`
  and `git branch --merged` test. The ahead count already answers it, so no
  extra process is needed.

## The default branch

Git has no local setting that says which branch is the default. RepoVitals
tries these sources, in order, and the report names the one used:

1. **remote HEAD**: `refs/remotes/origin/HEAD` (or another remote's
   `HEAD`), recorded by `git clone` or `git remote set-head`. The local
   branch with the same name is used if it exists, otherwise the
   remote-tracking branch itself. This too is as of the clone or last
   `set-head`, not live.
2. **init.defaultBranch**: the configured name, if that branch exists.
3. **conventional name**: `main`, then `master`.
4. **only branch**: the single local branch, if there is exactly one.

If none applies, the default is reported as not determined.

## The base branch

`--base` accepts a short name (`main`, `origin/main`) or a full name
(`refs/heads/main`). A local branch wins over a remote-tracking branch with
the same short name, as in Git. An unknown name is an error, reported before
anything else is written.

Without `--base`, the default branch is used, and failing that the checked-out
branch. If neither exists, nothing is compared and ahead, behind and merged
are shown as `N/A`.

## Edge cases

| Situation | Result |
|-----------|--------|
| Empty repository | No branches; the current branch is shown with "no commits yet" |
| New orphan branch | `HEAD` names it, but it is not listed until it has a commit |
| Detached `HEAD` | "Current Branch: none (detached HEAD at abc1234)"; the base falls back to the default branch |
| One branch | It is the default and the base; ahead/behind are `N/A` for it |
| Shallow clone | Counts cover the downloaded commits only; the report says so |
| Unusual names | Unicode, `#`, `@`, `+`, `$`, a leading `-`, deep nesting: all handled. Invisible characters such as a right-to-left override are shown as `?` |
| Date in the future | "in the future", never stale |

## Limitations

- **Squash and rebase merges** leave the branch's own commits unmerged, so
  such a branch is reported as not merged. Detecting them would mean
  comparing patches, which is slow and can be wrong.
- **Last activity is the tip's committer date.** An older commit that was
  merged in later does not count, and a rebase makes a branch look recent.
- **Two `rev-list` runs per branch.** Fine for dozens of branches; for
  thousands, Git 2.41's `%(ahead-behind:<base>)` field in `for-each-ref`
  would do it in one process.
- Branch data is in the terminal report only, not yet in the JSON export.
