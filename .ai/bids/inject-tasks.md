# `bids-inject` Task List

Tracks implementation progress against [inject-spec.md](inject-spec.md).

---

## CLI Options

- [x] `PATHS` argument — one or more `_scans.tsv` files or directories
- [x] `-f / --videos` — path to `videos.tsv`
- [x] `-d / --dataset` — BIDS dataset home directory, default `.`.
- [x] `do_main` re-validates `dataset_home` exists and is a directory, independent of the
      CLI's own `click.Path(exists=True)` check (covers direct callers that bypass the CLI) —
      reports via `out_func`/`logger.error` and returns `1`, not an exception, so it surfaces
      as a normal non-zero CLI exit code
- [x] `-r / --recursive` — recurse into subdirectories
- [x] `-b / --buffer-before` — extra video before scan onset
- [x] `-a / --buffer-after` — extra video after scan end
- [x] `-p / --buffer-policy [strict|flexible]`
- [x] `-t / --time-offset` — clock offset in seconds
- [x] `-q / --qr [none|auto|embed-existing|parse]` — option defined; logic not yet implemented
- [x] `-l / --layout [nearby|top-stimuli]`
- [x] `-z / --reprostim-timezone` — timezone for `videos.tsv` timestamps
- [x] `-Z / --bids-timezone` — timezone for BIDS `acq_time` values
- [x] `-m / --match REGEX` — filter scan records by filename
- [x] `-n / --dry-run` — short flag changed from `-d` to `-n` (rsync/make "no-op" convention);
      `-d` now used for `--dataset` above
- [x] `-w / --overwrite [skip|force|always|error]` — policy for existing output files
- [x] `-k / --lock [yes|no]` — dirty-read mode for `videos.tsv`
- [x] `-M / --metadata-only` — option defined, plumbed through to `BiContext.metadata_only`,
      implemented in `_call_split_video` (see "Metadata-only mode" under Core Logic)
- [x] `-i / --ignore-path` — repeatable path/glob to skip, relative to `--dataset`; stored in
      `BiContext.ignore_paths` (config key `ignore-paths`, see
      [cli/config-spec.md](../cli/config-spec.md))
- [x] `-v / --verbose`

---

## Core Logic

### Path / file handling
- [x] Process a single `_scans.tsv` file directly
- [x] Scan a directory for `*_scans.tsv` files (non-recursive)
- [x] Recursive directory traversal (`--recursive`)
- [x] Mixed list of files and directories in a single invocation

### videos.tsv integration
- [x] Load `videos.tsv` and resolve video paths relative to its location
- [x] Match video records by time range (`find_video_audit_by_timerange`)
- [x] Skip records where `present = False`
- [x] Warn on records where `complete = False`
- [x] Lock / dirty-read mode (`--lock no` bypasses `FileLock`)

