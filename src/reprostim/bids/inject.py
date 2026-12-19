# SPDX-FileCopyrightText: 2020-2026 ReproNim ReproStim Team <reprostim@repronim.org>
#
# SPDX-License-Identifier: MIT

"""
Core logic for bids-inject: cross-reference ReproStim videos.tsv with BIDS
_scans.tsv files to slice and inject per-acquisition video clips into a BIDS
dataset.

See .ai/bids/inject-spec.md for the full specification.
"""

import fnmatch
import json
import logging
import os
import re
from datetime import datetime, timedelta, tzinfo
from enum import Enum
from importlib.resources import files
from typing import Callable, List, Optional, Tuple

from pydantic import BaseModel, Field

from reprostim.__about__ import __version__
from reprostim.bids.annex_hooks import (
    Scenario,
    get_installed_scenarios,
    is_annex_dataset,
)
from reprostim.bids.dt import dt_parse_bids, dt_resolve_tz
from reprostim.bids.media import BidsMediaProperty
from reprostim.bids.properties import bids_properties_from_ffprobe
from reprostim.bids.qr_inject import (
    QrEventsModel,
    build_qr_events,
    load_qrinfo,
    save_qr_events,
    update_qr_cols,
)
from reprostim.bids.scans import (
    REPROSTIM_COLS,
    InjectMode,
    ScanRecord,
    ScansModel,
    calc_scan_duration_sec,
    calc_scan_record_kind,
    calc_scan_start_end_ts,
    is_scans_file,
    parse_scan_metadata,
    parse_scans_model,
    save_scans_model,
    upsert_media_row,
)
from reprostim.video.audit import find_video_audit_by_timerange, get_va_isotime_start

# initialize the logger
logger = logging.getLogger(__name__)
logger.debug(f"name={__name__}")


####################################################################
# Enumerations
####################################################################


class BufferPolicy(str, Enum):
    """Policy for handling buffer overflow beyond video boundaries."""

    STRICT = "strict"
    FLEXIBLE = "flexible"


class QrMode(str, Enum):
    """QR code-based timing refinement mode."""

    NONE = "none"
    AUTO = "auto"
    EMBED_EXISTING = "embed-existing"
    PARSE = "parse"


class LayoutMode(str, Enum):
    """Output file placement layout within the BIDS dataset."""

    NEARBY = "nearby"
    TOP_STIMULI = "top-stimuli"


class OverwriteMode(str, Enum):
    """Policy for handling existing output files."""

    SKIP = "skip"
    FORCE = "force"
    ALWAYS = "always"
    ERROR = "error"


class MediaSuffix(str, Enum):
    """Recording-type suffix per BEP044:Stimuli."""

    VIDEO = "_video"
    AUDIO = "_audio"
    AUDIOVIDEO = "_audiovideo"


####################################################################
# Data models
####################################################################


class BiSummary(BaseModel):
    """Mutable counters accumulating per-run injection statistics."""

    n_processed: int = Field(
        default=0,
        description="Scan records considered for injection (matched by --match filter).",
    )
    n_injected: int = Field(
        default=0,
        description="Scan records successfully injected (or planned in dry-run).",
    )
    n_skipped: int = Field(
        default=0,
        description="Scan records skipped (no video match, no media stream, etc.).",
    )
    n_errors: int = Field(
        default=0,
        description="Scan records that encountered errors (ambiguous match, "
        "split-video failure, etc.).",
    )
    errors: List[str] = Field(
        default_factory=list,
        description="Human-readable description of each error encountered.",
    )


class BiContext(BaseModel):
    """Context for bids-inject processing of scan records."""

    dataset_home: str = Field(
        default=".",
        description="Home directory of the BIDS dataset being injected into "
        "(e.g. contains scans.json). Defaults to the current directory.",
    )
    inject_mode: InjectMode = Field(
        default=InjectMode.REPROSTIM,
        description="Injection mode: 'reprostim' injects ReproStim media "
        "slices and their _scans.tsv rows, 'qr' injects QR code-based "
        "timing metadata into the ReproStim media rows.",
    )
    dry_run: bool = Field(
        ..., description="Whether to skip actual file writes and print planned actions"
    )
    recursive: bool = Field(
        ..., description="Whether to search for _scans.tsv files recursively"
    )
    match: str = Field(
        default=".*",
        description="Regex pattern matched against ScanRecord.filename, "
        "only matching records are processed",
    )
    ignore_paths: List[str] = Field(
        default_factory=list,
        description="Paths/glob patterns to skip, relative to dataset_home "
        "(absolute paths are made relative to it). Ignoring a directory "
        "ignores everything under it.",
    )
    videos_tsv: Optional[str] = Field(
        default=None,
        description="Optional path to videos.tsv audit file used to look up "
        "matching video records by time range",
    )
    time_offset: float = Field(
        default=0.0,
        description="Clock offset in seconds added to acq_time values after "
        "timezone normalisation to handle security functionality if any.",
    )
    qr: QrMode = Field(
        default=QrMode.NONE,
        description="QR code-based timing refinement mode. "
        "Only 'none' is currently implemented; all other modes raise "
        "NotImplementedError.",
    )
    buffer_before: str = Field(
        default="0",
        description="Extra video to include before scan onset. "
        "Accepts seconds (e.g. '10') or ISO 8601 duration (e.g. 'PT10S').",
    )
    buffer_after: str = Field(
        default="0",
        description="Extra video to include after scan end. "
        "Accepts seconds (e.g. '10') or ISO 8601 duration (e.g. 'PT10S').",
    )
    buffer_policy: str = Field(
        default="flexible",
        description="Policy for handling buffer overflow beyond video boundaries: "
        "'strict' to error, 'flexible' to trim.",
    )
    layout: LayoutMode = Field(
        default=LayoutMode.NEARBY,
        description="Output file placement layout within the BIDS dataset. "
        "'nearby': place output next to the NIfTI in the same datatype folder. "
        "'top-stimuli': place output under stimuli/ at the BIDS root, "
        "mirroring the subject/session/datatype hierarchy.",
    )
    overwrite: OverwriteMode = Field(
        default=OverwriteMode.SKIP,
        description="Policy for handling existing output files. "
        "'skip': skip if output exists (default). "
        "'force': remove existing file/symlink then re-inject. "
        "'always': run split-video as-is without existence check. "
        "'error': treat existing output as an error.",
    )
    reprostim_timezone: str = Field(
        default="local",
        description="Timezone name for naive ReproStim timestamps in videos.tsv. "
        "Use 'local' for the OS timezone or an IANA name (e.g. 'America/New_York'). "
        "Resolved to a tzinfo via reprostim_tz property (cached).",
    )
    bids_timezone: str = Field(
        default="local",
        description="Timezone name for naive BIDS acq_time values in _scans.tsv. "
        "Use 'local' for the OS timezone or an IANA name (e.g. 'America/New_York'). "
        "Resolved to a tzinfo via bids_tz property (cached).",
    )

    @property
    def reprostim_tz(self) -> tzinfo:
        """Resolved :class:`tzinfo` for :attr:`reprostim_timezone` (cached)."""
        return dt_resolve_tz(self.reprostim_timezone)

    @property
    def bids_tz(self) -> tzinfo:
        """Resolved :class:`tzinfo` for :attr:`bids_timezone` (cached)."""
        return dt_resolve_tz(self.bids_timezone)

    lock: bool = Field(
        default=True,
        description="When True (default), acquire the advisory file lock before "
        "reading videos.tsv. When False, skip the lock (dirty-read mode) — "
        "useful when the lock is owned by a different OS user.",
    )
    metadata_only: bool = Field(
        default=False,
        description="When True, refresh _scans.tsv/scans.json annotations for "
        "already-generated media without touching the .mkv/sidecar .json "
        "(see inject-spec.md Metadata-Only Mode). ",
    )
    verbose: bool = Field(
        default=False,
        description="When True, emit verbose progress output.",
    )
    out_func: Optional[Callable] = Field(
        default=None,
        description="Callable used for user-facing output (e.g. click.echo). "
        "When None, output is suppressed.",
    )
    summary: BiSummary = Field(
        default_factory=BiSummary,
        description="Mutable run statistics accumulating injected/skipped/error counts.",
    )


