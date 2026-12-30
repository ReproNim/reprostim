# BIDS Inject Tool Specification

## Overview

The `bids-inject` command is a higher-level orchestration tool that integrates ReproStim video
recordings into a BIDS (Brain Imaging Data Structure) dataset. It cross-references the ReproStim
`videos.tsv` inventory with BIDS `_scans.tsv` files to identify which video segments correspond
to which functional (or other) MRI acquisitions, then delegates to `split-video` to extract and
place the correctly-timed video clips into the BIDS dataset.

Corresponds to GitHub issue: https://github.com/ReproNim/reprostim/issues/14

---

## Motivation

During an fMRI session, `reprostim-videocapture` continuously records long `.mkv` files that
may span multiple scan runs. After the session, researchers need individual video clips that
precisely match each DICOM series so that:

- The stimulus video for `sub-01/func/sub-01_task-rest_bold.nii.gz` can be found as
  `sub-01/func/sub-01_task-rest_bold.mkv` (plus a sidecar `.json`).
- Timing metadata (onset, duration, actual buffers) is stored alongside the BIDS data.
- No manual per-run slicing is required.

---

## Inputs

| Source              | Description                                                                                                                                                                                          |
|---------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `videos.tsv`        | ReproStim video inventory (produced by `video-audit`). Contains per-file paths, start/end timestamps, duration, completeness flags. Video file paths are resolved relative to `videos.tsv` location. |
| BIDS `_scans.tsv`   | Per-subject/session scan manifest. Contains `filename` (relative BIDS path), `acq_time` (ISO 8601 datetime of scan start) and, optionally, `duration` (seconds; preferred scan duration source). |
| DICOM JSON sidecars | `*_bold.json` / `*_T1w.json` etc. Contain `AcquisitionTime` array and/or `FrameAcquisitionDuration` for computing scan duration.                                                                     |
| CLI options         | Buffer sizes, buffer policy, time-offset, QR mode, _scan.tsv path.                                                                                                                                   |

---

## Outputs

For each matched BIDS acquisition, up to three files are produced:

### A) Media file — BEP044:Stimuli