### _scans.tsv integration
- [x] Parse `_scans.tsv` (`filename` + `acq_time` columns)
- [x] Parse optional `duration` column as `float` into `ScanRecord.duration`; missing, empty or
      `n/a` → `None` (issue #281)
- [x] `BASIC_COLS` constant (`filename`, `acq_time`, `duration`), used by both
      `parse_scans_model` (known columns, not stored in `extra`) and `save_scans_model`
      (leading column order)
- [x] Skip rewriting `_scans.tsv` when content is unchanged: `ScansModel.orig_content`
      (raw file content, `repr=False`) is kept on parse; `save_scans_model` builds the new
      content in memory, returns early if it equals `orig_content`, and updates
      `orig_content` after each actual write. Leaves unchanged annexed files (symlinks) alone.
- [x] Apply `--match` regex to filter scan records
- [x] `open_dataset_file` — read-only context manager that routes through `datalad_fuse.FsspecAdapter` when available; falls back to plain `open()` on `ImportError` or any adapter failure; used by `parse_scans_model` and `parse_scan_metadata`
- [x] `DATALAD_FUSE_AVAILABLE` — module-level bool set at import time; logged via `logger.debug`
- [ ] Filter: skip non-functional scans (those not starting with `func/`)
- [ ] Filter: skip single-volume acquisitions (4th NIfTI dimension < 2)

### ScanMetadata model
- [x] `TaskName` — parsed from BIDS JSON sidecar; `None` when absent; excluded from `extra`
- [x] `FrameAcquisitionDuration`, `AcquisitionTime`, `RepetitionTime`, `NumberOfVolumes` — existing typed fields

### Scan duration computation
- [x] Priority 1: `duration` column from `_scans.tsv`, when present (issue #281)
- [x] Priority 2: `FrameAcquisitionDuration` (ms → seconds)
- [x] Priority 3: `AcquisitionTime` array — `(t_last − t_first) + TR`
- [x] Priority 4: `RepetitionTime × NumberOfVolumes`
- [x] Warn and skip when duration cannot be determined
- [ ] `--duration` manual override option (future)

### Timezone handling
- [x] `dt_resolve_tz` — string → `tzinfo` (with `lru_cache`)
- [x] `dt_parse_bids` — ISO 8601 string → naive `datetime`
- [x] `dt_convert` — generic naive-datetime converter (core primitive)
- [x] `dt_reprostim_to_utc` / `dt_bids_to_utc`
- [x] `dt_utc_to_reprostim` / `dt_utc_to_bids`
- [x] `dt_reprostim_to_bids` / `dt_bids_to_reprostim`
- [x] `dt_tz_label` — UTC offset string for display (e.g. `UTC-05:00`)
- [x] `dt_parse_dicom_time` / `dt_time_to_sec`
- [x] Apply timezone conversion in `calc_scan_start_end_ts`

### Video matching and injection
- [x] Match scan window `[acq_time, acq_time + duration]` against video time range
- [x] Warn and skip when no video matches
- [x] Error and skip when multiple videos overlap (ambiguous match)
- [x] `nearby` layout: output next to NIfTI in same datatype folder
- [x] `top-stimuli` layout: output under `<bids_root>/stimuli/` mirroring hierarchy
- [x] `_find_bids_root` — walk up for `dataset_description.json`; fallback to `sub-` component
- [x] ReproIn `__dup-XX` suffix preserved in output filename
- [x] Media suffix determination (`_video` / `_audio` / `_audiovideo`) from `videos.tsv`
- [x] Delegate to `split-video` Python API (`do_main`)
- [x] Build `sidecar_metadata` dict from `record.metadata.TaskName` and pass to `do_main`
- [x] Populate `sidecar_metadata` via `bids/properties.py::bids_properties_from_ffprobe(input_path,
      props=sidecar_metadata)` (replaced the earlier direct `get_audio_video_info_ffprobe` call +
      manual field selection; see [properties-tasks.md](properties-tasks.md)) — adds
      `VideoCodecRFC6381` / `AudioCodecRFC6381` / `ImageBitDepth` / `ImagePixelFormat` (now
      `Image*`-prefixed, per [media-spec.md](media-spec.md)) plus other mappable
      properties (`AudioCodec`, `AudioSampleRate`, `RecordingDuration`, etc.) that
      `bids_properties_from_split_result` doesn't currently read from `sidecar_metadata`
      (harmlessly unused for now)
      (TODO: future — read from `videos.tsv` columns instead of re-running `ffprobe`)
- [x] ffprobe errors logged and injection continues (fields simply absent from `sidecar_metadata`)

### Dry-run mode
- [x] Skip `split-video` call and file writes when `--dry-run`
- [x] Structured per-scan summary printed to stdout (onset, duration, buffers, paths)
- [x] Final `[DRY-RUN] N injected, M skipped, K errors` summary line

### Ignore paths (`--ignore-path`)

- [x] `_is_ignored_path(ctx, path)` — relative-path `fnmatch` matching, absolute patterns made
      relative to `dataset_home`, directory match also ignores everything below it
- [x] Applied to scans directory traversal, whole `_scans.tsv` files and individual
      acquisition rows (before the `reprostim_*` reset)
- [x] `do_main(ignore_paths=...)` → `BiContext.ignore_paths`
- [ ] Count ignored items in the final summary

### Overwrite mode
- [x] `OverwriteMode` enum (`skip` / `force` / `always` / `error`)
- [x] Check both output `.mkv` and sidecar `.json` for existence (including symlinks)
- [x] `skip` — existing output → log info, count as skipped, return early
- [x] `force` — existing output → `os.remove()` both files, then re-inject (handles git-annex read-only symlinks)
- [x] `always` — no existence check, run `split-video` as-is (pre-feature behaviour)
- [x] `error` — existing output → log error, append to `summary.errors`, count as error

### Metadata-only mode (`--metadata-only`)
- [x] `BiContext.metadata_only: bool` field (default `False`); `do_main(..., metadata_only=False)`
      parameter, passed through from the CLI.
- [x] When set: bypass `--overwrite` skip/force/error/always logic entirely (never writes the
      output file, so none of those modes apply) — `_call_split_video` branches into a dedicated
      `if ctx.metadata_only: ... else: <existing overwrite/dry-run/makedirs/ffprobe path>` split
- [x] When set: skip `os.makedirs` for the output directory
- [x] When set: skip the `bids_properties_from_ffprobe(input_path, ...)` call (nothing consumes
      `sidecar_metadata` since no sidecar is written)
- [x] Existence check against `output_path` (the `.mkv`) only — not the sidecar `.json`, not the
      NIfTI acquisition file
- [x] Missing `output_path` → error and skip (`ctx.summary.errors`/`n_errors`), same bookkeeping
      pattern as the ambiguous-match error; continue with remaining records; `split-video` is
      never even invoked (existence check happens first)
- [x] Present `output_path` → call `split_video_main(..., phantom_mode=True, sidecar_json=None)`,
      build the dedicated media `ScanRecord` from the returned `SplitResult` exactly as the real
      path does (shared tail code, unchanged), `upsert_media_row` as today
- [x] Fully composes with `--match`, `--dry-run` (own dry-run branch: reports the planned refresh,
      counts as injected, writes nothing), the unconditional acquisition-row `reprostim_*` →
      `n/a` reset, and `_do_inject_scans_json` — none of those needed to change
- [x] Code comment (`# NOTE:`) documenting the deliberate no-drift-protection scope decision —
      no cross-check of recomputed values against the existing sidecar JSON (see spec "Known
      limitation — no drift protection")

### Summary / reporting
- [x] Count processed / injected / skipped / error records per run
- [x] Print final `N processed, N injected, M skipped, K errors` summary line
- [x] In verbose mode, print numbered error list after summary
- [x] Non-zero exit code on errors
- [x] Capture `ERROR:` lines from `split-video` `out_func` for detailed error summary

---

## Outputs

### A) Media file (`.mkv`) — BEP044:Stimuli
- [x] Output filename derived from NIfTI basename + `_recording-reprostim_<suffix>`
- [x] Output directory created if missing

### B) Sidecar JSON — BEP047:Behavior
- [x] Write `_recording-reprostim_<suffix>.json` alongside the `.mkv`
- [x] Include onset, duration, actual buffer values, etc
- [x] `RecordingDuration` maps from `SplitResult.buffer_duration` (total file duration with buffers)
- [ ] Confirm field names against BEP044/BEP047 schema

### C) QR codes file — BIDS events-like `.tsv`
- [ ] Write `_recording-reprostim_events.tsv` (or finalised suffix) when QR data available
- [ ] Finalise suffix name (`_qrcodes` / `_codes` / `_qr` / `_qrinfo`)
- [ ] Columns: `onset`, `duration`, plus QR-derived fields

### D) _scans.tsv annotation — dedicated media row (issue #276)

> Supersedes the original design where `reprostim_*` columns were written onto the source
> acquisition's row. See [inject-spec.md](inject-spec.md) Output D for the current design.

- [x] Add `ScansModel` / `ScanRecord` fields for the four annotation columns
- [x] `ScanRecordKind` enum (`NIFTI_GZ`/`NIFTI`/`REPROSTIM_VIDEO`/`REPROSTIM_AUDIO`/
      `REPROSTIM_AUDIOVIDEO`/`UNKNOWN`) with `is_reprostim_media`/`is_nifti` convenience
      properties; `calc_scan_record_kind(filename)` classifier — supersedes the earlier ad
      hoc `_is_media_row(filename)` boolean helper
- [x] `ScanRecord.kind` is a **plain stored field** (default `ScanRecordKind.UNKNOWN`), not a
      pydantic `computed_field` — computed explicitly, once, at each of the two production
      construction sites (`parse_scans_model` for every parsed row; `_call_split_video` for
      the media row it builds), not auto-re-derived from `filename` on every access
- [x] `_call_split_video` sets `kind` explicitly on the media row it builds — required because
      `upsert_media_row` may append it onto `scans.records` while `_do_inject_reprostim_scans`'s
      `for sr in scans.records:` loop is still running (Python's list iterator visits items
      appended mid-iteration); without it the appended row would default to `UNKNOWN`, miss
      the `is_reprostim_media` skip, and have its just-set `reprostim_*` wiped by the
      unconditional acquisition-row reset — covered by
      `test_scans_tsv_media_row_not_reprocessed_as_acquisition`
- [x] Exclude media rows (`sr.kind.is_reprostim_media`) from the main per-acquisition loop in
      `_do_inject_reprostim_scans` (no duration/video-match/split-video attempted on them)
- [x] Force every **acquisition** row's `reprostim_path`/`reprostim_offset`/
      `reprostim_buffer_before`/`reprostim_buffer_after` to `n/a` unconditionally on every
      save — regardless of `--match`, regardless of matched/skipped/errored outcome, and
      regardless of stale values already present (migrates pre-#276 files in a single run)
- [x] Existing media rows whose acquisition is not (re-)injected this run (excluded by
      `--match`, no video match, error) are left untouched — never deleted/blanked
- [x] Build the dedicated media `ScanRecord`: `filename` (media file's session-relative path),
      `acq_time` (acquisition's raw `acq_time` string minus `reprostim_buffer_before`,
      always formatted with microsecond precision regardless of the source string's own
      precision), `operator` = `f"reprostim:{__version__}"` (only when an `operator`
      column already exists in the file), other pre-existing extra columns = `n/a`,
      `reprostim_*` = real `SplitResult` values
- [x] Media row `duration` = `SplitResult.buffer_duration` — full clip length, including
      pre-/post-scan buffers (issue #281); refreshed on re-run since the upsert replaces
      the whole row
- [x] Upsert by `filename`: update the existing media row in place if one is found in the
      model, else append a new `ScanRecord` (handles re-runs without duplicating rows)
- [x] Sort `ScansModel.records` by parsed `acq_time` ascending (stable) before `save_scans_model`
      writes the file — runs once per `_do_inject_reprostim_scans` call, after all rows are processed
- [x] Preserve all existing columns; append new ones to the right
- [x] Skip write-back in `--dry-run` mode
- [x] `reprostim_path` stored relative to `videos.tsv` location (consistent with `videos.tsv` path convention)
- [x] `src/reprostim/assets/bids/scans.json` — default BIDS data-dictionary sidecar documenting
      `filename`, `acq_time`, `duration` (`Units: "s"`, issue #281), and all four `reprostim_*`
      columns (`LongName`/`Description`/`Units`)
- [x] Limit dedicated media-row insertion to `--layout nearby` for now (see spec Open Questions #16);
      `top-stimuli` keeps pre-#276 behavior

### E) scans.json data-dictionary sync
- [x] `_load_default_scans_json()` — reads the packaged default sample via `importlib.resources`
- [x] `_do_inject_scans_json(ctx)` — called by `_do_inject_all` as its first step, before any
      path in `paths` is processed
- [x] Creates `<dataset_home>/scans.json` verbatim from the default sample when missing
- [x] No-op (no rewrite) when the existing file already has every default field
- [x] Appends only the missing default fields when the existing file has some but not all;
      existing fields (default or custom, e.g. a hand-added `operator` entry) are never
      overwritten
- [x] Invalid/unparseable existing `scans.json` → reported via `ctx.summary.errors`/`n_errors`
      and `out_func`/`logger.error`, file left untouched, does not raise and does not abort
      the rest of `_do_inject_all`
- [x] Honours `--dry-run` — logs/reports what would change, writes nothing

---

## QR Modes

- [x] `none` — default, already working (no-op)
- [ ] `auto` — use JSONL if present alongside video, else skip refinement
- [ ] `embed-existing` — load pre-parsed QR JSONL; error if missing
- [ ] `parse` — invoke `qr-parse` on-the-fly on source video, then load results
- [ ] Apply QR-derived timing offset to `start / duration`

---

## Documentation

- [x] `split-video` added to RTD CLI index (`docs/source/cli/split-video.rst`)
- [x] `split-video` added to RTD API reference (`docs/source/api/index.rst`)
- [x] `bids-inject` listed in RTD CLI index
- [x] Spec: `--lock` section
- [x] Spec: Layout Modes section
- [x] Spec: Timezone Handling section with full `dt_` API
- [x] Spec: Overwrite Mode section (all 4 modes, git-annex interaction)
- [x] Warn once (not with `--dry-run`) when a git-annex dataset has no `videos-curation` hook
      (issue #287, [annex-hooks-spec.md](annex-hooks-spec.md)); both `bids-inject` and `bids-qr-inject`

---

## Tests and Code Coverage

Test file locations (mirroring the modules under `src/reprostim/bids/`):
`tests/bids/test_inject.py`, `tests/bids/test_scans.py`, `tests/bids/test_dt.py`, with shared
helpers in `tests/bids/helpers.py`; CLI tests in `tests/cli/test_cmd_bids_inject.py`.

### Datetime / Timezone API (`dt_` functions)

- [x] `dt_resolve_tz("local")` → returns a valid `tzinfo`
- [x] `dt_resolve_tz("UTC")` → `ZoneInfo("UTC")`
- [x] `dt_resolve_tz("America/New_York")` → correct IANA zone
- [x] `dt_resolve_tz("invalid/Zone")` → raises `ZoneInfoNotFoundError`
- [x] `dt_resolve_tz` caching — same object returned on repeated calls with same name
- [x] `dt_parse_bids` — naive ISO string → naive `datetime`
- [x] `dt_parse_bids` — ISO string with UTC offset → strip `tzinfo`, return naive
- [x] `dt_parse_bids` — invalid string → raises `ValueError`
- [x] `dt_tz_label` — format is `UTC±HH:MM`
- [x] `dt_tz_label("UTC")` → `UTC+00:00`
- [x] `dt_convert` — round-trip: `convert(dt, tz_a, tz_b)` then back equals original
- [x] `dt_reprostim_to_utc` — US Eastern naive → UTC naive (known offset)
- [x] `dt_bids_to_utc` — same as above (independent function)
- [x] `dt_utc_to_reprostim` — inverse of `dt_reprostim_to_utc`
- [x] `dt_utc_to_bids` — inverse of `dt_bids_to_utc`
- [x] `dt_reprostim_to_bids` — same TZ: identity; different TZ: correct shift
- [x] `dt_bids_to_reprostim` — inverse of `dt_reprostim_to_bids`
- [x] `dt_parse_dicom_time` — full format `HHMMSS.FFFFFF`
- [x] `dt_parse_dicom_time` — short format `HHMMSS` (no fractional seconds)
- [x] `dt_parse_dicom_time` — leap second `SS=60` clamped to `59`
- [x] `dt_parse_dicom_time` — invalid format → raises `ValueError`
- [x] `dt_time_to_sec` — midnight → `0.0`
- [x] `dt_time_to_sec` — known time → correct total seconds incl. microseconds

### Internal helpers

- [x] `_calc_bids_output_stem` — standard BIDS name (e.g. `_bold.nii.gz`) → correct stem, empty reproin suffix
- [x] `_calc_bids_output_stem` — ReproIn `__dup-01` suffix → extracted correctly
- [x] `_calc_bids_output_stem` — `.nii` (non-gzipped) → correct stem
- [x] `_calc_media_suffix` — video only → `_video`
- [x] `_calc_media_suffix` — audio only → `_audio`
- [x] `_calc_media_suffix` — both → `_audiovideo`
- [x] `_calc_media_suffix` — neither → `None`
- [x] `calc_scan_record_kind` — `.nii.gz`/`.nii`/`_recording-reprostim_video.mkv`/
      `_recording-reprostim_audio.mkv`/`_recording-reprostim_audiovideo.mkv`/other → correct
      `ScanRecordKind`
- [x] `ScanRecordKind.is_reprostim_media` / `.is_nifti` — correct for all six values
- [x] `ScanRecord.kind` — plain field defaulting to `ScanRecordKind.UNKNOWN` when not passed to
      the constructor (not auto-derived from `filename`); explicit `kind=...` is honored
- [x] `parse_scans_model` — computes `kind` correctly for each parsed row via
      `calc_scan_record_kind(row["filename"])`
- [x] `_calc_sidecar_json(sr: ScanRecord)` — derives the JSON sidecar filename from `sr.kind`:
      `.nii.gz`/`.nii` → `.json` for `NIFTI_GZ`/`NIFTI` (existing logic, now `kind`-dispatched
      instead of re-checking the filename suffix); `.mkv` → `.json` for any `REPROSTIM_*` kind
      (mirrors the NIfTI logic for dedicated media rows); `None` (+ warning) for `UNKNOWN`.
      `parse_scan_metadata` now delegates to it instead of inlining the extension-stripping
- [x] `ScanMetadata.TaskName` — defaults to `None`
- [x] `ScanMetadata.TaskName` — stores task name string when set
- [x] `parse_scan_metadata` — reads `TaskName` from JSON sidecar when present
- [x] `parse_scan_metadata` — `TaskName` is `None` when key absent from sidecar
- [x] `parse_scan_metadata` — `TaskName` is NOT stored in `extra` (it is a known key)
- [x] `calc_scan_duration_sec` — Priority 1: `FrameAcquisitionDuration` (ms → sec)
- [x] `calc_scan_duration_sec` — Priority 2: `AcquisitionTime` array (2+ elements)
- [x] `calc_scan_duration_sec` — Priority 2: `AcquisitionTime` with single element → falls through
- [x] `calc_scan_duration_sec` — Priority 3: `RepetitionTime × NumberOfVolumes`
- [x] `calc_scan_duration_sec` — no metadata → `None`
- [x] `calc_scan_start_end_ts` — basic: `acq_time` + `duration_sec` → correct `(start, end)`
- [x] `calc_scan_start_end_ts` — `time_offset` applied correctly
- [x] `calc_scan_start_end_ts` — timezone conversion: BIDS UTC → ReproStim Eastern shifts time
- [x] `calc_scan_start_end_ts` — `duration_sec = None` → returns `None`
- [x] `_find_bids_root` — `dataset_description.json` found by walking up
- [x] `_find_bids_root` — fallback: parent of first `sub-` path component
- [x] `is_scans_file` — `*_scans.tsv` existing file → `True`
- [x] `is_scans_file` — directory or non-matching name → `False`
- [x] `DATALAD_FUSE_AVAILABLE` — is a `bool` set at module import time
- [x] `open_dataset_file` — plain fallback reads content correctly
- [x] `open_dataset_file` — adapter path reads content via mocked `FsspecAdapter`
- [x] `open_dataset_file` — `FsspecAdapter()` setup failure falls back to plain `open()`
- [x] `open_dataset_file` — `adapter.open()` failure falls back to plain `open()`
- [x] `open_dataset_file` — caller exception propagates (not swallowed) on plain path
- [x] `open_dataset_file` — caller exception propagates (not swallowed) on adapter path
- [x] `open_dataset_file` — `newline=""` forwarded correctly (CR+LF not translated)

### sidecar_metadata propagation

- [x] `_call_split_video` passes `sidecar_metadata` with `TaskName` to `split-video`
- [x] `_call_split_video` passes empty `sidecar_metadata` when `TaskName` absent
- [x] `_call_split_video` adds `VideoCodecRFC6381` / `AudioCodecRFC6381` to `sidecar_metadata` via
      `bids_properties_from_ffprobe` *(was: direct `get_audio_video_info_ffprobe` call)*
- [x] `_call_split_video` adds `ImageBitDepth` / `ImagePixelFormat` to `sidecar_metadata` via
      `bids_properties_from_ffprobe` *(was: unprefixed `BitDepth` / `PixelFormat`)*
- [x] ffprobe failure logs error and injection continues; fields simply absent from
      `sidecar_metadata`
- [x] `bids_properties_from_split_result` uses `VideoCodecRFC6381` / `AudioCodecRFC6381` from `sidecar_metadata` when provided
- [x] `bids_properties_from_split_result` defaults `VideoCodecRFC6381` / `AudioCodecRFC6381` to `"n/a"` when absent
- [x] `bids_properties_from_split_result` writes `ImageBitDepth` (int) / `ImagePixelFormat` (str) from
      `sidecar_metadata` when present *(was: unprefixed `BitDepth` / `PixelFormat`)*
- [x] `bids_properties_from_split_result` omits `ImageBitDepth` / `ImagePixelFormat` when absent from
      `sidecar_metadata`
- [x] `bids_properties_from_split_result` writes `VideoFrameCount` (int) from `sidecar_metadata` when present, omits
      when absent — new field, populated via `video.frame_count` (see
      [properties-tasks.md](properties-tasks.md))
- [x] `bids_properties_from_split_result`'s BIDS-field-name dict keys (`RecordingDuration`, `VideoCodec`,
      `VideoCodecRFC6381`, `VideoFrameRate`, `ImageWidth`, `ImageHeight`, `ImageBitDepth`,
      `ImagePixelFormat`, `VideoFrameCount`, `AudioCodec`, `AudioCodecRFC6381`,
      `AudioSampleRate`, `AudioBitDepth`, `AudioChannelCount`) now reference
      `BidsMediaProperty.*.value` constants from `bids/media.py` instead of raw string literals.
      Only `TaskName`/`Device`/`DeviceSerialNumber` remain raw strings (ReproStim/non-BEP044
      extras — no `BidsMediaProperty` member exists for them).
- [x] `Width`/`Height` renamed to `ImageWidth`/`ImageHeight` in `bids_properties_from_split_result` output (from
      `sr.video_width`/`sr.video_height`), and `FrameRate` renamed to `VideoFrameRate` (from
      `sr.video_frame_rate`) — field-naming reconciliation now fully resolved, see spec
      Open Questions #4

### Integration tests (with synthetic BIDS fixture)

> Requires a small synthetic BIDS dataset fixture (a few `_scans.tsv` files, stub JSON
> sidecars, and a stub `videos.tsv`) committed under `tests/data/bids/` *(originally
> `tests/data/bids_inject/`, renamed for reuse across other `reprostim.bids` module tests)*.

- [ ] Single `_scans.tsv` + matching video → `split-video` called with correct args (mocked)
- [x] Dry-run: `split-video` not called; planned actions logged
- [x] No matching video → scan skipped; no error raised
- [x] Ambiguous match (2 videos overlap) → error logged with scan window + matched video list
- [x] `--match 'func/.*'` → only functional scans processed
- [ ] `--recursive` → all `_scans.tsv` files under directory tree processed
- [ ] `nearby` layout → output path is beside NIfTI
- [x] `top-stimuli` layout → output path is under `stimuli/`
- [x] ReproIn `__dup-01` filename → suffix preserved in output `.mkv` name
- [ ] `--lock no` → `FileLock` not acquired (mock / spy on `_get_tsv_records`)
- [ ] `--reprostim-timezone` / `--bids-timezone` → passed into `BiContext` correctly
- [ ] Mixed timezone scenario: Eastern ReproStim + UTC BIDS → times align after conversion

### _scans.tsv annotation tests

#### Unit tests (helpers + parse/save APIs)
- [x] `_parse_bids_float` — valid float string, integer string, `n/a`, `None`, empty string
- [x] `_parse_bids_int` — valid integer strings, `n/a`, `None`, empty string, non-integer raises
- [x] `_get_mode_cols` — columns per mode (enum or string), unknown mode raises, no overlap
- [x] `_parse_bids_str` — valid string, `n/a`, `None`, empty string
- [x] `_format_bids_str` — `None` → `"n/a"`, float, string passthrough, zero
- [x] `REPROSTIM_COLS` — constant exported and used in both parse and save
- [x] `parse_scans_model` — `reprostim_*` columns absent → fields default to `None`
- [x] `parse_scans_model` — `reprostim_*` columns present → fields populated correctly
- [x] `parse_scans_model` — `n/a` values → fields parse to `None`
- [x] `parse_scans_model` — `reprostim_*` columns NOT stored in `extra`
- [x] `save_scans_model` — appends `reprostim_*` columns after existing columns
- [x] `save_scans_model` — `None` values written as `"n/a"`
- [x] `save_scans_model` — existing extra columns preserved
- [x] `save_scans_model` — `reprostim_*` columns appear in `REPROSTIM_COLS` order
- [x] `parse_scans_model` — `duration` parsed as `float`
      (`test_parse_scans_model_duration_parsed_as_float`)
- [x] `calc_scan_duration_sec` — `duration` column used without sidecar metadata, and takes
      priority over sidecar metadata
      (`test_calc_scan_duration_sec_no_metadata_uses_duration_column`,
      `test_calc_scan_duration_sec_falls_back_to_duration_column`)
- [x] `parse_scans_model` — raw file content stored in `orig_content`
      (`test_parse_scans_model_stores_orig_content`)
- [x] `save_scans_model` — unchanged content → no write, annex symlink stays a symlink
      (`test_save_scans_model_unchanged_content_skips_write`)
- [x] `save_scans_model` — `orig_content` updated after write; saving the same model twice
      opens the file only once (`test_save_scans_model_second_save_skipped`)
- [x] `save_scans_model` — changed record after load → file written
      (`test_save_scans_model_changed_record_is_written`)
- [x] `save_scans_model` — model built without `orig_content` → always written
      (`test_save_scans_model_without_orig_content_always_writes`)
- [ ] Integration: media row `duration` equals `SplitResult.buffer_duration` after injection

#### Integration tests (end-to-end via `_do_inject_reprostim_scans` / `_call_split_video`)

- [x] Successful injection → a new media row is appended with correct `filename`, `acq_time`
      (acq_time − buffer_before), `operator` (`reprostim:{__version__}`, only if `operator`
      column pre-exists), and all four `reprostim_*` columns
- [x] Source acquisition row's `reprostim_*` columns are always `n/a`, including on success
- [x] `reprostim_path` on the media row is relative to `videos.tsv` location, not absolute
- [x] Rows never matched to a video (skipped) → acquisition row's `reprostim_*` stay `n/a`
      (covered via the anat/non-matched rows in the successful-injection test)
- [x] Failed split → acquisition row's `reprostim_*` cleared to `n/a`
      (`test_scans_tsv_failed_split_clears_stale_reprostim_cols`)
- [x] Re-run (media row already present, matched by `filename`) → row updated in-place, no
      duplicate row
- [x] Records are sorted by `acq_time` ascending after processing, before write
      (`test_scans_tsv_media_rows_sorted_by_acq_time`)
- [x] `--dry-run` → `_scans.tsv` not modified (no media row inserted)
- [x] `--layout top-stimuli` → no dedicated media row inserted (out of scope per spec Open
      Questions #16); acquisition row's `reprostim_*` remain `n/a`
      (`test_scans_tsv_top_stimuli_layout_creates_no_media_row`)

#### Migration / idempotency tests

- [x] Pre-#276-style file (acquisition row has real `reprostim_*` values, no media row) →
      after one run: acquisition row's `reprostim_*` are `n/a`, a new media row exists with
      correct values (`test_scans_tsv_migrates_pre_276_layout_in_one_run`)
- [x] Pre-#276-style row excluded by `--match` this run → its stale `reprostim_*` are still
      forced to `n/a` on save (row is loaded/rewritten even though not reprocessed)
- [x] File already has a correct media row (prior #276-compliant run) + acquisition
      re-injected this run → media row updated in place, no duplicate row, row count
      unchanged (`test_scans_tsv_rerun_updates_in_place_no_duplication`)
- [x] File has a media row whose acquisition's `--match` excludes it this run → media row
      left byte-for-byte untouched
      (`test_scans_tsv_existing_media_row_untouched_when_not_reinjected`)
- [x] Media rows themselves are excluded from the main per-acquisition loop — no spurious
      "cannot determine duration" warning/error for a row whose `kind.is_reprostim_media`
      (implied by all integration tests above passing with a media row already present in
      the file; no dedicated regression test for the warning's absence)

### scans.json data-dictionary sync tests (`_do_inject_scans_json`)
- [x] Missing `scans.json` → created verbatim from `_load_default_scans_json()`
- [x] Existing `scans.json` with every default field (plus a custom field) → byte-for-byte
      untouched (no-op)
- [x] Existing `scans.json` missing some default fields → only those appended; existing
      default and custom fields preserved untouched
- [x] `--dry-run`, missing file → nothing written, `[DRY-RUN] Would create ...` reported
- [x] `--dry-run`, incomplete file → nothing written, `[DRY-RUN] Would add missing field ...`
      reported
- [x] Invalid JSON in existing `scans.json` → reported via `ctx.summary`/`out_func`, file left
      untouched, no exception raised
- [x] `do_main` end-to-end (`dry_run=False`) → `<dataset_home>/scans.json` created as the
      pipeline's first step, before any `_scans.tsv` is processed

### Ignore path tests

- [x] Pattern matching: empty list, dir, trailing `/`, `./` prefix, non-matching, glob
      (`test_is_ignored_patterns`)
- [x] Absolute pattern inside `dataset_home` (`test_is_ignored_absolute_pattern`)
- [x] CLI `--ignore-path` / `-i` repeatable → `ignore_paths` passed to `do_main`
      (`test_cli_ignore_path_repeatable`)
- [x] End-to-end baseline: scan processed without `--ignore-path`
      (`test_ignore_path_baseline_processes_scan`)
- [x] Ignored `_scans.tsv` file → not processed, file untouched, nothing counted
      (`test_ignore_path_scans_file_skipped`)
- [x] Ignored session directory passed as PATH → skipped as a whole
      (`test_ignore_path_scans_dir_skipped`)
- [x] Ignored acquisition rows → not processed or counted, no media row created
      (`test_ignore_path_scan_row_skipped`, `test_ignore_path_all_rows_ignored_nothing_processed`)
- [x] Ignored rows are not counted in the summary (covered by the tests above, which assert
      the `N processed, ...` line)

### Overwrite mode tests

- [x] `skip` + existing output → 0 injected, files untouched, counted as skipped
- [x] `skip` + no existing output → 1 injected (normal path)
- [x] `force` + existing output → both `.mkv` and `.json` removed, 1 injected
- [x] `always` + existing output → 1 injected, files not pre-removed
- [x] `error` + existing output → exit 1, 1 error, error detail in verbose output
- [x] `error` + no existing output → 1 injected (normal path)

### Metadata-only mode tests

- [x] `--metadata-only` + existing media file → media row upserted with recomputed values;
      `.mkv`/sidecar `.json` untouched byte-for-byte; `--overwrite error` (which would normally
      fail) has no effect
      (`test_metadata_only_existing_media_upserts_without_touching_files`)
- [x] `--metadata-only` + missing media file → 1 error, `0 injected`, no row upserted,
      exit code non-zero, `split-video` never invoked (existence check happens first)
      (`test_metadata_only_missing_media_errors`)
- [x] `--metadata-only` → `--overwrite` value has no effect regardless of skip/force/always/error
      (covered via `overwrite="error"` in the existing-media test above)
- [x] `--metadata-only --dry-run` → no `_scans.tsv` write, same as plain `--dry-run`
      (`test_metadata_only_dry_run_does_not_modify_file`)
- [x] `--metadata-only` + `--match` excluding a scan → unaffected; not a dedicated test since
      `--match` filtering happens in `_do_inject_reprostim_scans` before `_call_split_video` is ever
      reached, unrelated to `ctx.metadata_only`
- [x] `bids_properties_from_ffprobe` NOT called when `--metadata-only` is set
      (`test_metadata_only_skips_ffprobe_call`)
- [x] `os.makedirs` NOT called for the output directory when `--metadata-only` is set
      (`test_metadata_only_skips_makedirs`)
- [x] Existence check excludes the sidecar `.json`/NIfTI file — only the `.mkv` is checked
      (`test_metadata_only_excludes_nifti_and_json_from_existence_check`)

### sidecar_metadata propagation tests

- [x] `_call_split_video` passes `sidecar_metadata` with `TaskName` from `record.metadata` to `split-video` `do_main`
- [x] `_call_split_video` passes empty `sidecar_metadata` when `TaskName` is absent from sidecar JSON

### CLI tests (Click `CliRunner`)

- [ ] `--help` renders without error
- [ ] Missing `--videos` → non-zero exit with error message
- [ ] Missing `PATHS` → non-zero exit with error message
- [ ] `--lock yes` / `--lock no` → converted to `bool` correctly in `do_main`
- [ ] `--reprostim-timezone America/New_York` passed through to `do_main`
- [ ] `--bids-timezone UTC` passed through to `do_main`
- [ ] Unknown `--layout` value → Click error (invalid choice)
- [x] `-M` / `--metadata-only` flag → `metadata_only=True` passed to `do_main`

### Coverage targets

| Module | Target | Current |
|---|---|---|
| `bids/dt.py` — `dt_` API functions | 100% | **100%** ✓ |
| `bids/inject.py` — internal helpers | ≥ 90% | 0% (pending) |
| `bids/inject.py` — overall | ≥ 80% | 34% (pending) |
| `cli/cmd_bids_inject.py` | ≥ 80% | 0% (pending) |

### Test infrastructure

- [x] Create `tests/bids/` package (`__init__.py`) *(originally `tests/qr/`, moved along with
      `bids_inject.py` → `bids/inject.py`)*
- [x] Create `tests/bids/test_inject.py` *(originally `tests/qr/test_bids_inject.py`)*
- [x] Create synthetic BIDS fixture under `tests/data/bids/` *(originally `tests/data/bids_inject/`)*
  - [x] `dataset_description.json`
  - [x] `sub-qa/ses-20250814/sub-qa_ses-20250814_scans.tsv` (2–3 rows)
  - [x] Stub JSON sidecars for each scan row
  - [ ] Stub `videos.tsv` with matching time ranges (generated per-test in `tmp_path`)
- [ ] Configure `pytest-cov` in `pyproject.toml` (or `setup.cfg`) with coverage report
- [ ] Add coverage badge / report to CI if not already present

---

## Open Questions / Future Work

- [ ] **Multi-video case** — scan spanning two capture files; currently errors (issue #14)
- [ ] **QR-sync / `bids-qr-sync`** — future tool; `--qr` modes lay the groundwork
- [ ] **Anonymized datasets** — `--time-offset` is manual; needs calibration workflow
- [ ] **Testing** — test datasets with known video-scan alignments
- [ ] **Strict Timing Mode** — integrate `tmaps` / `reproflow-data-sync` calibration data
- [ ] **Parallel processing** — `--jobs` option; lock protection for shared counters
- [ ] **con/duct integration**
- [ ] **`--skip` error policy** — e.g. `--skip=absent-video,unknown-timing,...`
- [x] **`--overwrite` policy** — `-w / --overwrite [skip|force|always|error]` implemented for existing output file handling
- [ ] **`--duration` override** — manual scan duration for edge cases
- [x] **Dedicated media row (issue #276)** — implemented per spec Output D, see
      "D) _scans.tsv annotation" section above
- [ ] **`top-stimuli` + dedicated media row** — deferred, filename not session-relative when
      media lives under top-level `stimuli/` (spec Open Questions #16)
- [ ] **`bids-qr-inject` (issue #275)** — future tool; will add QR-derived columns to the same
      dedicated media row introduced by #276
- [x] **`--metadata-only`** — refresh `_scans.tsv`/`scans.json` for already-generated media via
      `split-video`'s `phantom_mode`; implemented per spec "Metadata-Only Mode"
- [ ] **`--metadata-only` drift protection** — deliberately deferred (see spec "Known limitation
      — no drift protection"); revisit if it proves to be a practical problem