####################################################################
# Internal API
####################################################################


def _calc_media_acq_time(acq_time: str, buffer_before: float) -> str:
    """Compute the dedicated media row's ``acq_time`` (see inject-spec.md Output D).

    The media row's ``acq_time`` is the acquisition's own raw ``acq_time``
    string (as read from the file, *before* ``--time-offset``/timezone
    normalization) minus ``buffer_before`` seconds — i.e. the actual
    wall-clock start of the sliced clip. Always formatted with microsecond
    precision, regardless of the input string's own precision, so every
    reprostim media row's ``acq_time`` has a consistent format.

    :param acq_time: Raw ``acq_time`` string from the acquisition row.
    :type acq_time: str
    :param buffer_before: Actual buffer prepended before scan onset, in
        seconds (``SplitResult.buffer_before``).
    :type buffer_before: float
    :returns: ISO 8601 datetime string (microsecond precision) for the media
        row's ``acq_time``.
    :rtype: str
    """
    dt = dt_parse_bids(acq_time) - timedelta(seconds=buffer_before)
    return dt.isoformat(timespec="microseconds")


def _calc_media_suffix(va) -> Optional[MediaSuffix]:
    """Determine the BEP044 recording-type suffix from a video-audit record.

    Inspects ``video_res_detected`` and ``audio_sr`` fields of *va* per the
    decision table in the spec:

    +----------------------+----------------+---------------+
    | ``video_res_detected``| ``audio_sr``  | Suffix        |
    +======================+================+===============+
    | present              | present        | ``_audiovideo``|
    +----------------------+----------------+---------------+
    | present              | absent / ``n/a``| ``_video``   |
    +----------------------+----------------+---------------+
    | absent / ``n/a``     | present        | ``_audio``    |
    +----------------------+----------------+---------------+
    | absent / ``n/a``     | absent / ``n/a``| ``None``     |
    +----------------------+----------------+---------------+

    Returns ``None`` when neither stream is detected; the caller should skip
    the injection and log a warning.

    :param va: Video-audit record from ``videos.tsv``.
    :returns: Appropriate :class:`MediaSuffix`, or ``None`` to skip.
    :rtype: Optional[MediaSuffix]
    """
    has_video = bool(va.video_res_detected and va.video_res_detected != "n/a")
    has_audio = bool(va.audio_sr and va.audio_sr != "n/a")

    if has_video and has_audio:
        return MediaSuffix.AUDIOVIDEO
    elif has_video:
        return MediaSuffix.VIDEO
    elif has_audio:
        return MediaSuffix.AUDIO

    logger.warning(
        f"Cannot determine media suffix: no video or audio stream detected "
        f"in {va.name!r}"
    )
    return None


def _find_bids_root(scans_path: str) -> str:
    """Find the BIDS dataset root directory from a ``*_scans.tsv`` path.

    Walks upward from the directory containing *scans_path*, looking for a
    ``dataset_description.json`` file, which is required at the BIDS root.

    Falls back to the parent of the first ``sub-`` path component when the
    dataset description file is not found.

    :param scans_path: Absolute or relative path to a ``*_scans.tsv`` file.
    :type scans_path: str
    :returns: Absolute path to the BIDS dataset root.
    :rtype: str
    """
    scans_dir = os.path.dirname(os.path.abspath(scans_path))

    # Primary: walk upward looking for dataset_description.json
    current = scans_dir
    while True:
        if os.path.isfile(os.path.join(current, "dataset_description.json")):
            return current
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent

    # Fallback: parent of the first sub-XX component in the absolute path
    parts = os.path.abspath(scans_dir).split(os.sep)
    for i, part in enumerate(parts):
        if re.match(r"^sub-", part):
            return os.sep.join(parts[:i]) or os.sep

    logger.warning(
        f"Cannot determine BIDS root for {scans_path}; "
        f"using scans file parent directory as fallback."
    )
    return os.path.dirname(scans_dir)


def _calc_bids_output_stem(filename: str) -> Tuple[str, str]:
    """Derive the output filename stem by stripping the BIDS datatype suffix.

    Removes the ``.nii`` / ``.nii.gz`` extension, extracts any trailing
    ReproIn-style suffix (double-underscore convention, e.g. ``__dup-01``),
    and then strips the last BIDS suffix token (e.g. ``_bold``, ``_T1w``) —
    the trailing ``_[A-Za-z][A-Za-z0-9]*`` segment — so the caller can
    insert a recording-type suffix such as ``_recording-reprostim_audiovideo``
    before the reproin suffix.

    Examples::

        # Standard BIDS name — no reproin suffix
        _calc_bids_output_stem("func/sub-qa_ses-20250814_acq-faX77_bold.nii.gz")
        # → ("func/sub-qa_ses-20250814_acq-faX77", "")

        # ReproIn name with __dup-01 suffix
        _calc_bids_output_stem(
            "func/sub-qa_ses-20250814_task-rest_acq-p2_bold__dup-01.nii.gz"
        )
        # → ("func/sub-qa_ses-20250814_task-rest_acq-p2", "__dup-01")

    The caller assembles the final output path as::

        base_stem + "_recording-reprostim" + media_suffix + reproin_suffix + ".mkv"

    :param filename: Relative NIfTI path from the scan record, e.g.
        ``func/sub-qa_ses-20250814_acq-faX77_bold.nii.gz``.
    :type filename: str
    :returns: ``(base_stem, reproin_suffix)`` where *base_stem* is the path
        without the NIfTI extension, BIDS suffix, or reproin suffix, and
        *reproin_suffix* is the extracted double-underscore token (e.g.
        ``"__dup-01"``) or an empty string when none is present.
    :rtype: Tuple[str, str]
    """
    stem = re.sub(r"\.nii(\.gz)?$", "", filename)

    # Extract ReproIn-style suffix: double-underscore followed by non-whitespace
    # characters at the end of the stem (e.g. "__dup-01").
    reproin_suffix = ""
    m = re.search(r"(__\S+)$", stem)
    if m:
        reproin_suffix = m.group(1)
        stem = stem[: m.start()]

    # Strip the BIDS suffix token (e.g. _bold, _T1w).
    stem = re.sub(r"_[A-Za-z][A-Za-z0-9]*$", "", stem)

    return stem, reproin_suffix