A sliced `.mkv` recording of the stimulus presented during the scan. The filename uses the same
basename as the source NIfTI but replaces the BIDS suffix with a recording-type suffix per
[BEP044:Stimuli](https://bids.neuroimaging.io/bep044):

- `_recording-reprostim_video.mkv` — video only
- `_recording-reprostim_audio.mkv` — audio only
- `_recording-reprostim_audiovideo.mkv` — combined audio+video (typical for ReproStim `.mkv`)

The media type suffix is determined from the source video's `videos.tsv` metadata produced by
`video-audit`. The relevant columns are `audio_sr` (audio sample rate / stream info) and
`video_res_detected` (detected video resolution):

| `video_res_detected` | `audio_sr`     | Suffix        |
|----------------------|----------------|---------------|
| present              | absent / `n/a` | `_video`      |
| absent / `n/a`       | present        | `_audio`      |
| present              | present        | `_audiovideo` |
| absent / `n/a`       | absent / `n/a` | skip/warn     |

If neither stream is detected the file is skipped with a warning.

Example (nearby layout):
```
sub-qa/ses-20250814/func/sub-qa_ses-20250814_acq-faX77_recording-reprostim_audiovideo.mkv
```

### B) Sidecar metadata — BEP047:Behavior + ReproStim extras

A `.json` file with the same basename as the media file (A), following
[BEP047:Behavior](https://bids.neuroimaging.io/bep047) conventions and extended with
ReproStim-specific fields from the capture logs. Contains onset, duration, actual buffer
values, source video path, and other reprostim-videocapture metadata.
**No absolute dates stored; times only.**

Example:
```
sub-qa/ses-20250814/func/sub-qa_ses-20250814_acq-faX77_recording-reprostim_audiovideo.json
```

### D) _scans.tsv annotation — dedicated media row

Corresponds to GitHub issue: https://github.com/ReproNim/reprostim/issues/276

> **Supersedes the original design.** The first implementation of this feature wrote the
> `reprostim_*` columns onto the *same row* as the source `.nii.gz`/`.tsv` acquisition. Issue
> #276 pointed out that this conflates two different things — the DICOM/NIfTI acquisition and
> the injected media file are separate BIDS entities (the media file has its own `filename`,
> the same way an `_events.tsv` or `_physio.tsv` file would) — and that the media file should
> get its own row instead.

After a successful injection, `bids-inject` adds (or updates, on re-run) a **dedicated row**
in the same `_scans.tsv` file for the injected media file (Output A) itself, in addition to
leaving the original acquisition's row untouched aside from its `reprostim_*` columns always
reading `n/a` (those columns describe a video file, which the acquisition row is not).

**Column name prefix — `reprostim_`:** the longer prefix is preferred over `r_` because it
is self-documenting, unambiguous if multiple tools annotate the same scans file, and avoids
namespace collisions.

| Column                     | Source in `SplitResult`   | Description                                                                                   |
|----------------------------|---------------------------|-----------------------------------------------------------------------------------------------|
| `reprostim_buffer_before`  | `buffer_before`           | Actual buffer prepended before scan onset, in seconds.                                        |
| `reprostim_buffer_after`   | `buffer_after`            | Actual buffer appended after scan end, in seconds.                                            |
| `reprostim_path`           | `input_path` (relative)   | Path to the source `.mkv` file, relative to the `videos.tsv` location.                       |
| `reprostim_offset`         | `orig_buffer_offset`      | Offset of the buffer-segment start into the source video, in seconds (`buf_seg.offset_sec`).  |

These four columns are written **only** on the media row. They are always `n/a` on every
other row (acquisition rows that were matched and injected, rows that were skipped, and rows
that errored) — matching the general "fill absent values with the literal `n/a`" rule from
the issue.

#### Row classification — `ScanRecordKind`

Every `ScanRecord` carries a `kind: ScanRecordKind` field. Unlike a pydantic computed
property, `kind` is a **plain stored field computed once, explicitly, at the point a
`ScanRecord` is built** — via `calc_scan_record_kind(filename)` — rather than re-derived
automatically every time `filename` is read. There are exactly two production call sites that
must compute it explicitly:

1. `parse_scans_model` — for every row read from an existing `_scans.tsv` file.
2. `_call_split_video` — for the dedicated media `ScanRecord` it builds on a successful
   injection (see Insert-or-update below).

A `ScanRecord` constructed without an explicit `kind` defaults to `ScanRecordKind.UNKNOWN`
regardless of its `filename` — callers that need a correct classification must pass it.

| `ScanRecordKind` value  | Matches                                                              |
|-------------------------|-----------------------------------------------------------------------|
| `NIFTI_GZ`               | `filename` ends with `.nii.gz`                                       |
| `NIFTI`                  | `filename` ends with `.nii` (uncompressed)                           |
| `REPROSTIM_VIDEO`        | `filename` ends with `_recording-reprostim_video.mkv`                |
| `REPROSTIM_AUDIO`        | `filename` ends with `_recording-reprostim_audio.mkv`                |
| `REPROSTIM_AUDIOVIDEO`   | `filename` ends with `_recording-reprostim_audiovideo.mkv`           |
| `UNKNOWN`                | default; anything else (e.g. a future `_events.tsv`/`_physio.tsv` row), or a `ScanRecord` built without an explicit `kind` |

Two convenience properties group these for the checks that matter downstream:
`kind.is_reprostim_media` (true for the three `REPROSTIM_*` values) and `kind.is_nifti`
(true for `NIFTI_GZ`/`NIFTI`).

- **Acquisition rows** (`kind.is_nifti`) go through the normal per-record loop: duration
  computation, video matching, `split-video` invocation.
- **Media rows** (`kind.is_reprostim_media`) are recognized up front and **excluded from the
  main per-acquisition loop** — they have no JSON sidecar / duration / video match of their
  own to compute, so processing them as if they were acquisitions would spuriously warn or
  error. They are only touched via the insert-or-update mechanism below, driven by the
  acquisition row they correspond to.
- **Important:** `_call_split_video` must set `kind` explicitly on the media `ScanRecord` it
  returns, even though nothing appears to read it immediately — `upsert_media_row` appends it
  onto `scans.records` while `_do_inject_reprostim_scans`'s `for sr in scans.records:` loop is still
  running, and Python's list iterator *does* visit items appended during iteration. Without an
  explicit `kind`, the appended record would default to `UNKNOWN`, fail the
  `kind.is_reprostim_media` check on its later revisit, and fall into the unconditional
  acquisition-row reset — wiping the `reprostim_*` values it was just given.
- **`UNKNOWN` rows** currently fall through the acquisition loop unchanged (same as any row
  that isn't recognized as media) — `kind` doesn't yet gate anything for them beyond documenting
  what they are; see Open Questions if this needs to become an explicit skip.

`kind` also drives JSON sidecar path derivation via `_calc_sidecar_json(sr)`, which replaces
the extension of `sr.filename` with `.json` according to `sr.kind`: `.nii.gz` → `.json` for
`NIFTI_GZ`, `.nii` → `.json` for `NIFTI`, and `.mkv` → `.json` for any `REPROSTIM_*` kind (the
same convention as Output B's sidecar next to the injected media file). Returns `None` (with a
warning) for `UNKNOWN`. `parse_scan_metadata` calls this to locate an acquisition row's
`*_bold.json` (etc.); the same helper works unchanged if something later needs to read a
ReproStim media row's own sidecar JSON by its `kind` rather than duplicating the extension logic.

#### Migration from the pre-#276 layout / idempotent re-runs

`bids-inject` is expected to be re-run repeatedly over a dataset — including datasets that
were already (partially) injected by the pre-#276 version of the tool, which wrote real
`reprostim_*` values onto the acquisition row instead of a dedicated media row. Running the
current version once over such a file must fully migrate it, without requiring a separate
migration step:

- **Every acquisition row's `reprostim_*` columns are unconditionally forced to `n/a` on
  every save** — regardless of whether that row was matched by `--match`, successfully
  injected, skipped, or errored this run, and regardless of what stale values (real or `n/a`)
  were already present in the file. This is what clears out leftover values from a pre-#276
  run the moment the file is next rewritten.
- This reset is unconditional specifically because `reprostim_*` is no longer a valid concept
  for an acquisition row; there is no scenario where a `.nii.gz` row should carry a non-`n/a`
  value in these columns under the current design.
- **Existing media rows are only touched when their corresponding acquisition is
  successfully (re-)injected this run.** A media row already present in the file (from a
  prior #276-compliant run) whose acquisition is skipped this run (excluded by `--match`, no
  video match, error, etc.) is left exactly as-is — `bids-inject` never deletes or blanks a
  media row just because the run didn't revisit it.
- When an acquisition *is* successfully (re-)injected, its media row is looked up by
  `filename` (see Insert-or-update below) and **updated in place** with the freshly computed
  `acq_time`/`operator`/`reprostim_*` values, whether or not the row already existed and
  whether or not those values changed from before — this is what keeps a media row for a
  video that "was saved before" (from an earlier run) in sync when re-injected rather than
  duplicated.

#### Media row fields

| Field       | Value                                                                                                                                                                     |
|-------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `filename`  | Relative path of the injected media file (Output A), using the same session-relative convention as other `filename` values in the file (e.g. `func/..._recording-reprostim_audiovideo.mkv`). Only well-defined for `--layout nearby` — see Open Questions. |
| `acq_time`  | The acquisition's own `acq_time` string (as read from the file, *before* `--time-offset`/timezone normalization) minus `reprostim_buffer_before` seconds — i.e. the actual wall-clock start of the sliced clip. Always formatted with microsecond precision (`isoformat(timespec="microseconds")`), regardless of the source string's own precision, so every reprostim media row's `acq_time` has a consistent format. |
| `duration`  | `n/a` — the clip length is in `video_duration` (supersedes issue #281 for media rows). |
| `video_duration` | `SplitResult.buffer_duration` — duration of the injected clip in seconds, **including** both buffers. |
| `video_framecount` | Frames of the injected clip, counted exactly with `bids_properties_from_ffprobe(..., count_frames=True)` (`ffprobe -count_frames`), also in `--metadata-only`; `n/a` when it cannot be determined. |
| `reprostim_isotime_start` | `start_date` + `start_time` of the source video in `videos.tsv`. |
| `operator`  | `reprostim:{__version__}` (the installed `reprostim` package version that performed the slicing), written **only if an `operator` column already exists** in the file. `bids-inject` never introduces a new column that wasn't already present. |
| other extra columns (e.g. `randstr`) | `n/a` — not applicable to a media row.                                                                                                                  |
| `reprostim_*` (other 4 cols) | Real values from `SplitResult`, as in the table above.                                                                                                        |

#### Insert-or-update (idempotency) and sort order

- On each successful injection, `bids-inject` looks for an existing row in the same
  `ScansModel` (media or acquisition — in practice always a media row, since that's the only
  kind carrying this `filename`) whose `filename` equals the media file's relative path.
  - **Found** (re-run over a file that already has this media row) — the row's `acq_time`,
    `operator` (if applicable), and `reprostim_*` columns are updated in place; no duplicate
    row is created.
  - **Not found** — a new `ScanRecord` is appended to the model, tagged as a media row.
- After all rows in the file have been processed, and **before** writing, all records are
  sorted by parsed `acq_time` ascending (stable sort — ties keep their original relative
  order). This keeps media rows interleaved with their related acquisitions in acquisition
  order, per the issue's "sort by `acq_time`" requirement.
- Sorting and insertion both happen in-memory on the `ScansModel`; the file itself is still
  rewritten exactly once per `_do_inject_reprostim_scans` call, same as today.
- Skipped in `--dry-run` mode, same as the rest of Output D.

**Example extended `_scans.tsv`** (from issue #276, reformatted):
```
filename                                                                acq_time                     operator         randstr   reprostim_path                                                            reprostim_offset  reprostim_buffer_before  reprostim_buffer_after
func/sub-qa_ses-20250811_acq-faX10_recording-reprostim_audiovideo.mkv  2025-08-11T09:16:22.485000    reprostim:0.7.36 n/a       Videos/2025/08/2025.08.11-08.12.19.844--2025.08.11-09.44.03.638.mkv      3842.641          3.0                      3.0
func/sub-qa_ses-20250811_acq-faX10_bold.nii.gz                         2025-08-11T09:16:25.485000    n/a              7a3668f9  n/a                                                                        n/a               n/a                      n/a
```

> Since issue #281, the saved file also always has a `duration` column right after
> `acq_time` (see "_scans.tsv Integration" below). It is `n/a` on media rows
> (see `video_duration`), and on acquisition rows it keeps any existing value (`n/a` when there was none).

> **Future (QR-based improvement):** When QR codes are embedded in the source video and
> have already been parsed (stored in `videos.tsv` or alongside the video as JSONL), the
> injection offset and buffer boundaries can be refined using QR timestamps rather than
> relying solely on NTP-based `acq_time`.  Recording `reprostim_offset` in `_scans.tsv`
> makes it possible to resume or validate a subsequent `bids-qr-sync` pass without
> re-scanning the source video from scratch.
>
> **Future (`bids-qr-inject`, issue #275):** once QR codes are decoded from the injected
> media, that follow-on tool will add further columns to this same dedicated media row
> (not to the acquisition row), continuing the pattern established here.

**`scans.json` sidecar:** `src/reprostim/assets/bids/scans.json` provides a default BIDS
data-dictionary sidecar (`LongName`/`Description`/`Units` per BIDS's tabular-file column
metadata schema, the same shape used for `_events.json`) documenting `filename`, `acq_time`,
`duration` (`Units: "s"`, issue #281), and all four `reprostim_*` columns above.

`_do_inject_scans_json(ctx)` (called by `_do_inject_all` as its first step, before any
`_scans.tsv` is touched) keeps `<dataset_home>/scans.json` (`--dataset`/`-d`,
`BiContext.dataset_home`, default `.`) in sync with this default sample:

- **Missing** — `scans.json` doesn't exist under `dataset_home` yet: created verbatim from
  the default sample (`_load_default_scans_json()`, read via `importlib.resources` from
  `assets/bids/scans.json`).
- **Present, complete** — every top-level field from the default sample is already present
  (regardless of value): no-op, file is not rewritten.
- **Present, incomplete** — one or more default fields are missing: only the missing fields
  are appended (`existing.update(missing)`); fields already present — default or custom
  (e.g. a hand-added `operator` entry) — are left untouched, never overwritten.
- **Invalid JSON** — `scans.json` exists but fails to parse: reported as an error
  (`ctx.summary.errors`/`n_errors`, `logger.error`, `out_func("ERROR: ...")`) and left
  untouched — does not raise, does not block the rest of `_do_inject_all`.
- **`--dry-run`** — logs/reports what would change (create vs. which fields would be
  appended) but writes nothing, consistent with Dry-Run Mode below.

### C) QR codes file — BIDS _events-like .tsv

If QR codes were parsed from the video (`--qr` mode is not `none`), the decoded QR records
are written in BIDS-compliant tabular form (columns: `onset`, `duration`, plus QR-derived
fields) and is only produced when QR data is available and successfully parsed.

```
sub-qa/ses-20250814/func/sub-qa_ses-20250814_acq-faX77_recording-reprostim_events.tsv
```

> **Note — suffix naming is under revision.** The `_events` suffix used above is a placeholder.
> The final suffix name has not been decided yet; candidates include:
> `_qrcodes`, `_codes`, `_qr`, `_qrinfo`.
>
> The `_events` suffix should be reserved for a separate, future output containing metadata
> from the **BIRCH device** and its connected subdevice events (triggers, button presses, etc.),
> which is a distinct concept from the QR code log. The QR codes file suffix will be renamed
> once the BIDS naming convention is settled.

---

## CLI Interface

```
reprostim bids-inject [OPTIONS] PATHS...
```

### Arguments

| Argument  | Description                                                                                                                                                                                                                                                             |
|-----------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `PATHS`   | One or more paths to process. Each path can be: a `_scans.tsv` file (processed directly); a session directory (searched for `*_scans.tsv` files); or a dataset/subject root directory (searched recursively when `--recursive` is set). At least one path is required.  |

### Path resolution rules

- **`*_scans.tsv` file** — processed directly.
- **Directory** — searched for `*_scans.tsv` files in its immediate children (non-recursive by
  default). With `--recursive`, all `*_scans.tsv` files found anywhere under the directory are
  collected and processed.
- Multiple paths of any mix of the above are accepted in a single invocation.

### Options

| Option                                          | Type            | Default    | Description                                                                                                                                                                                                                                         |
|-------------------------------------------------|-----------------|------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `-f / --videos PATH`                            | Path            | required   | Path to `videos.tsv` produced by `video-audit`. Video file paths in the TSV are resolved relative to this file's location.                                                                                                                          |
| `-d / --dataset PATH`                           | Path (dir)      | `.`        | Home directory of the BIDS dataset being injected into. Propagated into `BiContext.dataset_home`; `do_main` uses it to create/update `<dataset_home>/scans.json` as its first step (see `scans.json` sidecar note below). `do_main` re-validates it exists and is a directory even when called directly, bypassing the CLI's own `click.Path(exists=True)` check — reports the error via `out_func`/`logger.error` and returns `1`, same as any other `do_main` error (no exception raised). |
| `-r / --recursive`                              | Flag            | False      | When a directory is given in PATHS, recurse into subdirectories to find all `*_scans.tsv` files.                                                                                                                                                    |
| `-b / --buffer-before DURATION`                 | sec or ISO 8601 | `0`        | Extra video before scan onset.                                                                                                                                                                                                                      |
| `-a / --buffer-after DURATION`                  | sec or ISO 8601 | `0`        | Extra video after scan end.                                                                                                                                                                                                                         |
| `-p / --buffer-policy [strict\|flexible]`       | Choice          | `flexible` | Error or trim when buffers exceed video boundaries.                                                                                                                                                                                                 |
| `-t / --time-offset FLOAT`                      | seconds         | `0.0`      | Clock offset to add to `acq_time` values.                                                                                                                                                                                                           |
| `-q / --qr [none\|auto\|embed-existing\|parse]` | Choice          | `none`     | QR code-based timing refinement mode (see QR Modes below).                                                                                                                                                                                          |
| `-l / --layout [nearby\|top-stimuli]`           | Choice          | `nearby`   | Output file placement layout within the BIDS dataset (see Layout Modes below).                                                                                                                                                                      |
| `-z / --reprostim-timezone TIMEZONE`            | String          | `local`    | Timezone of the ReproStim capture machine, applied to naive `videos.tsv` timestamps (see Timezone Handling below).                                                                                                                                  |
| `-Z / --bids-timezone TIMEZONE`                 | String          | `local`    | Timezone assumed for naive BIDS `acq_time` values. When omitted, defaults to the value of `--reprostim-timezone` (see Timezone Handling below).                                                                                                    |
| `-m / --match REGEX`                            | String          | `.*`       | Regular expression matched against the `filename` field of each scan record. Only records whose `filename` matches are processed; all others are skipped. Default `.*` matches every record. Example: `func/` to restrict to functional scans only. |
| `-n / --dry-run`                                | Flag            | False      | Analyse BIDS data and resolve matches but do not call `split-video` or write any output files. Prints what would be done.                                                                                                                           |
| `-w / --overwrite [skip\|force\|always\|error]` | Choice          | `skip`     | Policy for handling existing output files (see Overwrite Mode below). Ignored (silently) when `--metadata-only` is set.                                                                                                                              |
| `-k / --lock [yes\|no]`                         | Choice          | `yes`      | Whether to acquire a file lock (`videos.tsv.lock`) before reading `videos.tsv`. Use `no` for dirty-read mode when the lock is held by another user (see Lock / Dirty-read Mode below).                                                              |
| `-M / --metadata-only`                          | Flag            | False      | Refresh `_scans.tsv`/`scans.json` annotations for **already-generated** media without touching the `.mkv`/sidecar `.json` (see Metadata-Only Mode below). Uppercase `-M` since lowercase `-m` is already `--match`.                                 |
| `-i / --ignore-path PATH_OR_GLOB`               | String (repeatable) | none   | File, directory or `fnmatch` glob to skip, relative to `--dataset` (absolute paths are made relative to it). Ignoring a directory ignores everything under it (see Ignore Paths below). In a YAML config the key is `ignore-paths` (see [cli/config-spec.md](../cli/config-spec.md)). |
| `-v / --verbose`                                | Flag            | False      | Increase verbosity.                                                                                                                                                                                                                                 |

### Example invocations

```shell
# Single _scans.tsv file
reprostim bids-inject \
  --videos sourcedata/reprostim-reproiner/videos.tsv \
  --buffer-before 10 --buffer-after 10 \
  --buffer-policy flexible \
  sourcedata/dbic-QA/sub-qa/ses-20250814/sub-qa_ses-20250814_scans.tsv

# Multiple _scans.tsv files in one run
reprostim bids-inject \
  --videos sourcedata/reprostim-reproiner/videos.tsv \
  sourcedata/dbic-QA/sub-qa/ses-20250814/sub-qa_ses-20250814_scans.tsv \
  sourcedata/dbic-QA/sub-qa/ses-20250901/sub-qa_ses-20250901_scans.tsv

# Session directory (finds all *_scans.tsv in that directory, non-recursive)
reprostim bids-inject \
  --videos sourcedata/reprostim-reproiner/videos.tsv \
  sourcedata/dbic-QA/sub-qa/ses-20250814/

# Entire dataset root, recursive (finds all *_scans.tsv anywhere below)
reprostim bids-inject \
  --videos sourcedata/reprostim-reproiner/videos.tsv \
  --recursive \
  sourcedata/dbic-QA/

# With clock offset correction
reprostim bids-inject \
  --videos /data/reprostim/videos.tsv \
  --time-offset -1.5 \
  sourcedata/dbic-QA/sub-qa/ses-20250814/sub-qa_ses-20250814_scans.tsv

# With QR-based timing refinement using pre-parsed QR data
reprostim bids-inject \
  --videos /data/reprostim/videos.tsv \
  --qr embed-existing \
  sourcedata/dbic-QA/sub-qa/ses-20250814/sub-qa_ses-20250814_scans.tsv

# Both clocks on same US Eastern site — explicit and reproducible
reprostim bids-inject \
  --videos /data/reprostim/videos.tsv \
  --reprostim-timezone America/New_York \
  sourcedata/dbic-QA/sub-qa/ses-20250814/sub-qa_ses-20250814_scans.tsv

# ReproStim in local time, DICOM exporter stores naive timestamps in UTC
reprostim bids-inject \
  --videos /data/reprostim/videos.tsv \
  --reprostim-timezone America/New_York \
  --bids-timezone UTC \
  sourcedata/dbic-QA/sub-qa/ses-20250814/sub-qa_ses-20250814_scans.tsv

# Dry-run: analyse an entire session without writing any files
reprostim bids-inject \
  --videos sourcedata/reprostim-reproiner/videos.tsv \
  --buffer-before 10 --buffer-after 10 \
  --dry-run \
  sourcedata/dbic-QA/sub-qa/ses-20250814/

# Process only functional scans (filename starts with func/)
reprostim bids-inject \
  --videos sourcedata/reprostim-reproiner/videos.tsv \
  --match 'func/.*' \
  sourcedata/dbic-QA/sub-qa/ses-20250814/

# Process only a specific task across a whole dataset (recursive)
reprostim bids-inject \
  --videos sourcedata/reprostim-reproiner/videos.tsv \
  --recursive \
  --match '.*task-rest.*' \
  sourcedata/dbic-QA/

# Dirty-read mode: videos.tsv is locked by another user (e.g. video-audit running as a different user)
reprostim bids-inject \
  --videos /data/reprostim/videos.tsv \
  --lock no \
  sourcedata/dbic-QA/sub-qa/ses-20250814/

# Re-run safely: skip scans whose output already exists (default behaviour)
reprostim bids-inject \
  --videos /data/reprostim/videos.tsv \
  --overwrite skip \
  sourcedata/dbic-QA/sub-qa/ses-20250814/

# Force re-injection even if output already exists (removes existing file/symlink first)
reprostim bids-inject \
  --videos /data/reprostim/videos.tsv \
  --overwrite force \
  sourcedata/dbic-QA/sub-qa/ses-20250814/

# Strict mode: treat existing outputs as errors (useful for CI/QA pipelines)
reprostim bids-inject \
  --videos /data/reprostim/videos.tsv \
  --overwrite error \
  sourcedata/dbic-QA/sub-qa/ses-20250814/

# Metadata-only: refresh _scans.tsv/scans.json for already-injected media
# without touching any .mkv/sidecar .json (see Metadata-Only Mode below).
# Errors on any scan whose media file doesn't already exist.
reprostim bids-inject \
  --videos /data/reprostim/videos.tsv \
  --metadata-only \
  sourcedata/dbic-QA/sub-qa/ses-20250814/

# Skip broken sessions and all resting-state scans (repeatable, globs allowed)
reprostim bids-inject \
  --videos /data/reprostim/videos.tsv \
  --dataset sourcedata/dbic-QA --recursive \
  --ignore-path sub-qa/ses-20240325 --ignore-path '*/func/*_task-rest_*' \
  sourcedata/dbic-QA
```

---

## Dry-Run Mode

`--dry-run`'s short flag is `-n` (not `-d`), matching the `rsync`/`make` "no-op" convention —
`-d` is used for the `--dataset` option instead (BIDS dataset root, default `.`, home of
`scans.json`), which is used more frequently and deserves the more obvious mnemonic letter.

When `--dry-run` is set, `bids-inject` performs all analysis steps — loading `videos.tsv`,
discovering `*_scans.tsv` files, resolving scan durations, matching videos, determining output
paths and media suffixes — but **skips the actual `split-video` call and writes no files**.

For each scan that would be processed, a summary line is printed to stdout instead, e.g.:

```
[DRY-RUN] sub-qa/ses-20250814/func/sub-qa_ses-20250814_acq-faX77_bold.nii.gz
          video  : /data/reprostim/2025.08.14.15.10.00.000_....mkv
          output : sub-qa/ses-20250814/func/sub-qa_ses-20250814_acq-faX77_recording-reprostim_audiovideo.mkv
          onset  : 2025-08-14T19:19:53.397500+00:00  duration: 6.0 s
          buffers: before=10 s  after=10 s  policy=flexible
[DRY-RUN] SKIP   sub-qa/ses-20250814/func/sub-qa_ses-20250814_task-rest_acq-p2_bold.nii.gz — no matching video
```

The final summary line (`N injected, M skipped, K errors`) is printed as normal but prefixed
with `[DRY-RUN]`. Exit code behaviour is the same as a live run: 0 if no errors were
encountered during analysis, non-zero otherwise.

`--dry-run` is compatible with all other options, including `--qr` modes (QR data is read and
parsed as normal; only the write step is suppressed).

---

## Overwrite Mode

The `--overwrite / -w` option controls what `bids-inject` does when the output `.mkv` file for
a scan already exists on disk. This is common when re-running `bids-inject` on a dataset where
some or all injections were completed in a previous run, and especially relevant when the BIDS
dataset is managed by **DataLad / git-annex**, where annexed files are stored as read-only
symlinks.

| Mode     | Behaviour                                                                                                                                                        |
|----------|------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `skip`   | If the output file or symlink already exists, log an info message, count as skipped, and move on. **(default)**                                                 |
| `force`  | If the output file or symlink exists, remove it first (`os.remove` unlinks the symlink without touching the annex object), then run `split-video` as normal.    |
| `always` | No existence check — run `split-video` (and ffmpeg `-y`) as-is. Overwrites regular files fine; fails with "Permission denied" on read-only git-annex symlinks. This is the pre-feature behavior. |
| `error`  | If the output file or symlink exists, log an error, count as an error, and skip the scan. Useful for strict CI/QA pipelines.                                    |

Default is `skip`, which makes repeated runs idempotent and safe.

### git-annex / DataLad interaction

When a BIDS dataset is managed by DataLad, injected `.mkv` files are added to git-annex as
read-only symlinks, e.g.:

```
func/sub-qa_ses-20250814_task-rest_recording-reprostim_audiovideo.mkv
  -> ../../../.git/annex/objects/.../SHA256E-s....mkv   (-r--r--r--)
```

The annex object itself is read-only, so `ffmpeg -y` cannot overwrite it and produces a
misleading "Permission denied" error. The correct remedies are:

- **`--overwrite skip`** (default): do not attempt to write; existing content is preserved.
- **`--overwrite force`**: `os.remove()` unlinks the symlink (annex object is untouched),
  then `split-video` writes a fresh regular file. Re-annex with `datalad save` if needed.

**Curation hook warning (issue #287).** `bids-inject` (and `bids-qr-inject`) never set git-annex
metadata themselves. In a git-annex dataset (not with `--dry-run`) they only warn once when the
`videos-curation` hook is not installed, i.e. `.git/hooks/pre-commit-annex` has no
`# BEGIN/END REPROSTIM-VIDEOS-CURATION` lines, and the warning names the
`reprostim setup-annex-hooks -d <dataset>` command. The exit code is not affected. See
[annex-hooks-spec.md](annex-hooks-spec.md).

---

## Metadata-Only Mode

Corresponds to GitHub issue: https://github.com/ReproNim/reprostim/issues/276 (follow-up)

### Motivation

`--metadata-only` refreshes the `_scans.tsv` dedicated media row (Output D) and `scans.json`
(Output E) for acquisitions whose media (Output A `.mkv` / Output B sidecar `.json`) was
**already generated by a previous real run** — without re-encoding the `.mkv` or rewriting the
sidecar. Typical use: a format/schema change to the `reprostim_*` columns or the media row's
`acq_time` computation (e.g. the precision change made to `_calc_media_acq_time`) needs to be
propagated across an already-injected dataset, without the cost — encode time, and additional
git-annex objects/commits — of regenerating every media file.

This is **not** a way to pre-provision rows ahead of media generation. It only ever refreshes
annotations for media that demonstrably already exists on disk; see Error Handling below.

### Behaviour

For each acquisition `_call_split_video` would normally handle:

1. Resolve `output_path` exactly as in a normal run (same `_calc_bids_output_stem`,
   `_calc_media_suffix`, `--layout` logic — unchanged).
2. **`--overwrite` is bypassed entirely** — its skip/force/error/always modes govern whether to
   *write* the output file, which never happens in this mode, so they don't apply. `os.makedirs`
   for the output directory is also skipped (nothing is written into it), as is the
   `bids_properties_from_ffprobe(input_path, ...)` call that normally populates codec fields for
   the sidecar JSON — nothing in this mode consumes that dict, since no sidecar gets written.
3. Check whether `output_path` (the `.mkv`) exists on disk:
   - **Missing** — error (see Error Handling below).
   - **Present** — call `split_video_main(..., phantom_mode=True, sidecar_json=None)` (see
     [split-spec.md § Phantom Mode](../video/split-spec.md#phantom-mode-phantom_mode-implemented))
     to get a `SplitResult` computed the same way a real run would (buffer/offset math from
     `videos.tsv`-sourced `SplitData`, full `--buffer-policy` validation), but without touching
     ffmpeg or the filesystem. Build the dedicated media `ScanRecord` from it exactly as the real
     path does, and `upsert_media_row` into `_scans.tsv` as today (update in place, or insert if
     this is the first time the row is being backfilled for an already-real file).

The existence check applies **only** to the ReproStim media file — the one `split-video`/
`SplitResult` produces (`ScanRecordKind.REPROSTIM_*`). It has nothing to do with the NIfTI
acquisition file, which must already exist for `bids-inject` to have reached this point at all.

`--metadata-only` fully respects `--match`, `--dry-run` (still skips all writes when combined),
and the existing unconditional acquisition-row `reprostim_*` → `n/a` reset and `scans.json` sync
— none of that logic changes.

### Error Handling

If `output_path` does not exist, the scan is treated as an error (not a skip): logged, appended
to `ctx.summary.errors`, `ctx.summary.n_errors` incremented, processing continues with the next
record, and the overall run exits non-zero — the same bookkeeping pattern as the ambiguous-match
case. Rationale: `--metadata-only` only refreshes metadata for media that already exists; a
missing file means either the acquisition was never actually injected, or its media was lost —
both are conditions the user needs to know about, not something to quietly work around.

### Known limitation — no drift protection

`--metadata-only` recomputes `reprostim_buffer_before`/`reprostim_buffer_after`/
`reprostim_offset`/the media row's `acq_time` **fresh**, from *this invocation's*
`--buffer-before`/`--buffer-after`/`--time-offset`/timezone arguments — not from whatever was
actually baked into the file when it was really generated. A pure format/schema change (only the
*representation* of the same underlying seconds values changes) is safe. But if this run is
given different buffer/offset/timezone arguments than the original real run used, the refreshed
`_scans.tsv` row will silently describe a clip that no longer matches the real file on disk —
there is no cross-check against the existing sidecar JSON's stored values.

> **NOTE:** this is a deliberate scope decision, not an oversight — cross-validating recomputed
> values against the existing sidecar JSON (and deciding what to do on a mismatch: warn? error?)
> is a real feature but adds meaningful complexity for a first version. Deferred; revisit if
> drift turns out to be a practical problem.

---

## Ignore Paths

`-i / --ignore-path` (repeatable) excludes parts of the dataset from processing, e.g.
sessions known to be broken (missing media for `--metadata-only`, ambiguous multi-video
matches) that would otherwise only produce errors on every run.

### Matching rules

Implemented by `_is_ignored_path(ctx, path)`; patterns are held in `BiContext.ignore_paths`.

1. Both the tested path and `ctx.dataset_home` are made absolute; the path is then made
   relative to `dataset_home` and normalized to POSIX separators. A path equal to, or
   outside of, `dataset_home` is never ignored.
2. Each pattern is made relative the same way: absolute patterns via `relpath` to
   `dataset_home`; `normpath` drops a leading `./` and trailing `/`.
3. The path is ignored if `fnmatch.fnmatchcase(rel, pat)` or
   `fnmatch.fnmatchcase(rel, pat + "/*")`. `fnmatch` `*` also matches `/`, so the second
   form covers everything below a matched directory.

Examples (relative to dataset home): `sub-01` ignores the whole subject; `sub-01/ses-01`
one session; `*/func/*_task-rest_*` matches rest scans in any subject.

### Where it is applied

`_is_ignored_path` is checked at three levels, each logging `Ignoring ...` and skipping:

- directory traversal (`_do_inject_scans_dir`) — the directory is not descended into;
- `_do_inject_scans` — the whole `*_scans.tsv` file is skipped;
- per acquisition row — the row `filename` resolved against the `_scans.tsv` directory.
  Ignored rows are skipped *before* the `reprostim_*` migration reset, so they stay untouched.

Ignored items are not counted as processed, skipped or errors in the summary.

---

## Lock / Dirty-read Mode

### Background

`videos.tsv` is a shared file that may be written by a concurrently-running `video-audit`
process (potentially as a different OS user). `video-audit` protects writes with a
`filelock`-based advisory lock stored in `videos.tsv.lock`.  By default `bids-inject`
also acquires this same lock before reading `videos.tsv`, ensuring it sees a consistent
snapshot.

However, when the lock file is **owned by a different OS user**, the lock acquisition
attempt will fail after its timeout and `bids-inject` will abort with an error — even
though a plain read of the file would succeed.  The `--lock no` flag addresses this by
skipping lock acquisition entirely (dirty-read mode).

### Behaviour

| `--lock` | Lock acquired? | Behaviour                                                                                                           |
|----------|----------------|---------------------------------------------------------------------------------------------------------------------|
| `yes`    | yes (default)  | Acquires `videos.tsv.lock` before each cold load of `videos.tsv`. Errors out on `Timeout` (lock held > 5 s).       |
| `no`     | no             | Reads `videos.tsv` directly without touching the lock file. Safe for read-only use when the lock is foreign-owned. |

### When to use `--lock no`

- The `video-audit` process is running as a different Unix user and holds `videos.tsv.lock`.
- You want a best-effort / "good enough" snapshot of `videos.tsv` and can tolerate a slightly
  stale or partially-written view (dirty read).
- The dataset is read-only to you and you have no ability to clear a stale lock file.

### Caveats

- A dirty read may observe a partially-written `videos.tsv` if `video-audit` is mid-write.
  In practice this risks a truncated last row or a transiently inconsistent record; subsequent
  `bids-inject` runs will see the final consistent state.
- `--lock no` does **not** disable the in-process cache (`cached=True`); within a single
  `bids-inject` invocation the TSV is still loaded only once per unique path.
- Combine with `--dry-run` for a fully non-destructive inspection that neither locks nor
  writes anything.

### Implementation notes

- `BiContext` gains a `lock: bool = True` field.
- `find_video_audit_by_timerange` and `_get_tsv_records` gain a `use_lock: bool = True`
  parameter; when `False`, `_get_tsv_records` calls `_load_tsv` directly, bypassing the
  `FileLock` context manager.
- The call chain: `do_main` → `BiContext.lock` → `_do_inject_reprostim_scans` →
  `find_video_audit_by_timerange(use_lock=ctx.lock)` → `_get_tsv_records(use_lock=use_lock)`.

---

## QR Modes

The `--qr` option controls whether and how QR code data is used to refine timing alignment
beyond NTP-based synchronization (related to the future `bids-qr-sync` tool, issue #14):

| Mode             | Description                                                                                                               |
|------------------|---------------------------------------------------------------------------------------------------------------------------|
| `none`           | No QR processing. Timing is based solely on `acq_time` from `_scans.tsv` and `--time-offset`. Default.                    |
| `auto`           | Automatically detect and use QR data if available (parsed JSONL alongside video); fall back to NTP timing if not present. |
| `embed-existing` | Use pre-existing parsed QR JSONL files (produced by `qr-parse`) to refine timing. Error if JSONL not found.               |
| `parse`          | Run `qr-parse` on-the-fly against the source video to extract QR codes, then use results to refine timing.                |

QR-based refinement corrects for DICOM `AcquisitionTime` jitter (see issue #109) and
anonymization-induced time shifts by anchoring the video timeline to QR code timestamps
embedded during stimulus presentation.

---

## Layout Modes

The `--layout` option controls where the output `.mkv` and sidecar `.json` files are placed
relative to the BIDS dataset:

| Mode          | Description                                                                                                                                                                               |
|---------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `nearby`      | Output files are placed next to the corresponding NIfTI/sidecar in the same BIDS datatype folder (e.g. `sub-01/func/sub-01_task-rest_bold.mkv`). Default.                                |
| `top-stimuli` | Output files are placed under a top-level `stimuli/` directory in the BIDS root, mirroring the subject/session/datatype hierarchy (e.g. `stimuli/sub-01/func/sub-01_task-rest_bold.mkv`). |

---

## Timezone Handling

### Background

All timestamps in the ReproStim/BIDS pipeline are stored as **naive datetimes** — ISO 8601
strings with no UTC offset or timezone designator attached. "Naive" here means the Python
`datetime` object has no `tzinfo`. The convention throughout this codebase is that every
function parameter and return value is a naive datetime (no `tzinfo`), even when logically
representing UTC.

There are two independent naive-datetime domains in the pipeline:

- **ReproStim timestamps** — `start_date`/`start_time`, `end_date`/`end_time` in `videos.tsv`.
  Reflect the wall-clock time of the capture machine (e.g. US Eastern for Dartmouth).
- **BIDS `acq_time` timestamps** — `acq_time` column in `_scans.tsv`. Produced by the DICOM
  exporter; may use a different clock/timezone from the capture machine (e.g. UTC for some PACS
  systems, local site time for others).

Without explicit timezone declarations for both domains, matching will be misaligned by the UTC
offset between them (e.g. 4–5 hours if one is US Eastern and the other UTC), causing all
video-to-scan matching to fail silently or produce wrong clips.

### Two Timezone Options

`bids-inject` uses two independent timezone options:

| Option                         | Default | Applies to                                                   |
|--------------------------------|---------|--------------------------------------------------------------|
| `-z / --reprostim-timezone`    | `local` | Naive timestamps in `videos.tsv` (`start_*` / `end_*`)      |
| `-Z / --bids-timezone`         | same as `--reprostim-timezone` | Naive `acq_time` values in `_scans.tsv` |

Accepted values for both options:

| Value                | Meaning                                                                                                            |
|----------------------|--------------------------------------------------------------------------------------------------------------------|
| `local` *(default)*  | OS system timezone of the machine running `bids-inject` (`dateutil.tz.tzlocal()`). Appropriate when both clocks agree with the local machine. |
| IANA timezone name   | Any IANA tz database name: `America/New_York`, `America/Chicago`, `UTC`, `Europe/London`, etc.                    |

> **Recommendation**: specify explicit IANA names in scripts and workflows for reproducibility,
> even when `local` would produce the same result.

### Normalization Algorithm

```
tz_rs   = dt_resolve_tz(--reprostim-timezone)   # tzinfo for ReproStim domain
tz_bids = dt_resolve_tz(--bids-timezone)         # tzinfo for BIDS domain

For each ReproStim timestamp t_rs (naive from videos.tsv):
    t_rs_utc = dt_reprostim_to_utc(t_rs, tz_rs)   # attach tz_rs → convert to UTC → strip tzinfo

For each BIDS acq_time t_bids (naive from _scans.tsv):
    t_bids_utc = dt_bids_to_utc(t_bids, tz_bids)  # attach tz_bids → convert to UTC → strip tzinfo

Match: find video where t_rs_utc(start) ≤ t_bids_utc < t_rs_utc(end)
```

All internal comparisons are performed in UTC (as naive UTC datetimes). The `--time-offset`
correction is applied **after** timezone normalization, directly to `t_bids_utc`.

### Datetime Conversion API

The timezone conversion logic lives in `src/reprostim/bids/dt.py` and is exposed as a
small set of pure functions. Every function accepts and returns **naive datetimes** (no
`tzinfo`), with the timezone conveyed as an explicit `tzinfo` argument.

#### `dt_resolve_tz(name: str) -> tzinfo`

Resolve a timezone name string to a `tzinfo` object.

- `"local"` → `dateutil.tz.tzlocal()`
- Any IANA name (e.g. `"America/New_York"`, `"UTC"`) → `dateutil.tz.gettz(name)` (raises
  `ValueError` if unrecognised)

#### `dt_parse_bids(s: str) -> datetime`

Parse a BIDS `acq_time` string to a naive `datetime`.

- Input: ISO 8601 string, e.g. `"2025-08-14T15:06:09.742500"`
- Output: naive `datetime` (no `tzinfo`)
- Raises `ValueError` for unparseable input

#### `dt_reprostim_to_utc(dt: datetime, tz: tzinfo) -> datetime`

Convert a naive ReproStim datetime to a naive UTC datetime.

```
attach tz → convert to UTC → strip tzinfo → return naive UTC datetime
```

#### `dt_bids_to_utc(dt: datetime, tz: tzinfo) -> datetime`

Convert a naive BIDS datetime to a naive UTC datetime.

```
attach tz → convert to UTC → strip tzinfo → return naive UTC datetime
```

#### `dt_utc_to_reprostim(dt: datetime, tz: tzinfo) -> datetime`

Convert a naive UTC datetime back to a naive ReproStim-domain datetime.

```
attach UTC tzinfo → convert to tz → strip tzinfo → return naive datetime in tz
```

#### `dt_utc_to_bids(dt: datetime, tz: tzinfo) -> datetime`

Convert a naive UTC datetime back to a naive BIDS-domain datetime.

```
attach UTC tzinfo → convert to tz → strip tzinfo → return naive datetime in tz
```

#### `dt_reprostim_to_bids(dt: datetime, rs_tz: tzinfo, bids_tz: tzinfo) -> datetime`

Direct conversion from naive ReproStim datetime to naive BIDS datetime. Internally routes
through UTC:

```
dt_utc_to_bids(dt_reprostim_to_utc(dt, rs_tz), bids_tz)
```

#### `dt_bids_to_reprostim(dt: datetime, bids_tz: tzinfo, rs_tz: tzinfo) -> datetime`

Direct conversion from naive BIDS datetime to naive ReproStim datetime. Internally routes
through UTC:

```
dt_utc_to_reprostim(dt_bids_to_utc(dt, bids_tz), rs_tz)
```

#### `dt_convert(dt: datetime, tz_from: tzinfo, tz_to: tzinfo) -> datetime`

Generic naive-datetime converter between any two timezone contexts. The foundation that all
higher-level helpers delegate to:

```
attach tz_from → convert to tz_to → strip tzinfo → return naive datetime in tz_to
```

All of the domain-specific helpers (`dt_reprostim_to_utc`, `dt_bids_to_utc`, etc.) are thin
wrappers around `dt_convert`.

### Common Scenarios

| Scenario                                                                   | Recommended invocation                                                                       |
|----------------------------------------------------------------------------|----------------------------------------------------------------------------------------------|
| ReproStim + BIDS on same site, both naive (typical)                        | *(omit both options, default `local` applies to both)*                                       |
| Explicit reproducible script for US Eastern site, same clock for both      | `--reprostim-timezone America/New_York`                                                      |
| ReproStim in local US Eastern, DICOM exporter stores naive timestamps in UTC | `--reprostim-timezone America/New_York --bids-timezone UTC`                                |
| ReproStim machine clock set to UTC, BIDS also in UTC                       | `--reprostim-timezone UTC`                                                                   |
| Processing data from another site (different TZ than local machine)        | `--reprostim-timezone America/Chicago --bids-timezone America/Chicago` (or site TZ)         |

---

## Algorithm / Data Flow

```
1. Load videos.tsv (from --videos)
   └─ Build index: (date, time_range) → video file path
      (paths resolved relative to videos.tsv location)
      Resolve --reprostim-timezone → tz_rs  (tzlocal() for "local", or IANA lookup)
      Resolve --bids-timezone      → tz_bids (defaults to tz_rs if omitted)
      Apply dt_reprostim_to_utc(t, tz_rs) to all naive start/end timestamps

2. For each subject/session in BIDS_ROOT:
   a. Load <sub>/<ses>/*_scans.tsv
      └─ Classify each row as media row (filename matches
         `_recording-reprostim_(video|audio|audiovideo)\.mkv$`) or acquisition row.
         Media rows are set aside (not looped over below); they are only touched via
         the insert-or-update step (vii) below, keyed by filename.
   b. For each ACQUISITION scan row:
      i.  Parse acq_time → normalize to UTC (see Timezone Handling):
            dt_bids_to_utc(dt_parse_bids(acq_time), tz_bids)
          Apply --time-offset (seconds) to UTC-normalized acq_time
      ii. Determine scan duration:
            - From _scans.tsv `duration` column, when present (issue #281)
            - From *_bold.json → FrameAcquisitionDuration
            - OR compute from AcquisitionTime array length × TR
            - OR from RepetitionTime × NumberOfVolumes
            - Fallback: error / warn and skip
      iii. Resolve matching video from videos.tsv index
            - Must overlap [start, start+duration]
            - If multiple matches: error (multi-video case not supported yet)
            - If no match: warn and skip
      iv.  (If --qr != none) Refine timing using QR data:
            - auto: use JSONL if present, else skip refinement
            - embed-existing: load JSONL; error if missing
            - parse: invoke qr-parse on source video, then load results
            - Apply QR-derived offset to start/duration
      v.   Determine output path (per --layout):
              nearby:       <bids_root>/<sub>[/<ses>]/<datatype>/<bids_basename>.mkv
              top-stimuli:  <bids_root>/stimuli/<sub>[/<ses>]/<datatype>/<bids_basename>.mkv
      vi.  Call split-video (skipped when --dry-run; print planned action instead):
              TODO: use -spec and templated output path if any for batch processing
                    also use direct invocation of split-video API instead of CLI for
                    better error handling
              split-video \
                --start <acq_time+offset> --duration <scan_duration> \
                --buffer-before <N> --buffer-after <N> \
                --buffer-policy <policy> \
                --sidecar-json \
                --input <video_path> --output <output_mkv>
      vii. On success, upsert the dedicated media row in the in-memory ScansModel
           (insert if no row with matching `filename` exists, else update in place)
              — see Output D / "Insert-or-update (idempotency) and sort order".
           An acquisition row that is skipped/errored this iteration, or one whose
           corresponding video was already injected in a prior run and isn't
           re-matched this time, leaves any pre-existing media row untouched.
   c. Regardless of outcome (matched, skipped, or errored), force this acquisition
      row's `reprostim_*` columns to `n/a` — see Output D / "Migration from the
      pre-#276 layout". This runs for every acquisition row, including ones excluded
      by `--match` (they were still loaded and will still be rewritten), but NOT rows matching
      `--ignore-path`, which are skipped before this step, guaranteeing
      a single run fully migrates a file previously annotated by the pre-#276 tool.
   d. After all rows in the file are processed: sort ScansModel records by parsed
      `acq_time` ascending (stable), then write the file once (skipped in --dry-run,
      and skipped when the serialized content equals the file's original content).

3. Report summary: N injected, M skipped, K errors
```

---

## ScanMetadata Model

`ScanMetadata` holds fields extracted from the BIDS JSON sidecar (`*_bold.json` etc.).
Fields promoted to typed attributes (excluded from `extra`):

| Field                    | Type              | Description                                              |
|--------------------------|-------------------|----------------------------------------------------------|
| `TaskName`               | `str \| None`     | Task name from the BIDS sidecar (e.g. `"rest"`)          |
| `FrameAcquisitionDuration` | `float \| None` | Frame acquisition duration in ms (DICOM tag)             |
| `AcquisitionTime`        | `list[str] \| None` | Per-volume acquisition times (from `time.samples`)     |
| `RepetitionTime`         | `float \| None`   | TR in seconds                                            |
| `NumberOfVolumes`        | `int \| None`     | Number of volumes (from NIfTI header or JSON sidecar)    |

All other keys are stored verbatim in `extra`.

---

## Duration Computation

Priority order for determining scan duration (`calc_scan_duration_sec`):

1. `duration` column from `_scans.tsv` (seconds) when present and not empty/`n/a` —
   the value from the scans file itself always wins over values computed from the sidecar
   (issue #281)
2. ??? TODO: Check `FrameAcquisitionDuration` (ms → seconds) — *most reliable*
3. `AcquisitionTime` array → `last_time - first_time + TR`.  The acq_duration of video is
pretty much from that AcquisitionTime array ([-1] - [0]) + ([1] - [0])
4. `RepetitionTime` (s) × `NumberOfVolumes`
5. ?? TODO: think about manual override via future `--duration` option

Anatomical scans not used to split videos at this moment, only functional scans.

### Manual Inspection

Functional scan metadata can be checked manually using `nib-ls`:

```shell
nib-ls sub-qa_ses-20250814_acq-faX77_bold.nii.gz
```

Example output:
```
int16 [ 80,  80,  30,   3] 3.00x3.00x3.99x2.00   sform
```

The fields are: `dtype [X, Y, Z, N_volumes] vx_size_x x vx_size_y x vx_size_z x TR_sec`.
In this example: 3 volumes × TR 2.00 s = **6.0 s** total scan duration.

---

## _scans.tsv Integration

The BIDS `_scans.tsv` file lists all acquisitions for a given subject/session. Example:

```shell
cat sub-qa_ses-20250814_scans.tsv
```
```
filename                                                                        acq_time                    operator    randstr
func/sub-qa_ses-20250814_task-rest_acq-p2_bold__dup-01.nii.gz                  2025-08-14T15:06:09.742500  n/a         77b0dbb6
func/sub-qa_ses-20250814_task-rest_acq-p2Xs4X35mm_bold.nii.gz                  2025-08-14T15:13:03.985000  n/a         47dccded
func/sub-qa_ses-20250814_acq-faX77_bold.nii.gz                                 2025-08-14T15:19:53.397500  n/a         6b371aad
func/sub-qa_ses-20250814_task-rest_acq-p2_bold.nii.gz                          2025-08-14T15:25:30.500000  n/a         8a68d233
```

The columns used by `bids-inject`:

| Column       | Usage                                                                                                                                                                                     |
|--------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `filename`   | Relative path to the NIfTI file within the subject/session directory. Used to derive the output `.mkv` basename and locate the corresponding DICOM JSON sidecar for duration computation. |
| `acq_time`   | ISO 8601 datetime of scan acquisition start. Combined with `--time-offset`, this is matched against the `start_time`/`end_time` range in `videos.tsv` to find the covering video file.    |
| `duration`   | Optional (issue #281). Scan duration in seconds, parsed as `float` into `ScanRecord.duration` (missing, empty or `n/a` → `None`). When set, it is used instead of the sidecar-derived duration (see Duration Computation). |

Other columns (`operator`, `randstr`, etc.) are ignored on read.

After processing all scan records, `bids-inject` calls `save_scans_model` to rewrite the
`_scans.tsv` file with `reprostim_*` annotation columns appended (see Output D above), and
with a dedicated row inserted/updated per successful injection, sorted by `acq_time`.
Write-back is skipped in `--dry-run` mode.  The basic columns are listed in the `BASIC_COLS`
constant (`filename`, `acq_time`, `duration`), which both parsing and saving use.
`save_scans_model` writes the `BASIC_COLS` first, then the existing `ScanRecord.extra` keys
(in their original column order), then any `REPROSTIM_COLS` not already present.
It uses `csv.DictWriter` with `extrasaction="ignore"` and Unix line endings (`\n`).
The `duration` column is therefore always written, `n/a` where the value is unknown.

**Skip unchanged writes:** `parse_scans_model` keeps the raw file content in
`ScansModel.orig_content` (`repr=False`). `save_scans_model` builds the new content in
memory first and compares it with `orig_content`; if they are identical, the file is not
touched at all. This matters because a rewrite of an annexed `_scans.tsv` replaces its
git-annex symlink with a regular file. After each actual write, `orig_content` is set to the
new content, so saving the same model twice writes only once. A `ScansModel` built directly
(`orig_content=None`) is always written.

**Filtering rules** — a scan row is processed only if both conditions are met:

1. `filename` starts with `func/` — only functional scans are considered; anatomical and other
   datatypes are skipped.
2. The corresponding NIfTI file has **2 or more volumes** (4th dimension ≥ 2, as reported by
   `nib-ls` or the JSON sidecar). Single-volume acquisitions are skipped.

---

## videos.tsv Integration

Columns used by `bids-inject`:

| Column                     | Usage                                                            |
|----------------------------|------------------------------------------------------------------|
| `path`                     | Path to `.mkv` file (resolved relative to `videos.tsv` location) |
| `present`                  | Must be `True`; skip if `False`                                  |
| `complete`                 | Prefer `True`; warn if `False`                                   |
| `start_date`, `start_time` | Combined → video start datetime                                  |
| `end_date`, `end_time`     | Combined → video end datetime                                    |
| `duration`                 | Total duration in seconds (sanity check)                         |

---

## File / Module Structure

| File                                     | Purpose                                                     |
|------------------------------------------|-------------------------------------------------------------|
| `src/reprostim/cli/cmd_bids_inject.py`   | Click command definition (`bids-inject`)                    |
| `src/reprostim/bids/inject.py`           | Core logic: video matching, slicing, orchestration          |
| `src/reprostim/bids/scans.py`            | `_scans.tsv` model, parse/save, duration resolution         |
| `src/reprostim/bids/dt.py`               | Datetime / timezone conversion helpers (`dt_*`)             |

Registered in `src/reprostim/cli/entrypoint.py` alongside other commands. `inject.py` lives under
`src/reprostim/bids/` alongside `sidecar_inject.py`/`media.py` (see
[media-spec.md](media-spec.md)) — moved there from `qr/` as part of the ongoing package
reorganization.

---

## Annexed-file Access (datalad-fuse)

When a BIDS dataset is managed by DataLad/git-annex, text sidecar files
(`*_scans.tsv`, `*_bold.json`, etc.) may be annexed rather than stored as
plain git-tracked content.  `bids-inject` supports reading these files
without a local fetch via the optional `datalad-fuse` package.

### `DATALAD_FUSE_AVAILABLE` (module-level bool in `bids/scans.py`)

Set once at import time:

```python
try:
    from datalad_fuse.fsspec import FsspecAdapter
    DATALAD_FUSE_AVAILABLE = True
except ImportError:
    DATALAD_FUSE_AVAILABLE = False
    FsspecAdapter = None
```

A `logger.debug` message is emitted immediately to indicate availability.

### `open_dataset_file(path, encoding, newline)` (context manager)

A read-only context manager used wherever `bids-inject` opens a text file
for reading (`parse_scans_model` for the TSV, `parse_scan_metadata` for the
JSON sidecar).

**Behaviour:**

1. If `DATALAD_FUSE_AVAILABLE` is `True`, attempt to open via `FsspecAdapter`.
   On success, wrap the raw binary stream in `io.TextIOWrapper` and yield it.
2. If `FsspecAdapter` setup or `adapter.open()` raises **any** exception
   (including non-DataLad datasets, missing annex remotes, etc.), close the
   raw stream if it was opened, log a debug message, and fall through to step 3.
3. Open the file with plain `open(path, encoding=encoding, newline=newline)`.

**Why separate setup from yield:**
Catching exceptions *around* the `yield` would swallow caller exceptions and
risk double-yielding.  Setup errors are caught before the `yield`; once the
file object is yielded, any exception from the caller's `with`-block propagates
normally.

**Write path:** `save_scans_model` always rewrites `_scans.tsv` in full on every non-dry-run
invocation, so before opening it removes any existing file/symlink first
(`os.path.lexists(model.path)` → `os.remove(model.path)`), then writes a fresh regular file
with plain `open()`. This mirrors the `--overwrite force` remedy from the git-annex / DataLad
interaction above: `_scans.tsv` is not guaranteed to be un-annexed — a DataLad dataset can annex
any file by `.gitattributes` policy, including small text files, not only large binaries — so
without this step a plain `open(path, "w")` would raise `PermissionError` on a read-only
git-annex symlink. (An earlier version of this spec incorrectly assumed `_scans.tsv` is always
git-tracked plain text and never needs this handling.)

---

## Dependencies / Related Components

| Component       | Relationship                                               |
|-----------------|------------------------------------------------------------|
| `split-video`   | Called by `bids-inject` to do actual video slicing; called with `phantom_mode=True` for `--metadata-only` (see [split-spec.md § Phantom Mode](../video/split-spec.md#phantom-mode-phantom_mode-implemented)) |
| `video-audit`   | Produces `videos.tsv` consumed by `bids-inject`            |
| `qr-parse`      | Invoked by `bids-inject` when `--qr parse` mode is used    |
| `datalad-fuse`  | Optional; enables reading annexed sidecar files remotely (issue #229) |
| Issue #13       | Clock synchronization / offset tracking (`--time-offset`)  |
| Issue #83       | Metadata JSON logging spec (sidecar schema)                |
| Issue #109      | DICOM `AcquisitionTime` jitter documentation               |
| BEP044/BEP047   | BIDS Enhancement Proposals for stimuli and behavioral data |

---

## Error Handling

| Condition                               | Behavior                                                                                  |
|-----------------------------------------|-------------------------------------------------------------------------------------------|
| No matching video for a scan            | Warn and skip                                                                             |
| Multiple overlapping videos             | Error and skip that scan                                                                  |
| Incomplete/truncated video              | Warn; attempt if `--buffer-policy flexible`                                               |
| Cannot determine scan duration          | Error and skip                                                                            |
| `--qr embed-existing` and JSONL missing | Error and skip that scan                                                                  |
| `videos.tsv` not found                  | Fatal error                                                                               |
| `_scans.tsv` not found                  | Warn and skip subject/session                                                             |
| Output file already exists              | Controlled by `--overwrite`: skip (default), force remove, always run, or error and skip |
| Path matches `--ignore-path`             | Info log and skip silently (not counted in summary)                                       |
| `--metadata-only` and media file missing | Error and skip that scan (see Metadata-Only Mode)                                       |

---

## Open Questions / TODOs

1. **Multi-video case**: If a scan spans two capture files, currently errors. Future: join/concat, think about data loss/integrity.
2. **`bids-qr-sync` integration**: Future tool to refine timing via QR codes; `--qr` modes lay the groundwork.
3. **Anonymized datasets**: `--time-offset` addresses shifted DICOM times but calibration is manual.
4. **BIDS column naming**: Confirm sidecar buffer field names against BEP044/BEP047.
5. **DataLad integration**: Consider auto-adding output `.mkv` files to BIDS DataLad dataset.
6. **Testing**: Need test datasets with known video-scan alignments to validate functionality.
7. **Strict Timing Mode**: In future integrate existing time sync calibration data and `tmaps` to better handle timing ( as future development and grows of [reproflow-data-sync prototype](https://github.com/ReproNim/reproflow-data-sync)).
8. **_events.tsv** metadata like `sub-qa_ses-20250814_acq-faX77_recording-reprostim_events.tsv` with all the qr codes we parse in BIDS compliant form.
9. ~~**filter** option: if to process .tsv files, should get a regex to select only some files (e.g. only func/) and default to all~~ → resolved as `-m / --match REGEX` (default `.*`, matches all records).
10. **Timezone handling**: ReproStim based timestamps are always in local time (TZ-neutral but implicitly in timezone of research center); BIDS `acq_time` is often in UTC. Need to ensure consistent timezone handling when matching.
11. **Parallel processing**: The natural parallelism granularity is one `_scans.tsv` per worker (scans within a session stay sequential). When multiple sessions run concurrently, shared output data (summary counters, QR JSONL cache, any merged report files) will need lock protection. To be designed when a `--jobs` option is introduced.
12. **con/duct**: ideally -- should have also used duct
13. ~~**Error processing**: Add an option on what to do about "problematic" cases.~~ → partially resolved as `-w / --overwrite [skip|force|always|error]` for existing output handling.
14. **QR-assisted injection resume**: When QR codes are already parsed and stored alongside the source video, `reprostim_offset` written to `_scans.tsv` (output D) enables a future `bids-qr-sync` pass to refine timing without re-scanning the video. Design the handoff protocol between `bids-inject` and `bids-qr-sync`.
15. ~~**Dedicated media row** (issue #276): `reprostim_*` columns were written to the source acquisition's row instead of a dedicated row for the injected media file.~~ → resolved, see Output D / "Media row fields" above.
16. **`top-stimuli` + dedicated media row**: the media file's `filename` isn't expressible as a simple session-relative path when it lives under a top-level `stimuli/` tree outside the subject/session directory. Deferred — dedicated media-row insertion (Output D) currently applies only to `--layout nearby`; `top-stimuli` keeps pre-#276 behavior (no dedicated row, `reprostim_*` on the acquisition row is `n/a`) until this is designed.
17. **`operator` column provenance for non-media rows**: should the acquisition row's `operator` also change now that a `reprostim`-authored row exists alongside it, or does it remain whatever the DICOM exporter/upstream tool wrote? Current design: acquisition rows are untouched aside from `reprostim_*` → `n/a`.
18. **`--metadata-only` drift protection** (see Metadata-Only Mode): no cross-check that recomputed `reprostim_*`/`acq_time` values match what's actually baked into the already-existing real file/sidecar JSON. A `--buffer-before`/`--buffer-after`/`--time-offset`/timezone mismatch between the original real run and a later `--metadata-only` refresh would silently drift. Deliberately deferred — revisit if it proves to be a practical problem.
