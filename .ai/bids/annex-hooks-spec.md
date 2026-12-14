# `setup-annex-hooks` Specification

## Overview

`setup-annex-hooks` is a CLI command that installs git hooks into a git-annex / DataLad
repository so that newly added ReproStim videos and `_scans.tsv` files are automatically marked
with git-annex metadata `distribution-restrictions=sensitive-uncurated`.

Motivation: only unrestricted data is shared on the public `datasets.datalad.org`; everything else
stays on the private hub. A remote's `git annex wanted` expression such as
`(not metadata=distribution-restrictions=*)` keeps restricted files off the public remote. Newly
injected videos are uncurated and potentially sensitive, so they must be restricted **by default**.
A human or AI reviewer later "releases" a file by removing the `distribution-restrictions` field.

Corresponds to GitHub issue: https://github.com/ReproNim/reprostim/issues/287

**Status: specification only.** See [annex-hooks-tasks.md](annex-hooks-tasks.md) for the checklist.
Everything not stated in the issue is a **proposal**, listed in
[Open Questions / TODOs](#open-questions--todos).

> **Design constraint (from the issue).** [`bids-inject`](inject-spec.md) stays agnostic of
> git / git-annex / DataLad: it never sets metadata itself. Marking is done by the hook, so it also
> works for files added by `datalad run`, `datalad save`, or `git annex add` + `git commit`.
> The only git-related behavior `bids-inject` gets is a read-only check that the hook is installed
> (see [bids-inject integration](#bids-inject-integration)).

---

## Code layout

| Path | Content |
|---|---|
| `src/reprostim/bids/annex_hooks.py` | Logic, no click dependency: scenario registry, hook script blocks, install, `check_hook` |
| `src/reprostim/cli/cmd_setup_annex_hooks.py` | click command `setup-annex-hooks`, thin wrapper over `do_main` |
| `tests/bids/test_annex_hooks.py` | Unit and integration tests (real temporary git-annex repos) |

The module lives in the `bids` package because the first scenario is BIDS-specific
(`_scans.tsv`, videos injected by `bids-inject`) and `bids-inject` calls `check_hook`.
The command name is not prefixed with `bids-`: it configures a repository, not BIDS content.

---

## CLI

```
reprostim setup-annex-hooks [OPTIONS]
```

| Option | Description |
|---|---|
| `-d / --dataset PATH` | Dataset (git repo) home directory, default `.` |
| `-s / --scenarios NAME` | Scenario to install, repeatable. Default `videos-curation` |
| `-n / --dry-run` | Print what would be installed, write nothing |
| `-f / --force` | Replace the scenario block even if it is already present and up to date |
| `-v / --verbose` | Verbose logging |

Scenarios are a registry `name -> (token, script block)`. Only `videos-curation` exists now;
unknown names are a usage error listing the available ones. More scenarios (QA parsing output
subdatasets, an incoming dataset of original videos, both uncurated and sensitive by default)
are expected later and must be a one-entry addition.

Exit codes follow [cli/exit-codes-spec.md](../cli/exit-codes-spec.md): `0` on success (including
"already installed"), non-zero when `--dataset` is not a git repository, is not git-annex
initialized, or the hook cannot be written.

---

## Scenario `videos-curation`

- **Token:** `REPROSTIM-VIDEO-CURATION` (the marker `bids-inject` checks for).
- **Effect:** for every file **newly added** in the commit, set
  `distribution-restrictions=sensitive-uncurated`.
- **Hook file:** `<git hooks dir>/pre-commit-annex` (see
  [Open Question #1](#open-questions--todos) on how it gets invoked).

### Hook logic (POSIX `sh`)

For each path from `git diff --cached --name-only --diff-filter=A -z`:

1. **Name match:** a video extension (default `.mkv`, one constant) or `*_scans.tsv`.
2. **Annexed:** the path is a git-annex symlink (target contains `.git/annex/objects/`) or an
   unlocked pointer file. Plain git-tracked files are skipped.
3. **Not already marked:** `git annex metadata -g distribution-restrictions -- <path>` is empty.
   Any existing value, including one a reviewer chose deliberately, is never overwritten.
4. Run `git annex metadata -s distribution-restrictions=sensitive-uncurated -- <path>`.

Not touched: modified, renamed, copied or deleted files. Files that already exist stay as they
are, and a reviewer who removed the field is not overruled by a later commit that modifies the file.
A failure to set metadata on one file is reported on stderr but must not block the commit
(exit `0` from the hook).

The script is self-contained: no `reprostim`, Python or DataLad needed on the machine that commits.

### Hook file format

The scenario lives in a delimited block so several scenarios and foreign hook content can coexist:

A hook file created from scratch starts with the `/bin/sh` shebang line, followed by the block
(the shebang is not repeated here: CI shellcheck selects any tracked file with a shebang at
the start of a line, which would pull this `.md` into the check):

```text
# BEGIN REPROSTIM-VIDEO-CURATION (installed by reprostim setup-annex-hooks)
...
# END REPROSTIM-VIDEO-CURATION
```

Install rules:

- No hook file: create it with `#!/bin/sh` and the block, mode `0755`.
- File exists without the block: append the block, keep existing content.
- Block already present and identical: do nothing, report "already installed".
- Block present but different (older version): replace only the block.
- `--force`: always rewrite the block.
- Writes are atomic (temp file + rename). The hooks directory comes from
  `git rev-parse --git-path hooks`, which handles worktrees, submodules (`.git` as a file) and
  `core.hooksPath`.

A user may also satisfy the `bids-inject` check by hand with a no-action hook containing the token
(for example a comment line), which is the issue's documented escape hatch.

---

## `bids-inject` integration

At the start of `do_main` (not in `--dry-run`), `bids-inject` calls
`annex_hooks.check_hook(dataset_home, "videos-curation")`, which returns one of:

| Result | Meaning | Behavior |
|---|---|---|
| `OK` | Hook file contains the token | silent |
| `MISSING` | Inside a git-annex repo, no hook file or no token | warning, see below |
| `NOT_ANNEX` | Not a git repo, or git-annex not initialized, or `git` unavailable | silent (debug log) |

Warning text (proposal): `new injected videos will not be marked distribution-restrictions=
sensitive-uncurated: run 'reprostim setup-annex-hooks' in <dataset>, or add a hook containing
REPROSTIM-VIDEO-CURATION`.

The check only reads the hook file (path from `git rev-parse --git-path hooks`) and never imports
git-annex or DataLad. It never changes the exit code (warning only, see
[Open Question #3](#open-questions--todos)).

---

## Testing

Tests create real temporary repos (`git init`, `git annex init`) and are skipped when `git` or
`git-annex` is not installed.

- Install: fresh file, append to a foreign hook, idempotent re-run, replace outdated block,
  `--force`, `--dry-run`, unknown scenario, non-repo, repo without annex.
- Hook behavior: new `.mkv` and `_scans.tsv` get the field; a plain-git file, a non-matching
  annexed file, a modified file and a file with an existing value do not; mixed commit with all
  of these; commit via `git annex add` + `git commit` and via `datalad save` when available.
- `check_hook`: `OK`, `MISSING` (no file, no token), `NOT_ANNEX`, `core.hooksPath` and worktree
  layouts.
- `bids-inject`: warning present when `MISSING`, absent for `OK` / `NOT_ANNEX` / `--dry-run`.

---

## Open Questions / TODOs

1. **Hook name and invocation.** Plain git runs only `pre-commit`; the issue names
   `.git/hooks/pre-commit-annex`. Verify how git-annex's own `pre-commit` hook and DataLad treat
   `pre-commit-annex` (is it chained automatically, or must the installer also touch `pre-commit`?).
   This decides whether the installer writes more than one file.
2. **Metadata timing.** Confirm `git annex metadata` works inside `pre-commit` for staged,
   not yet committed files, including under `datalad save` / `datalad run`.
3. **Check strictness.** `bids-inject` warns only. Decide whether to add a silencing option or
   config key, or an opt-in strict failure.
4. **Video extensions.** Default `.mkv` only (what ReproStim produces), or also `.mp4`, `.mov`,
   `.avi`; whether it should be configurable.
5. **Existing hook content.** The spec proposes merging via a delimited block. The alternative
   is to refuse unless `--force`.
6. **Subdatasets.** Hooks are per repository. Proposed: document that the command must be run in
   each subdataset, no recursion.
7. **Locked vs unlocked, adjusted branches.** Verify the "annexed" detection for unlocked files
   and adjusted-branch repos.