# "_recording-reprostim_<type>[<ReproIn suffix>].mkv" end of a media file name
_MEDIA_NAME_RE = re.compile(
    r"(_recording-reprostim)_(?:video|audio|audiovideo)(__\S+?)?\.mkv$"
)


def _calc_qr_events_path(media_path: str) -> str:
    """Return the QR codes ``_events.tsv`` path of a media file.

    ``*_recording-reprostim_audiovideo.mkv`` (or ``_video``, ``_audio``) gives
    ``*_recording-reprostim_events.tsv`` next to it. A ReproIn suffix such as
    ``__dup-01`` is kept after ``_events``. The filesystem is not accessed.

    :param media_path: Path of the injected media file.
    :type media_path: str
    :returns: Path of the events file.
    :rtype: str
    :raises ValueError: If *media_path* is not a ReproStim media file name.
    """
    path, n = _MEDIA_NAME_RE.subn(r"\1_events\2.tsv", media_path)
    if not n:
        raise ValueError(f"Not a ReproStim media file name: {media_path}")
    return path


def _call_split_video(
    ctx: BiContext,
    scans_path: str,
    record: ScanRecord,
    va,
    start_ts: datetime,
    end_ts: datetime,
) -> Optional[ScanRecord]:
    """Invoke split-video for a single matched video record.

    Resolves the input video path from the ``videos.tsv`` directory and
    derives the output path from the ``*_scans.tsv`` location and scan
    filename stem.  Respects ``ctx.dry_run`` — when set, logs the planned
    action without executing the split.

    When ``ctx.metadata_only`` is set, takes a different path entirely: skips
    ``--overwrite`` (never writes the output file, so it's moot), errors if
    the media file doesn't already exist on disk, and otherwise calls
    ``split-video`` with ``phantom_mode=True`` and no sidecar JSON to refresh
    ``_scans.tsv`` annotations without touching the ``.mkv``/sidecar
    (see inject-spec.md "Metadata-Only Mode").

    :param ctx: Processing context with buffer, policy, and dry-run settings.
    :type ctx: BiContext
    :param scans_path: Absolute path to the ``*_scans.tsv`` file being processed.
    :type scans_path: str
    :param record: Scan record being injected. Never mutated — the
        ``reprostim_*`` annotation now always lives on the dedicated media row
        (see inject-spec.md Output D), not on the acquisition record.
    :type record: ScanRecord
    :param va: Matched video-audit record from ``videos.tsv``.
    :param start_ts: Scan start timestamp (after time-offset applied).
    :type start_ts: datetime
    :param end_ts: Scan end timestamp.
    :type end_ts: datetime
    :returns: The dedicated media :class:`ScanRecord` to insert/update via
        :func:`upsert_media_row` on success, or ``None`` when nothing should
        be upserted (skipped, dry-run, error, or ``--layout top-stimuli``,
        which isn't supported yet — see inject-spec.md Open Questions #16).
    :rtype: Optional[ScanRecord]
    """
    media_suffix = _calc_media_suffix(va)
    if media_suffix is None:
        logger.warning(
            f"Skipping injection: cannot determine media suffix ({record.filename})"
        )
        ctx.summary.n_skipped += 1
        return

    videos_dir = os.path.dirname(os.path.abspath(ctx.videos_tsv))
    input_path = os.path.join(videos_dir, va.path)
    scans_dir = os.path.dirname(os.path.abspath(scans_path))
    base_stem, reproin_suffix = _calc_bids_output_stem(record.filename)
    output_name = (
        base_stem + f"_recording-reprostim{media_suffix.value}{reproin_suffix}.mkv"
    )

    if ctx.layout == LayoutMode.TOP_STIMULI:
        bids_root = _find_bids_root(scans_path)
        rel_session = os.path.relpath(scans_dir, bids_root)
        output_path = os.path.join(bids_root, "stimuli", rel_session, output_name)
    else:  # LayoutMode.NEARBY (default)
        output_path = os.path.join(scans_dir, output_name)

    sidecar_path = output_path[: -len(".mkv")] + ".json"

    logger.info(f"Input video path       : {input_path}")
    logger.info(f"Output video path      : {output_path}")
    logger.info(f"Sidecar JSON path      : {sidecar_path}")

    from reprostim.video.split import SidecarFormat
    from reprostim.video.split import do_main as split_video_main

    captured_errors: List[str] = []

    def _capturing_out_func(msg: str) -> None:
        if msg.startswith("ERROR:"):
            captured_errors.append(msg)
        if ctx.out_func:
            ctx.out_func(msg)

    sidecar_metadata: dict = {}

    if ctx.metadata_only:
        # --metadata-only refreshes _scans.tsv/scans.json for media that was
        # already generated by an earlier real run; it never generates media
        # itself. --overwrite governs whether to *write* output_path/
        # sidecar_path, which never happens here, so it's bypassed entirely
        # (all of skip/force/error/always are irrelevant). The existence
        # check below applies only to this ReproStim media file — the one
        # split-video/SplitResult produces — never to the NIfTI acquisition
        # file or the sidecar JSON. See inject-spec.md "Metadata-Only Mode".
        if not (os.path.exists(output_path) or os.path.islink(output_path)):
            err_msg = (
                f"--metadata-only: media file does not exist ({output_path}). "
                "--metadata-only only refreshes annotations for already-"
                "generated media; run without it first to generate this file."
            )
            logger.error(err_msg)
            ctx.summary.errors.append(f"{record.filename}: {err_msg}")
            ctx.summary.n_errors += 1
            return None
    else:
        # Apply overwrite policy when any output file already exists
        output_exists = os.path.exists(output_path) or os.path.islink(output_path)
        sidecar_exists = os.path.exists(sidecar_path) or os.path.islink(sidecar_path)
        if output_exists or sidecar_exists:
            existing = ", ".join(
                p
                for p, e in [
                    (output_path, output_exists),
                    (sidecar_path, sidecar_exists),
                ]
                if e
            )
            if ctx.overwrite == OverwriteMode.SKIP:
                logger.info(f"Output already exists, skipping ({existing}).")
                ctx.summary.n_skipped += 1
                return None
            elif ctx.overwrite == OverwriteMode.FORCE:
                logger.info(
                    f"Output already exists, removing before re-inject ({existing})."
                )
                if output_exists:
                    os.remove(output_path)
                if sidecar_exists:
                    os.remove(sidecar_path)
            elif ctx.overwrite == OverwriteMode.ERROR:
                err_msg = f"Output already exists ({existing})"
                logger.error(err_msg)
                ctx.summary.errors.append(f"{record.filename}: {err_msg}")
                ctx.summary.n_errors += 1
                return None
            # OverwriteMode.ALWAYS: no action, fall through

        if record.metadata and record.metadata.TaskName:
            sidecar_metadata["TaskName"] = record.metadata.TaskName

    if ctx.dry_run:
        if ctx.out_func:
            if ctx.metadata_only:
                ctx.out_func(f"[DRY-RUN] scan (metadata-only): {record.filename}")
                ctx.out_func(f"  output    : {output_path}")
            else:
                duration_sec = (end_ts - start_ts).total_seconds()
                ctx.out_func(f"[DRY-RUN] scan    : {record.filename}")
                ctx.out_func(f"  onset     : {start_ts.isoformat()}")
                ctx.out_func(f"  duration  : {duration_sec:.3f} s")
                ctx.out_func(f"  buf_before: {ctx.buffer_before}")
                ctx.out_func(f"  buf_after : {ctx.buffer_after}")
                ctx.out_func(f"  input     : {input_path}")
                ctx.out_func(f"  output    : {output_path}")
                ctx.out_func(f"  sidecar   : {sidecar_path}")
        dry_run_sidecar = "n/a (metadata-only)" if ctx.metadata_only else sidecar_path
        logger.info(
            f"Dry-run                : split-video"
            f" --video-audit-file {ctx.videos_tsv}"
            f" --buffer-before {ctx.buffer_before}"
            f" --buffer-after {ctx.buffer_after}"
            f" --buffer-policy {ctx.buffer_policy}"
            f" --sidecar-json {dry_run_sidecar}"
            f" --start {start_ts.isoformat()}"
            f" --end {end_ts.isoformat()}"
            f" --lock {'yes' if ctx.lock else 'no'}"
            f" --input {input_path}"
            f" --output {output_path}"
        )
        ctx.summary.n_injected += 1
        return None

    if not ctx.metadata_only:
        os.makedirs(os.path.dirname(output_path), exist_ok=True)

        # TODO: in the future, read these fields from dedicated columns in videos.tsv
        #       populated by video-audit, avoiding the extra ffprobe call here.
        try:
            bids_properties_from_ffprobe(input_path, props=sidecar_metadata)
        except Exception as e:
            logger.error(f"Failed to get video info for {input_path}: {e}")

    # NOTE: in --metadata-only mode, the buffer/offset/acq_time values below
    # are recomputed fresh from *this* invocation's --buffer-before/
    # --buffer-after/--time-offset/timezone arguments, not cross-checked
    # against what's actually baked into the existing sidecar JSON. A
    # mismatch between this run's arguments and the original real run's
    # would silently drift the refreshed _scans.tsv annotation out of sync
    # with the real file. Deliberately deferred — see inject-spec.md
    # "Metadata-Only Mode" / "Known limitation — no drift protection".
    ret, split_results = split_video_main(
        input_path=input_path,
        output_path=output_path,
        start_time=start_ts.isoformat(),
        end_time=end_ts.isoformat(),
        buffer_before=ctx.buffer_before,
        buffer_after=ctx.buffer_after,
        buffer_policy=ctx.buffer_policy,
        sidecar_json=None if ctx.metadata_only else sidecar_path,
        sidecar_format=SidecarFormat.BIDS,
        sidecar_metadata=sidecar_metadata,
        video_audit_file=ctx.videos_tsv,
        phantom_mode=ctx.metadata_only,
        lock=ctx.lock,
        verbose=ctx.verbose,
        out_func=_capturing_out_func,
    )

    if ret != 0:
        captured = "; ".join(captured_errors) if captured_errors else f"exit code {ret}"
        err_msg = f"split-video failed for {record.filename}: {captured}"
        logger.error(err_msg)
        ctx.summary.errors.append(err_msg)
        ctx.summary.n_errors += 1
        return None

    logger.info(f"split-video completed successfully ({record.filename})")
    ctx.summary.n_injected += 1

    if not split_results:
        return None

    if ctx.layout == LayoutMode.TOP_STIMULI:
        # The media file lives outside the subject/session tree (under a
        # top-level stimuli/ dir), so it has no session-relative `filename`
        # yet — dedicated media-row insertion is nearby-only for now.
        # See inject-spec.md Output D / Open Questions #16.
        return None

    split_result = split_results[0]
    media_filename = os.path.relpath(output_path, scans_dir)
    media_acq_time = _calc_media_acq_time(record.acq_time, split_result.buffer_before)
    media_duration = (
        split_result.buffer_duration
    )  # entire duration with pre- and post- buffer
    media_extra = {k: "n/a" for k in record.extra}
    if "operator" in media_extra:
        media_extra["operator"] = f"reprostim:{__version__}"

    # exact frame count of the clip itself; no key when it cannot be determined
    bid_props: dict = {}
    try:
        bid_props = bids_properties_from_ffprobe(output_path, count_frames=True)
    except Exception as e:
        logger.error(f"Failed to count frames of {output_path}: {e}")

    return ScanRecord(
        filename=media_filename,
        acq_time=media_acq_time,
        # the media length is reported in video_duration instead
        duration=None,
        # Computed explicitly here (not left to the field default) because
        # upsert_media_row may append this record onto scans.records while
        # _do_inject_scans is still iterating it — Python's list iterator
        # will visit the appended record later in the same loop, and it must
        # already carry the correct kind so kind.is_reprostim_media routes it
        # away from the acquisition-processing branch.
        kind=calc_scan_record_kind(media_filename),
        extra=media_extra,
        reprostim_path=va.path,
        reprostim_offset=split_result.orig_buffer_offset,
        reprostim_buffer_before=split_result.buffer_before,
        reprostim_buffer_after=split_result.buffer_after,
        reprostim_isotime_start=get_va_isotime_start(va),
        # entire duration with pre- and post- buffer
        video_duration=media_duration,
        video_framecount=bid_props.get(BidsMediaProperty.VIDEO_FRAME_COUNT.value),
    )


