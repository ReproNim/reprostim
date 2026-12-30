# `setup-annex-hooks` Task List

Tracks implementation progress against [annex-hooks-spec.md](annex-hooks-spec.md).

**Status: the installer is implemented in a simplified form** — the `reprostim-videos-curation`
script, the detection API, the `TextBuffer` helpers and `do_main` are implemented and tested; the
rules of the first installer design that the current code does not have are unticked below, see
"Installer: decisions pending". Items marked *(proposal)* come from the spec's own
design (see spec "Open Questions / TODOs"). Issue: #287.

---

## Design decisions to settle first

- [x] `pre-commit-annex` is run by git-annex's own `pre-commit` hook: verified end to end with a
      real `git commit` (`test_do_main_installed_hook_marks_files_in_a_real_commit`), so `pre-commit`
      is not touched (spec Open Question #1)
- [ ] Verify the same under `datalad save` / `datalad run` (spec Open Question #1)
- [x] Verify `git annex metadata` works in `pre-commit` for staged files (locked and unlocked, real
      `git commit`, git-annex 10.20261113) (#2)
- [ ] Verify the same under `datalad save` / `datalad run` (#2)
- [ ] Decide `bids-inject` check strictness and a way to silence it (#3)
- [x] Token spelling: `REPROSTIM-VIDEOS-CURATION` (plural, matches the scenario name; issue #287
      writes it singular)
- [x] Hook logic lives in packaged assets under `assets/bids/annex_hooks/` (default hook script,
      `.template`, standalone script), not in Python strings
- [x] Assets folder: `assets/bids/annex_hooks/` (was `assets/bids/hooks/`), mirrors the module name
- [x] Add scenario `no-action` (explicit opt-out, name confirmed, see spec "Scenario `no-action`")
- [ ] Exclusivity of `no-action` and `videos-curation` (proposal: refuse `no-action` over
      `videos-curation` without `--force`, replace the `no-action` block when installing
      `videos-curation`, error when both are asked in one run): **not implemented now**, both
      blocks can exist
- [x] Template suffix: `.template` (was `.fragment`); `.patch` rejected (looks like a diff);
      installer API to use `patch_*` names, see spec "Hook assets"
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
- [x] `Scenario.NO_ACTION = "no-action"` and `TOKEN_NO_ACTION = "REPROSTIM-NO-ACTION"`
- [x] Detect `Scenario.NO_ACTION` in `get_installed_scenarios` (own `BEGIN/END REPROSTIM-NO-ACTION`
      lines, `_has_block`), tested in `tests/bids/test_annex_hooks.py` (marker lines, packaged
      default + template, both scenarios, no cross-detection, incomplete or mixed markers)
- [x] Scenario registry `_SCENARIO_METADATA` (`Scenario -> token + template + script`, the script is
      optional: `no-action` has none)
- [x] `AhContext` pydantic model (`dataset_home`, `scenarios`, `dry_run`, `force`, `verbose`,
      `out_func`); `do_main` builds it from its parameters and passes it to
      `install_scenario(ctx, scenario)` (tests in `tests/bids/test_annex_hooks.py`)
- [ ] `get_installed_scenarios` loops over the registry (today: plain `if`s for the two tokens)
- [x] Asset loader helper over `importlib.resources` (`_get_assets_hooks_dir`)
- [x] Hooks dir resolution: `get_git_hooks_path` (worktrees, submodules, `core.hooksPath`)
- [x] Install logic per scenario (`do_main` + `install_scenario`, see spec "The installer")
  - [x] Write the standalone script (missing or its text differs, the version line is only a
        comment), mode `0755` set explicitly (`importlib.resources` drops file modes)
  - [x] No `pre-commit-annex`: copy the default hook, then patch in the template
  - [x] Existing hook without the block: patch in (append) the template, keep other content
  - [x] Scenario already installed: skipped, neither the block nor the script is touched
  - [x] `--force`: patch the block again (an outdated block is replaced) and copy the script again
        if it differs
  - [x] Half block (BEGIN without END): `do_main` refuses it before any write (`ERROR:`, exit
        code `1`), also with `--force` and in a dry run; part of `validate_installed_hooks`
  - [x] Script written before the hook (never the other way round)
- [ ] Atomic writes: `save_hook` is a plain open/write, not a temp file + rename (decide if needed)
- [x] `is_annex_dataset(dataset_home) -> bool`
- [x] `get_git_hooks_path(dataset_home, hook_name=None) -> Optional[str]` — absolute hooks dir or
      hook file path via `git rev-parse --git-path hooks`; `None` when unresolved; never raises
- [x] `get_installed_scenarios(dataset_home=None, text_buf=None) -> Set[Scenario]` (an already
      loaded `text_buf` replaces reading the hook)
- [x] Implement `is_annex_dataset`: one call, `git config --local --get-regexp '^annex\.uuid'`,
      true when the output contains `annex.uuid`; never raises
- [x] Implement `get_installed_scenarios`: hook path via `get_git_hooks_path`; installed when a
      `# BEGIN <TOKEN>` … `# END <TOKEN>` block exists (`TextBuffer` + `_has_block`, `END` after
      `BEGIN`); empty set otherwise; never raises

## Text buffer structure — `src/reprostim/bids/annex_hooks.py`

- [x] `TextBuffer` dataclass structure: `lines` (line endings kept), `original`; no path, no
      `separator`, no `exists`
- [x] `TextBuffer(text: Optional[str] = None)` constructor: splits on `\n` only, keeps endings,
      stores the text in `original` (tests in `tests/bids/test_annex_hooks.py`)
- [x] `TextBuffer.text` read-only property: the lines joined, computed on access, not a field,
      assigning raises `AttributeError` (tests in `tests/bids/test_annex_hooks.py`)
- [x] `TextBuffer.find_marker(marker, start_line=1, comment="#") -> int`: 1-based line number,
      `-1` when not found, first match only, `start_line` inclusive, line ending ignored (tests in
      `tests/bids/test_annex_hooks.py`)
- [x] `_find_block(buf, token, start_line=1) -> Optional[Tuple[int, int]]` (first `BEGIN` from
      `start_line`, first `END` after it, so `begin < end`) and `_has_block(buf, token) -> bool` (tests in
      `tests/bids/test_annex_hooks.py`)
- [x] `get_installed_scenarios` moved onto `TextBuffer` and `_has_block` (`END` must be after
      `BEGIN`); the text-based `_has_line` and its tests are removed
- [x] `TextBuffer.replace(begin, end, text) -> Tuple[int, int]` (was `patch`; `patch_*` is kept
      for the scenario-level function): 1-based inclusive range, multiline
      text, a missing final `\n` is appended, empty text removes the lines, returns the new
      `(begin, end)`; replaces existing lines only (no insert, no append), `ValueError` for any
      other range (tests in `tests/bids/test_annex_hooks.py`)
- [x] `TextBuffer.append(text) -> Tuple[int, int]`: appends after the last line, own implementation,
      a last line without an ending gets one first, empty text changes nothing, returns the
      appended `(begin, end)` (tests in `tests/bids/test_annex_hooks.py`)
- [x] `_patch_block(buf, token, template) -> Tuple[int, int]` (+ `_get_assets_hooks_dir()`):
      template is a file name in the hook assets; block found: `replace`, else `append`; returns the
      range the template occupies; first block only; half block is not a block, so a new one is
      appended (tests in `tests/bids/test_annex_hooks.py`)
- [x] `load_hook(dataset_home, hook) -> Optional[TextBuffer]`: path via `get_git_hooks_path`,
      read losslessly (`surrogateescape`, `newline=""`), `None` when the path or the file is not
      available (an existing empty hook is an empty buffer, not `None`), never raises; `get_installed_scenarios` uses it
      (tests in `tests/bids/test_annex_hooks.py`)
- [x] `save_hook(dataset_home, hook, buf) -> str`: path via `get_git_hooks_path` (`ValueError`
      when it cannot be resolved), creates a missing hook (and directory) with `0755`, replaces the
      content of an existing one and keeps its mode, text written as is, buffer unchanged (tests in
      `tests/bids/test_annex_hooks.py`)
- [x] `load_hook` is lossless (`surrogateescape`, `newline=""`): `load_hook` + `save_hook` keeps
      every byte, foreign `\r\n` and invalid UTF-8 included (tests in
      `tests/bids/test_annex_hooks.py`)
- [ ] Functions that use them (the scenario registry, the installer `do_main`): not written

## Hook assets — `src/reprostim/assets/bids/annex_hooks/`

- [x] `pre-commit-annex` — default hook (shebang + header comment, no logic), shellcheck-clean
- [x] `pre-commit-annex.no-action.template` — stub: `BEGIN/END REPROSTIM-NO-ACTION` block, comment
      lines only, `shellcheck -s sh`-clean; no script for this scenario
- [x] `pre-commit-annex.videos-curation.template` — `BEGIN/END REPROSTIM-VIDEOS-CURATION` block
      (renamed from `.fragment`, see spec "Hook assets"; inserted verbatim, no substitution yet)
  - [x] Resolve hooks dir via `git rev-parse --git-path hooks`, not `$0`
  - [x] Single-command template: call the script, `|| echo ... >&2` when it fails or is missing
  - [x] Never fail the commit
  - [ ] Re-check the call once Open Question #1 (how `pre-commit-annex` is invoked) is answered
- [x] `reprostim-videos-curation` — standalone script, shellcheck-clean, with
      `# reprostim-hook-version: 1`
  - [x] Select newly added paths (`--diff-filter=A`, NUL-separated names turned into lines)
  - [x] Match `*_audio.*`, `*_video.*`, `*_audiovideo.*` (also with ReproIn suffix, not `.json`),
        `*_events.tsv` / `*_events__*.tsv` and `*_scans.tsv` (extension list / events: decision #4)
  - [x] Detect annexed files (locked symlink and unlocked pointer file)
  - [x] Skip files with an existing `distribution-restrictions` value
  - [x] Set `distribution-restrictions=sensitive-uncurated`
  - [x] Never block the commit on failure; report on stderr (also without git-annex / outside a repo)
- [ ] Wheel/sdist include the assets (check with a build in `pyproject.toml`)

## CLI — `src/reprostim/cli/cmd_setup_annex_hooks.py`

- [ ] Installing `no-action` prints that new files will NOT be marked: **not implemented now**
      (the installer prints nothing, progress goes to the debug log)

- [x] `-d / --dataset`
- [x] Command registered in `entrypoint.py`, calls `do_main` (the installer)
- [x] `-s / --scenarios` (repeatable, default `videos-curation`, second choice `no-action`); literal `click.Choice` values,
      converted to `Scenario` inside the command, implementation imported lazily
- [x] `-n / --dry-run`
- [x] `-f / --force` (patch an installed scenario again; the help text says "Rewrite the scenario
      hook block even if it is already installed and up to date")
- [x] `-v / --verbose`
- [x] Unknown scenario → usage error listing available ones
- [x] Non-repo / non-annex dataset → exit code `1` per
      [cli/exit-codes-spec.md](../cli/exit-codes-spec.md) (`ctx.exit(res)`)
- [ ] Write error → `ERROR:` line and exit code `1` (today the `OSError` propagates)
- [ ] Config section `setup_annex_hooks` in the config schema, if options are configurable
      (see [cli/config-spec.md](../cli/config-spec.md))

## `bids-inject` integration

- [x] `_check_annex_hooks(ctx)` (today only `videos-curation`) called by `do_main` before `_do_inject_all`, so both
      `bids-inject` and `bids-qr-inject` warn; skipped for `--dry-run`:
      `is_annex_dataset(d) and Scenario.VIDEOS_CURATION not in get_installed_scenarios(d)`
- [x] Short warning naming the dataset, the `videos-curation` hook and the
      `reprostim setup-annex-hooks -d <dataset>` command (no consequence text, no hook path, no
      no-action-hook hint)
- [x] Silent when installed or when the dataset is not an annex dataset
- [x] No change to the exit code
- [x] No git-annex / DataLad imports in `bids/inject.py` (only `Scenario`, `is_annex_dataset`,
      `get_installed_scenarios`)
- [x] Tests: `tests/bids/test_inject_annex_hook_warning.py`
- [x] `bids-inject` check quiet also when `Scenario.NO_ACTION` is installed:
      `get_installed_scenarios(d) & {VIDEOS_CURATION, NO_ACTION}`; tested in
      `tests/bids/test_inject_annex_hook_warning.py` (both modes, both scenarios installed, still
      warns for incomplete or mixed markers)
- [ ] Decide whether `--metadata-only` should stay silent (it warns today, see spec Open Question #3)
- [x] Message points to `setup-annex-hooks`, which is now implemented (a hand-made no-action hook
      with the BEGIN/END lines also silences the warning, the message does not mention it)

## Tests — `tests/bids/test_annex_hooks.py`

- [ ] Assets: all three exist and are readable via `importlib.resources`
- [ ] Assets: default hook and standalone script pass `shellcheck`; the template passes
      `shellcheck -s sh` (CI does not lint it, no shebang); skipped when `shellcheck` is missing
- [x] Script: new files marked / other annexed, plain-git, modified and pre-marked files left alone;
      unlocked file; real `git commit` pre-commit hook; no git-annex; outside a repo
      (`tests/bids/test_annex_hooks.py`, skipped without git and git-annex)
- [ ] Template: composed with the default hook, exits `0` with the script present, missing and
      not executable (warns on stderr when missing)
- [ ] Skip when `git` / `git-annex` unavailable
- [x] Install (`do_main` / `install_scenario`, `tests/bids/test_annex_hooks.py`): fresh, append to
      foreign hook with CRLF and bad bytes and mode kept, idempotent (bytes and mtime), an
      installed block kept without `--force` and replaced with it, a differing and an identical
      script, `--dry-run`, duplicates, `no-action` has no script, non-annex repo, non-repo, write
      error raises `OSError`, subdirectory, `core.hooksPath`
- [x] `AhContext`: defaults, kept values, scenario conversion, unknown scenario, non-callable
      `out_func`, no shared default list
- [x] `validate_installed_hooks(ctx) -> List[str]`: reads the installed hook and validates it for
      the scenarios of the context before any write (half block check, replaces
      `_check_half_block`); `do_main` prints each problem as `ERROR:` and returns `1`;
      `install_scenario` does not call it; tests (a real repo each): valid hooks, half block,
      full path in the message, only the scenarios of the context, every problem reported,
      repeated scenario, read again on every call, no repository, nothing written
- [x] Half block: refused with nothing written (also `--force`, dry run, a later scenario of the
      list), lone `END` and another scenario's `BEGIN` allowed
- [x] Script: kept when the block is there, refreshed / restored with `--force`, a differing
      script replaced when the block is missing, written before the hook, left alone in a dry run
- [ ] Tests for the other pending rules once they are decided (exclusivity, messages, exit code
      for a write error)
- [x] Hook: new video marked in a real `git commit`, a non-matching file not
      (`test_do_main_installed_hook_marks_files_in_a_real_commit`)
- [ ] Hook: new `_scans.tsv` and `_events.tsv` marked through the installed hook
- [ ] Hook: plain-git file, non-matching annexed file, modified file, already-marked file
      are not changed
- [ ] Hook: mixed commit; `git annex add` + `git commit`; `datalad save` when available
- [x] `is_annex_dataset`: annex repo, subdirectory, linked worktree, git repo without annex, plain
      dir, missing dir, file path, no `git` on PATH
- [x] `get_git_hooks_path`: dir and hook file path, empty name, subdirectory, `core.hooksPath`,
      linked worktree, non-repository, missing directory, no `git`
- [x] `get_installed_scenarios`: no hook, foreign hook, only BEGIN / only END, token outside the
      marker lines, longer or different token, markers inside `echo`, packaged default + template,
      hand-made marker lines, subdirectory, `core.hooksPath`, linked worktree, non-repository,
      missing directory, no `git`, hook path is a directory
- [x] `bids-inject` / `bids-qr-inject`: warning when annex dataset and scenario not installed,
      none when installed / non-annex / `--dry-run` (`test_inject_annex_hook_warning.py`)

## Installer: decisions pending

The installer was simplified; these were in the first design and are not in the current code (see
spec "The installer", "Not implemented"). Decide for each: bring it back, or drop it from the spec.

- [x] Half block refused before any write by `do_main` (done)
- [ ] `install_scenario` called on its own does not validate: a half block gets a second block
      (and `--force` would then delete the foreign lines between them); validate there too, or
      document it as internal
- [ ] The other checks before any write (both scenarios in one run, `no-action` over
      `videos-curation`) so that a refused install changes nothing
- [ ] `videos-curation` over a `no-action` block: replace it
- [ ] Messages through `out_func` (installed / updated / already installed / would be ..., the
      `no-action` NOTE, `--verbose`) so that the command is not silent
- [ ] Write errors → `ERROR:` line and exit code `1`
- [ ] Replace an outdated block without `--force`
- [ ] Repair a missing or differing script when the block is already there (it is copied only
      after the "already installed" skip now, so it needs `--force`)
- [ ] Deduplicate `scenarios` in `do_main` (it loops over the raw list, `ctx.scenarios` is the
      validated one)
- [x] Script is written before the hook so it never calls a missing script (done)
- [ ] A validation error is printed twice on the console (`logger.error` and `out_func`): keep one
- [ ] `validate_installed_hooks` re-reads the hook that `install_scenario` loads again; a buffer
      parameter was removed
- [ ] `_copy_script`: use `save_hook` / `load_hook` (lossless read, keep the mode of an existing
      script, `0755` for a new one), guard `path is None`, remove the duplicated `logger.error`
- [ ] `get_installed_scenarios(dataset_home=None, text_buf=None)`: `Optional[str]` for
      `dataset_home` and a guard for both being `None`
- [ ] Docstrings: `do_main` (still says nothing is written until all the scenarios pass the checks
      for every error, mentions messages, and describes `force` as the `no-action` rule) and
      `install_scenario` (still the old script-copy text); `AhContext.force` has the same old
      description
- [x] `annex_hooks.py` passes `black` and flake8 (done)
