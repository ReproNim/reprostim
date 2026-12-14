# `setup-annex-hooks` Task List

Tracks implementation progress against [annex-hooks-spec.md](annex-hooks-spec.md).

**Status: specification only** — no code yet. Items marked *(proposal)* come from the spec's own
design (see spec "Open Questions / TODOs"). Issue: #287.

---

## Design decisions to settle first

- [ ] Verify how `pre-commit-annex` is invoked by git-annex / DataLad; decide if `pre-commit` must
      be touched too (spec Open Question #1)
- [ ] Verify `git annex metadata` works in `pre-commit` for staged files, incl. `datalad save` /
      `datalad run` (#2)
- [ ] Decide `bids-inject` check strictness and a way to silence it (#3)
- [ ] Decide video extension list and whether it is configurable (#4)
- [ ] Confirm merge-into-existing-hook behavior (#5)
- [ ] Confirm subdatasets are out of scope for recursion (#6)
- [ ] Verify annexed-file detection for unlocked files / adjusted branches (#7)

## Spec / docs

- [x] `.ai/bids/annex-hooks-spec.md`
- [x] `.ai/bids/annex-hooks-tasks.md`
- [ ] Add `cmd_setup_annex_hooks.py` and `annex_hooks.py` entries to `.ai/context.md`
- [ ] Add a note to `inject-spec.md` / `inject-tasks.md` about the hook check
- [ ] Docs page under `docs/source/` (usage, workflow for releasing files by removing the field)
- [ ] `CHANGELOG.md` entry

## Core logic — `src/reprostim/bids/annex_hooks.py`

- [ ] Scenario registry (`name -> token + script block`), with `videos-curation` /
      `REPROSTIM-VIDEO-CURATION`
- [ ] Hooks dir resolution via `git rev-parse --git-path hooks` (worktrees, submodules,
      `core.hooksPath`)
- [ ] Hook script block for `videos-curation` (POSIX `sh`, self-contained)
  - [ ] Select newly added paths (`--diff-filter=A`, NUL-separated)
  - [ ] Match video extensions and `*_scans.tsv`
  - [ ] Detect annexed files (symlink and unlocked pointer)
  - [ ] Skip files with an existing `distribution-restrictions` value
  - [ ] Set `distribution-restrictions=sensitive-uncurated`
  - [ ] Never block the commit on failure; report on stderr
- [ ] Install logic: create / append / unchanged / replace outdated block / `--force`
- [ ] Atomic write, mode `0755`
- [ ] `check_hook(dataset_home, scenario)` returning `OK` / `MISSING` / `NOT_ANNEX`

## CLI — `src/reprostim/cli/cmd_setup_annex_hooks.py`

- [ ] `-d / --dataset`
- [ ] `-s / --scenarios` (repeatable, default `videos-curation`)
- [ ] `-n / --dry-run`
- [ ] `-f / --force`
- [ ] `-v / --verbose`
- [ ] Unknown scenario → usage error listing available ones
- [ ] Non-repo / non-annex dataset → non-zero exit code per
      [cli/exit-codes-spec.md](../cli/exit-codes-spec.md)
- [ ] Register in `entrypoint.py`
- [ ] Config section `setup_annex_hooks` in the config schema, if options are configurable
      (see [cli/config-spec.md](../cli/config-spec.md))

## `bids-inject` integration

- [ ] Call `check_hook` at the start of `do_main`, skipped for `--dry-run`
- [ ] Warning with the setup command and the token on `MISSING`
- [ ] Silent on `OK` / `NOT_ANNEX`
- [ ] No change to the exit code
- [ ] No git-annex / DataLad imports in `bids/inject.py`

## Tests — `tests/bids/test_annex_hooks.py`

- [ ] Skip when `git` / `git-annex` unavailable
- [ ] Install: fresh, append to foreign hook, idempotent, replace outdated, `--force`,
      `--dry-run`, unknown scenario, non-repo, non-annex repo
- [ ] Hook: new `.mkv` and `_scans.tsv` marked
- [ ] Hook: plain-git file, non-matching annexed file, modified file, already-marked file
      are not changed
- [ ] Hook: mixed commit; `git annex add` + `git commit`; `datalad save` when available
- [ ] `check_hook`: `OK`, `MISSING` (no file / no token), `NOT_ANNEX`, `core.hooksPath`, worktree
- [ ] `bids-inject`: warning when `MISSING`, none for `OK` / `NOT_ANNEX` / `--dry-run`