def _is_ignored_path(ctx: BiContext, path: str) -> bool:
    """Check whether *path* matches any ``--ignore-path`` entry.

    Patterns are :mod:`fnmatch` globs matched against the POSIX path relative
    to ``ctx.dataset_home``; absolute patterns are first made relative to it.
    A pattern matching a parent directory also ignores everything below it.

    :param ctx: Processing context carrying ``ignore_paths``.
    :type ctx: BiContext
    :param path: File or directory path to test.
    :type path: str
    :returns: ``True`` if the path is ignored.
    :rtype: bool
    """
    if not ctx.ignore_paths:
        return False
    home = os.path.abspath(ctx.dataset_home)
    rel = os.path.relpath(os.path.abspath(path), home).replace(os.sep, "/")
    if rel == "." or rel.startswith("../"):
        return False
    for pat in ctx.ignore_paths:
        if os.path.isabs(pat):
            pat = os.path.relpath(pat, home)
        pat = os.path.normpath(pat).replace(os.sep, "/")  # drop "./" and "/"
        # fnmatch "*" also matches "/", so "<pat>/*" covers everything below
        if fnmatch.fnmatchcase(rel, pat) or fnmatch.fnmatchcase(rel, pat + "/*"):
            logger.debug(f"Ignoring {path} (matches --ignore-path {pat!r})")
            return True
    return False


