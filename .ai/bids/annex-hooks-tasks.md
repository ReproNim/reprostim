# `setup-annex-hooks` Task List

Tracks implementation progress against [annex-hooks-spec.md](annex-hooks-spec.md).

**Status: stub** — command stub and hook template placeholders exist, the logic is not implemented. Items marked *(proposal)* come from the spec's own
design (see spec "Open Questions / TODOs"). Issue: #287.

---

## Design decisions to settle first

- [ ] Verify how `pre-commit-annex` is invoked by git-annex / DataLad; decide if `pre-commit` must
      be touched too (spec Open Question #1)
- [ ] Verify `git annex metadata` works in `pre-commit` for staged files, incl. `datalad save` /
      `datalad run` (#2)
- [ ] Decide `bids-inject` check strictness and a way to silence it (#3)
- [x] Token spelling: `REPROSTIM-VIDEOS-CURATION` (plural, matches the scenario name; issue #287
      writes it singular)
- [x] Hook logic lives in packaged templates under `assets/bids/hooks/` (default hook, fragment,
      standalone script), not in Python strings
- [ ] Decide matched files: video extension list, configurable or not, and whether `*_events.tsv`
      is marked together with videos and `_scans.tsv` (#4)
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

- [x] `Scenario` `str` enum (`VIDEOS_CURATION = "videos-curation"`) and `TOKEN_VIDEOS_CURATION`
      (stub)
- [ ] Scenario registry (`Scenario -> token + fragment template + script template`)
- [ ] Template loader helper over `importlib.resources` (`assets/bids/hooks/`)
- [ ] Hooks dir resolution via `git rev-parse --git-path hooks` (worktrees, submodules,
      `core.hooksPath`)
- [ ] Install logic per scenario
  - [ ] Write the standalone script (missing / older `reprostim-hook-version` / `--force`),
        atomic, mode `0755`
  - [ ] No `pre-commit-annex`: create from the default template, then append the fragment
  - [ ] Existing hook without the block: append the fragment, keep other content
  - [ ] Identical block: unchanged ("already installed"); different block: replace only the block
  - [ ] `--force` rewrites the block
- [ ] Atomic writes, modes `0755` set explicitly (`importlib.resources` drops file modes)
- [ ] `check_hook(dataset_home, scenario)` returning `OK` / `MISSING` / `NOT_ANNEX`

## Hook templates — `src/reprostim/assets/bids/hooks/`

- [x] `pre-commit-annex` — default hook (shebang + header comment, no logic), shellcheck-clean
- [x] `pre-commit-annex.videos-curation.fragment` — `BEGIN/END REPROSTIM-VIDEOS-CURATION` block
      (suffix `.fragment` confirmed, see spec "Hook templates")
  - [x] Resolve hooks dir via `git rev-parse --git-path hooks`, not `$0`
  - [x] Call the script only if it is an executable file, otherwise warn on stderr
  - [x] Never fail the commit
  - [ ] Re-check the call once Open Question #1 (how `pre-commit-annex` is invoked) is answered
- [ ] `reprostim-videos-curation` — standalone script, shellcheck-clean, with
      `# reprostim-hook-version: <N>` (placeholder exists: version `0`, does nothing, `exit 0`)
  - [ ] Select newly added paths (`--diff-filter=A`, NUL-separated)
  - [ ] Match media extensions, `*_events.tsv` (pending decision #4) and `*_scans.tsv`
  - [ ] Detect annexed files (symlink and unlocked pointer)
  - [ ] Skip files with an existing `distribution-restrictions` value
  - [ ] Set `distribution-restrictions=sensitive-uncurated`
  - [ ] Never block the commit on failure; report on stderr
- [ ] Wheel/sdist include the templates (check with a build in `pyproject.toml`)

## CLI — `src/reprostim/cli/cmd_setup_annex_hooks.py`

- [x] `-d / --dataset`
- [x] Command stub registered in `entrypoint.py`, `do_main` raises `NotImplementedError`
- [x] `-s / --scenarios` (repeatable, default `videos-curation`); literal `click.Choice` values,
      converted to `Scenario` inside the command, implementation imported lazily
- [x] `-n / --dry-run`
- [x] `-f / --force`
- [x] `-v / --verbose`
- [x] Unknown scenario → usage error listing available ones
- [ ] Non-repo / non-annex dataset → non-zero exit code per
      [cli/exit-codes-spec.md](../cli/exit-codes-spec.md)
- [ ] Config section `setup_annex_hooks` in the config schema, if options are configurable
      (see [cli/config-spec.md](../cli/config-spec.md))

## `bids-inject` integration

- [ ] Call `check_hook` at the start of `do_main`, skipped for `--dry-run`
- [ ] Warning with the setup command and the token on `MISSING`
- [ ] Silent on `OK` / `NOT_ANNEX`
- [ ] No change to the exit code
- [ ] No git-annex / DataLad imports in `bids/inject.py`

## Tests — `tests/bids/test_annex_hooks.py`

- [ ] Templates: all three exist and are readable via `importlib.resources`
- [ ] Templates: default hook and standalone script pass `shellcheck`; the fragment passes
      `shellcheck -s sh` (CI does not lint it, no shebang); skipped when `shellcheck` is missing
- [ ] Fragment: composed with the default hook, exits `0` with the script present, missing and
      not executable (warns on stderr when missing)
- [ ] Skip when `git` / `git-annex` unavailable
- [ ] Install: fresh, append to foreign hook, idempotent, replace outdated, `--force`,
      `--dry-run`, unknown scenario, non-repo, non-annex repo
- [ ] Hook: new `.mkv` and `_scans.tsv` marked
- [ ] Hook: plain-git file, non-matching annexed file, modified file, already-marked file
      are not changed
- [ ] Hook: mixed commit; `git annex add` + `git commit`; `datalad save` when available
- [ ] `check_hook`: `OK`, `MISSING` (no file / no token), `NOT_ANNEX`, `core.hooksPath`, worktree
- [ ] `bids-inject`: warning when `MISSING`, none for `OK` / `NOT_ANNEX` / `--dry-run`