def _save_qr_events(ctx: BiContext, sr: ScanRecord, events: QrEventsModel) -> None:
    """Write the QR events file of a media row according to ``--overwrite``.

    ``skip`` leaves an existing file, ``error`` reports it as an error, while
    ``force`` and ``always`` replace it. Nothing is written in dry-run mode.

    :param ctx: Processing context.
    :type ctx: BiContext
    :param sr: Media row the events belong to.
    :type sr: ScanRecord
    :param events: Events to write.
    :type events: QrEventsModel
    """
    if os.path.lexists(events.path):
        if ctx.overwrite == OverwriteMode.SKIP:
            logger.info(f"Events already exist, skipping ({events.path}).")
            return
        if ctx.overwrite == OverwriteMode.ERROR:
            err_msg = f"Events already exist ({events.path})"
            logger.error(err_msg)
            ctx.summary.errors.append(f"{sr.filename}: {err_msg}")
            ctx.summary.n_errors += 1
            return

    if ctx.dry_run:
        msg = f"Would write {len(events.records)} QR events to {events.path}"
        logger.info(msg)
        if ctx.out_func:
            ctx.out_func(f"[DRY-RUN] {msg}")
        return

    try:
        save_qr_events(events)
    except OSError as e:
        err_msg = f"Failed to write {events.path}: {e}"
        logger.error(err_msg)
        ctx.summary.errors.append(f"{sr.filename}: {err_msg}")
        ctx.summary.n_errors += 1


def _do_inject_qr_scans(ctx: BiContext, path: str):
    """Fill the ``qr_*`` columns of the media rows of one ``*_scans.tsv`` file.

    Acquisition rows are not processed. The QR logic is in
    :mod:`reprostim.bids.qr_inject`. The file is rewritten only when at least
    one media row was updated and not in dry-run mode.

    :param ctx: Processing context; ``ctx.videos_tsv`` locates the QR data.
    :type ctx: BiContext
    :param path: Path to the ``*_scans.tsv`` file to process.
    :type path: str
    """
    if _is_ignored_path(ctx, path):
        logger.info(f"Ignoring scans file    : {path}")
        return
    if not is_scans_file(path):
        logger.warning(f"Skipping non-_scans.tsv file: {path}")
        return

    logger.info(f"Processing scans file  : {path}")
    scans: ScansModel = parse_scans_model(path, InjectMode.QR)
    scans_dir = os.path.dirname(os.path.abspath(path))
    cache: dict = {}
    n_updated = 0

    for sr in scans.records:
        if not sr.kind.is_reprostim_media:
            continue
        if _is_ignored_path(ctx, os.path.join(scans_dir, sr.filename)):
            logger.info(f"Ignoring scan record   : {sr.filename}")
            continue
        if not re.search(ctx.match, sr.filename):
            logger.debug(f"Skipping scan record (no match): {sr.filename}")
            ctx.summary.n_skipped += 1
            continue

        ctx.summary.n_processed += 1
        logger.info(f"Processing media row   : {sr.filename}")
        try:
            info = load_qrinfo(sr, ctx.videos_tsv, cache)
            events = None
            if info is not None:
                events = build_qr_events(
                    _calc_qr_events_path(os.path.join(scans_dir, sr.filename)),
                    info,
                    sr.reprostim_offset,
                )
        except ValueError as e:
            logger.error(f"Invalid QR data: {e}")
            ctx.summary.errors.append(f"{sr.filename}: {e}")
            ctx.summary.n_errors += 1
            continue

        n_updated += 1
        if update_qr_cols(sr, info):
            ctx.summary.n_injected += 1
        else:
            ctx.summary.n_skipped += 1

        if events is not None:
            _save_qr_events(ctx, sr, events)

    if n_updated and not ctx.dry_run:
        save_scans_model(scans, ctx.inject_mode)


def _do_inject_reprostim_scans(ctx: BiContext, path: str):
    """Inject media for all scan records of a single ``*_scans.tsv`` file.

    The ``bids-inject`` implementation, see :func:`_do_inject_scans`.

    Verifies that *path* is a valid BIDS scans file and delegates per-record
    injection logic.  Non-matching paths are logged as warnings and skipped.

    Dedicated media rows (see inject-spec.md Output D) are skipped by the main
    loop and only touched via :func:`upsert_media_row`. Every acquisition
    row's ``reprostim_*`` columns are unconditionally reset to ``n/a`` before
    that row is (re-)evaluated, regardless of ``--match`` or outcome, which
    migrates files previously annotated by the pre-#276 same-row design.
    Records are sorted by ``acq_time`` before the file is rewritten.

    :param ctx: Processing context carrying flags such as ``dry_run``.
    :type ctx: BiContext
    :param path: Path to the ``*_scans.tsv`` file to process.
    :type path: str
    """
    if _is_ignored_path(ctx, path):
        logger.info(f"Ignoring scans file    : {path}")
        return
    if is_scans_file(path):
        logger.info(f"Processing scans file  : {path}")
        if ctx.qr != QrMode.NONE:
            raise NotImplementedError(
                f"QR mode '{ctx.qr.value}' is not implemented yet. "
                f"Only '{QrMode.NONE.value}' is currently supported."
            )
        scans: ScansModel = parse_scans_model(path, ctx.inject_mode)
        for sr in scans.records:
            if sr.kind.is_reprostim_media:
                # Dedicated media rows (Output D) are never treated as
                # acquisitions — they have no sidecar/duration/video match of
                # their own. They're only touched via upsert_media_row below,
                # driven by the acquisition row they correspond to.
                logger.debug(f"Skipping media row (not an acquisition): {sr.filename}")
                continue

            if _is_ignored_path(
                ctx, os.path.join(os.path.dirname(os.path.abspath(path)), sr.filename)
            ):
                logger.info(f"Ignoring scan record   : {sr.filename}")
                continue

            # Unconditionally migrate/reset this acquisition row's reprostim_*
            # annotation to n/a, regardless of --match or the outcome below —
            # see inject-spec.md Output D / "Migration from the pre-#276 layout".
            for c in REPROSTIM_COLS:
                setattr(sr, c, None)

            if re.search(ctx.match, sr.filename):
                ctx.summary.n_processed += 1
                logger.info(f"Processing scan record : {sr}")
                sr.metadata = parse_scan_metadata(scans, sr)
                logger.debug(f"Scan metadata          : {sr.metadata}")
                sr.duration_sec = calc_scan_duration_sec(sr)
                logger.info(f"Scan duration          : {sr.duration_sec} s")

                ts_pair = calc_scan_start_end_ts(
                    sr, ctx.time_offset, ctx.reprostim_tz, ctx.bids_tz
                )
                start_ts, end_ts = ts_pair if ts_pair else (None, None)
                logger.info(
                    f"Scan start_ts          : "
                    f"{start_ts.isoformat() if start_ts else None}"
                )
                logger.info(
                    f"Scan end_ts            : {end_ts.isoformat() if end_ts else None}"
                )

                # find matching video records in videos.tsv if any
                if ctx.videos_tsv and start_ts and end_ts:
                    va_records = find_video_audit_by_timerange(
                        ctx.videos_tsv,
                        start_ts,
                        end_ts,
                        cached=True,
                        use_lock=ctx.lock,
                    )
                    logger.info(f"Matching video records : {len(va_records)}")
                    for va in va_records:
                        logger.info(f"                       : {va.name}")
                        logger.debug(f"                       : {va.model_dump()}")
                    # Note: only process when 1 record provided, when 0 skip and
                    # in case more than 1 records, log an error that multiple videos
                    # are not supported yet  and skip as well (ambiguous match)
                    n_va = len(va_records)
                    if n_va == 0:
                        logger.info("No matching video records found, skipping.")
                        ctx.summary.n_skipped += 1
                    elif n_va > 1:
                        va_list = ", ".join(
                            f"{va.name} " f"[{va.start_time} -- {va.end_time}]"
                            for va in va_records
                        )
                        err_msg = (
                            f"Ambiguous match: {n_va} video records overlap "
                            f"the scan window [{start_ts} -- {end_ts}]. "
                            f"Multiple videos per scan are not yet supported; "
                            f"skipping. Matched videos: {va_list}."
                        )
                        logger.error(err_msg)
                        ctx.summary.errors.append(f"{sr.filename}: {err_msg}")
                        ctx.summary.n_errors += 1
                    else:
                        media_record = _call_split_video(
                            ctx, path, sr, va_records[0], start_ts, end_ts
                        )
                        if media_record is not None:
                            upsert_media_row(scans, media_record)
                else:
                    if not (start_ts and end_ts):
                        logger.warning(
                            f"Skipping scan record: cannot compute timestamps"
                            f" ({sr.filename})"
                        )
                        ctx.summary.n_skipped += 1

            else:
                logger.debug(f"Skipping scan record (no match): {sr.filename}")
                ctx.summary.n_skipped += 1
        if not ctx.dry_run:
            scans.records.sort(key=lambda r: dt_parse_bids(r.acq_time))
            save_scans_model(scans, ctx.inject_mode)
    else:
        logger.warning(f"Skipping non-_scans.tsv file: {path}")


def _do_inject_scans(ctx: BiContext, path: str):
    """Process a single ``*_scans.tsv`` file according to ``ctx.inject_mode``.

    :param ctx: Processing context.
    :type ctx: BiContext
    :param path: Path to the ``*_scans.tsv`` file to process.
    :type path: str
    :raises ValueError: If ``ctx.inject_mode`` is not supported.
    """
    if ctx.inject_mode == InjectMode.REPROSTIM:
        _do_inject_reprostim_scans(ctx, path)
    elif ctx.inject_mode == InjectMode.QR:
        _do_inject_qr_scans(ctx, path)
    else:
        raise ValueError(f"Unsupported inject mode: {ctx.inject_mode}")


def _do_inject_dir(ctx: BiContext, path: str):
    """Process all ``*_scans.tsv`` files found directly inside a directory.

    Iterates over the immediate entries of *path*.  Regular files are passed
    to :func:`_do_inject_scans` (which filters for ``*_scans.tsv`` names).
    Subdirectories are recursed into only when ``ctx.recursive`` is ``True``.

    :param ctx: Processing context; ``ctx.recursive`` controls whether
        subdirectories are visited.
    :type ctx: BiContext
    :param path: Path to the directory to scan.
    :type path: str
    """

    if _is_ignored_path(ctx, path):
        logger.info(f"Ignoring scans dir     : {path}")
        return

    logger.info(f"Processing scans dir   : {path}")

    for entry in os.scandir(path):
        if entry.is_file():
            if is_scans_file(entry.path):
                _do_inject_scans(ctx, entry.path)
        elif entry.is_dir() and ctx.recursive:
            _do_inject_dir(ctx, entry.path)


def _get_assets_bids_dir():
    """Return the directory of the packaged BIDS assets (``assets/bids``).

    :returns: Directory holding the sample ``scans.json`` parts and
        ``events.json``.
    :rtype: importlib.abc.Traversable
    """
    return files("reprostim") / "assets" / "bids"


def _load_default_events_json() -> dict:
    """Load the packaged default BIDS ``events.json`` data-dictionary sample.

    The sample describes the columns of the QR codes ``_events.tsv`` files
    written by ``bids-qr-inject``.

    :returns: The ``events.json`` data dictionary.
    :rtype: dict
    """
    return json.loads((_get_assets_bids_dir() / "events.json").read_text())


def _load_default_scans_json(
    inject_mode: InjectMode = InjectMode.REPROSTIM,
) -> dict:
    """Load the packaged default BIDS ``scans.json`` data-dictionary sample.

    The sample is assembled by merging packaged parts from ``assets/bids/``
    in order: ``scans_base.json`` (external columns) followed by the part
    for ``inject_mode``:

    - :attr:`InjectMode.REPROSTIM`: ``scans_reprostim.json``
      (``bids-inject`` columns).
    - :attr:`InjectMode.QR`: ``scans_qr.json`` (``bids-qr-inject`` columns).

    Later parts override same-named fields from earlier ones.

    :param inject_mode: Injection mode selecting which columns to merge on
        top of the base part. Defaults to :attr:`InjectMode.REPROSTIM`.
    :type inject_mode: InjectMode
    :returns: Merged scans.json data dictionary.
    :rtype: dict
    """

    mode_parts = {
        InjectMode.REPROSTIM: "scans_reprostim.json",
        InjectMode.QR: "scans_qr.json",
    }
    parts = ["scans_base.json", mode_parts[InjectMode(inject_mode)]]

    assets_dir = _get_assets_bids_dir()
    merged: dict = {}
    for name in parts:
        merged.update(json.loads((assets_dir / name).read_text()))
    return merged


def _do_inject_bids_json(ctx: BiContext, file_name: str, default: dict) -> None:
    """Ensure ``<dataset_home>/<file_name>`` exists, created from *default*.

    - If the file doesn't exist yet, it is created from *default* verbatim.
    - If it exists and already has every top-level field from *default*,
      nothing is written.
    - If it exists but is missing one or more default fields, those fields
      (and only those — existing fields are left untouched) are appended
      and the file is rewritten.

    Honours ``ctx.dry_run``: when set, logs/reports what would change but
    writes nothing. An existing file that fails to parse as JSON is reported
    as an error (via ``ctx.summary``) and left untouched rather than
    overwritten or raised as an exception.

    :param ctx: Processing context; uses ``ctx.dataset_home``, ``ctx.dry_run``,
        ``ctx.out_func`` and ``ctx.summary``.
    :type ctx: BiContext
    :param file_name: Name of the JSON file in the dataset root.
    :type file_name: str
    :param default: Default content of the file.
    :type default: dict
    """
    json_path = os.path.join(ctx.dataset_home, file_name)

    if not os.path.lexists(json_path):
        if ctx.dry_run:
            msg = f"Would create {json_path}"
        else:
            with open(json_path, "w") as f:
                json.dump(default, f, indent=2)
                f.write("\n")
            msg = f"Created {json_path}"
        logger.info(msg)
        if ctx.out_func:
            ctx.out_func(f"[DRY-RUN] {msg}" if ctx.dry_run else msg)
        return

    try:
        with open(json_path) as f:
            existing = json.load(f)
    except json.JSONDecodeError as e:
        err_msg = f"Failed to parse {json_path}: {e}"
        logger.error(err_msg)
        ctx.summary.errors.append(err_msg)
        ctx.summary.n_errors += 1
        if ctx.out_func:
            ctx.out_func(f"ERROR: {err_msg}")
        return

    missing = {k: v for k, v in default.items() if k not in existing}
    if not missing:
        logger.debug(f"{json_path} already has all default fields")
        return

    field_list = ", ".join(sorted(missing))
    if ctx.dry_run:
        msg = f"Would add missing field(s) to {json_path}: {field_list}"
    else:
        existing.update(missing)
        with open(json_path, "w") as f:
            json.dump(existing, f, indent=2)
            f.write("\n")
        msg = f"Added missing field(s) to {json_path}: {field_list}"
    logger.info(msg)
    if ctx.out_func:
        ctx.out_func(f"[DRY-RUN] {msg}" if ctx.dry_run else msg)


def _do_inject_scans_json(ctx: BiContext) -> None:
    """Ensure ``<dataset_home>/scans.json`` exists and has every default field.

    The default is the packaged sample for ``ctx.inject_mode``, see
    :func:`_load_default_scans_json`. Missing fields are added to an existing
    file, see :func:`_do_inject_bids_json`.

    :param ctx: Processing context.
    :type ctx: BiContext
    """
    _do_inject_bids_json(ctx, "scans.json", _load_default_scans_json(ctx.inject_mode))


def _do_inject_events_json(ctx: BiContext) -> None:
    """Ensure ``<dataset_home>/events.json`` exists and has every default field.

    The default is the packaged sample, see :func:`_load_default_events_json`.
    Missing fields are added to an existing file, see
    :func:`_do_inject_bids_json`.

    :param ctx: Processing context.
    :type ctx: BiContext
    """
    _do_inject_bids_json(ctx, "events.json", _load_default_events_json())


def _do_inject_all(ctx: BiContext, paths: List[str]):
    """Dispatch injection across a mixed list of file and directory paths.

    First ensures ``<dataset_home>/scans.json`` exists and has every default
    field (see :func:`_do_inject_scans_json`) and, in QR mode, that
    ``<dataset_home>/events.json`` exists (see :func:`_do_inject_events_json`).
    Then, for each entry in
    *paths*: regular files are forwarded to :func:`_do_inject_scans`;
    directories are forwarded to :func:`_do_inject_dir` (which honours
    ``ctx.recursive``); anything else is logged as a warning and skipped.

    :param ctx: Processing context propagated to all subordinate calls.
    :type ctx: BiContext
    :param paths: Sequence of file or directory paths supplied by the caller.
    :type paths: List[str]
    """
    _do_inject_scans_json(ctx)
    if ctx.inject_mode == InjectMode.QR:
        _do_inject_events_json(ctx)

    # iterate over paths and depending on whether it's a file or directory,
    # process accordingly
    for path in paths:
        if os.path.isfile(path):
            _do_inject_scans(ctx, path)
        elif os.path.isdir(path):
            _do_inject_dir(ctx, path)
        else:
            logger.warning(f"Skipping invalid path: {path}")


####################################################################
# Public API
####################################################################


def _check_annex_hooks(ctx: BiContext) -> None:
    """Warn when the dataset is a git-annex repo without the reprostim annex hooks.

    :param ctx: Processing context.
    :type ctx: BiContext
    """
    if ctx.dry_run:
        return
    if not is_annex_dataset(ctx.dataset_home):
        return
    # check if at least one scenario is installed, if not, warn the user
    # to install the hooks
    installed = get_installed_scenarios(ctx.dataset_home)
    if installed & {Scenario.NO_ACTION, Scenario.VIDEOS_CURATION}:
        return

    msg = (
        f"dataset {ctx.dataset_home!r} is a git-annex repository without the "
        f"'{Scenario.VIDEOS_CURATION.value}' hook: "
        f"Run 'reprostim setup-annex-hooks -d {ctx.dataset_home}' to create a hook"
    )
    logger.warning(msg)
    if ctx.out_func:
        ctx.out_func(f"WARNING: {msg}")


def do_main(
    inject_mode: InjectMode,
    paths: List[str],
    videos_tsv: str,
    dataset_home: str,
    recursive: bool,
    match: str,
    buffer_before: str,
    buffer_after: str,
    buffer_policy: str,
    time_offset: float,
    qr: str,
    layout: str,
    reprostim_timezone: str,
    bids_timezone: str,
    dry_run: bool,
    overwrite: str,
    lock: bool,
    verbose: bool,
    out_func: Callable,
    metadata_only: bool = False,
    ignore_paths: Optional[List[str]] = None,
) -> int:
    """Main entry point for the bids-inject command.

    Orchestrates loading of videos.tsv, discovery of ``*_scans.tsv`` files,
    per-scan matching, slicing, and injection.

    :param inject_mode: Injection mode selecting which kind of data is
        injected: ``'reprostim'`` (media slices and their ``_scans.tsv``
        rows, ``bids-inject``) or ``'qr'`` (QR code-based timing metadata,
        ``bids-qr-inject``). Accepts an :class:`InjectMode` or its string
        value.
    :type inject_mode: InjectMode
    :param paths: List of file or directory paths from the CLI ``PATHS`` argument.
    :type paths: List[str]
    :param videos_tsv: Path to ``videos.tsv`` produced by ``video-audit``.
        Video file paths inside the TSV are resolved relative to this file's location.
    :type videos_tsv: str
    :param dataset_home: Home directory of the BIDS dataset being injected into
        (e.g. contains ``scans.json``). Defaults to the current directory.
    :type dataset_home: str
    :param recursive: When ``True``, recurse into subdirectories when searching
        for ``*_scans.tsv`` files.
    :type recursive: bool
    :param match: Regular expression matched against the ``filename`` field of
        each :class:`ScanRecord`. Only matching records are processed; others
        are skipped. Default ``'.*'`` matches every record.
    :type match: str
    :param buffer_before: Extra video to include before scan onset.
        Accepts seconds (e.g. ``'10'``) or ISO 8601 duration (e.g. ``'PT10S'``).
    :type buffer_before: str
    :param buffer_after: Extra video to include after scan end.
        Accepts seconds (e.g. ``'10'``) or ISO 8601 duration (e.g. ``'PT10S'``).
    :type buffer_after: str
    :param buffer_policy: ``'strict'`` to error when buffers exceed video
        boundaries; ``'flexible'`` to trim them instead.
    :type buffer_policy: str
    :param time_offset: Clock offset in seconds added to ``acq_time`` values
        after timezone normalisation.
    :type time_offset: float
    :param qr: QR timing refinement mode: ``'none'``, ``'auto'``,
        ``'embed-existing'``, or ``'parse'``.
    :type qr: str
    :param layout: Output placement layout: ``'nearby'`` or ``'top-stimuli'``.
    :type layout: str
    :param reprostim_timezone: Timezone for naive ReproStim timestamps in
        ``videos.tsv``. Use ``'local'`` for the OS timezone or an IANA name
        (e.g. ``'America/New_York'``).
    :type reprostim_timezone: str
    :param bids_timezone: Timezone for naive BIDS ``acq_time`` values.
        Use ``'local'`` or an IANA name.
    :type bids_timezone: str
    :param dry_run: When ``True``, resolve matches and print planned actions
        but skip ``split-video`` and all file writes.
    :type dry_run: bool
    :param lock: When ``True`` (default), acquire the advisory file lock
        before reading ``videos.tsv``. When ``False``, skip the lock
        (dirty-read mode) — useful when the lock file is owned by a
        different OS user.
    :type lock: bool
    :param layout: Output file placement layout: ``'nearby'`` places the output
        next to the NIfTI in the same BIDS datatype folder; ``'top-stimuli'``
        places it under a ``stimuli/`` directory at the BIDS root, mirroring
        the subject/session/datatype hierarchy.
    :type layout: str
    :param overwrite: Policy for existing output files: ``'skip'`` (default)
        skips the scan, ``'force'`` removes existing file/symlink then
        re-injects, ``'always'`` runs split-video as-is without an existence
        check, ``'error'`` treats existing output as an error.
    :type overwrite: str
    :param verbose: When ``True``, emit verbose progress output.
    :type verbose: bool
    :param out_func: Callable used for user-facing output (e.g. ``click.echo``).
    :type out_func: Callable
    :param metadata_only: When ``True``, refresh ``_scans.tsv``/``scans.json``
        annotations for already-generated media without touching the
        ``.mkv``/sidecar ``.json`` (see inject-spec.md Metadata-Only Mode).
    :type metadata_only: bool
    :param ignore_paths: Paths/glob patterns (relative to ``dataset_home``) to
        skip: scans files, directories or individual scan records. Ignoring a
        directory ignores everything under it.
    :type ignore_paths: Optional[List[str]]
    :returns: Exit code — ``0`` on success, non-zero on error.
    :rtype: int
    """
    if not os.path.isdir(dataset_home):
        err_msg = (
            f"--dataset path does not exist or is not a directory: {dataset_home!r}"
        )
        logger.error(err_msg)
        if out_func:
            out_func(f"ERROR: {err_msg}")
        return 1

    ctx: BiContext = BiContext(
        dataset_home=dataset_home,
        inject_mode=InjectMode(inject_mode),
        dry_run=dry_run,
        recursive=recursive,
        match=match,
        ignore_paths=list(ignore_paths or []),
        videos_tsv=videos_tsv,
        time_offset=time_offset,
        qr=QrMode(qr),
        buffer_before=buffer_before,
        buffer_after=buffer_after,
        buffer_policy=buffer_policy,
        layout=LayoutMode(layout),
        overwrite=OverwriteMode(overwrite),
        reprostim_timezone=reprostim_timezone,
        bids_timezone=bids_timezone,
        lock=lock,
        verbose=verbose,
        out_func=out_func,
        metadata_only=metadata_only,
    )

    _check_annex_hooks(ctx)
    _do_inject_all(ctx, paths)

    s = ctx.summary
    prefix = "[DRY-RUN] " if dry_run else ""
    summary_line = (
        f"{prefix}{s.n_processed} processed, "
        f"{s.n_injected} injected, "
        f"{s.n_skipped} skipped, "
        f"{s.n_errors} errors"
    )
    logger.debug(summary_line)
    if out_func:
        out_func(summary_line)
        if verbose and s.errors:
            out_func("Errors:")
            for i, err in enumerate(s.errors, 1):
                out_func(f"  [{i}] {err}")

    return 1 if s.n_errors > 0 else 0
