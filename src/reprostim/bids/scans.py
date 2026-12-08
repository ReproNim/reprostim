# SPDX-FileCopyrightText: 2020-2026 ReproNim ReproStim Team <reprostim@repronim.org>
#
# SPDX-License-Identifier: MIT

"""
BIDS ``_scans.tsv`` model: basic structures and APIs shared by the
``bids-inject`` and ``bids-qr-inject`` tools.

See .ai/bids/inject-spec.md for the full specification.
"""

import contextlib
import csv
import io
import json
import logging
import os
import re
from datetime import datetime, timedelta, tzinfo
from enum import Enum
from typing import List, Optional, Tuple

from pydantic import BaseModel, Field

from reprostim.bids.dt import (
    dt_bids_to_reprostim,
    dt_parse_bids,
    dt_parse_dicom_time,
    dt_time_to_sec,
)

# initialize the logger
logger = logging.getLogger(__name__)
logger.debug(f"name={__name__}")

# Try to import datalad-fuse, but don't require it
try:
    from datalad_fuse.fsspec import FsspecAdapter

    DATALAD_FUSE_AVAILABLE = True
except ImportError:
    DATALAD_FUSE_AVAILABLE = False
    FsspecAdapter = None

logger.debug(
    "datalad-fuse available: FsspecAdapter enabled for annexed file I/O"
    if DATALAD_FUSE_AVAILABLE
    else "datalad-fuse not available: using plain file I/O"
)


####################################################################
# Enumerations
####################################################################


class InjectMode(str, Enum):
    """Injection mode selecting which kind of data is injected into BIDS.

    - ``REPROSTIM``: inject ReproStim media (video/audio) slices and their
      ``_scans.tsv`` rows (``bids-inject``).
    - ``QR``: inject QR code-based timing metadata into the ReproStim media
      rows (``bids-qr-inject``).
    """

    REPROSTIM = "reprostim"
    QR = "qr"


class ScanRecordKind(str, Enum):
    """Classification of a ``_scans.tsv`` row's ``filename`` by file type.

    Distinguishes NIfTI acquisition rows (compressed/uncompressed) from
    dedicated ReproStim media rows (Output A, see inject-spec.md Output D)
    and any other/unrecognized row type (e.g. a future
    ``_events.tsv``/``_physio.tsv``). Computed once, from a raw filename, via
    :func:`calc_scan_record_kind` — see :attr:`ScanRecord.kind`. Replaces the
    earlier ad hoc ``_is_media_row(filename)`` boolean check with a single,
    inspectable classification reused everywhere a row's type matters.
    """

    NIFTI_GZ = "nifti_gz"
    NIFTI = "nifti"
    REPROSTIM_VIDEO = "reprostim_video"
    REPROSTIM_AUDIO = "reprostim_audio"
    REPROSTIM_AUDIOVIDEO = "reprostim_audiovideo"
    UNKNOWN = "unknown"

    @property
    def is_reprostim_media(self) -> bool:
        """``True`` for any of the three ReproStim media row kinds."""
        return self in (
            ScanRecordKind.REPROSTIM_VIDEO,
            ScanRecordKind.REPROSTIM_AUDIO,
            ScanRecordKind.REPROSTIM_AUDIOVIDEO,
        )

    @property
    def is_nifti(self) -> bool:
        """``True`` for either NIfTI variant (compressed or uncompressed)."""
        return self in (ScanRecordKind.NIFTI_GZ, ScanRecordKind.NIFTI)


####################################################################
# Data models
####################################################################


class ScanMetadata(BaseModel):
    """Duration-relevant fields from a BIDS JSON sidecar file.

    Only the four fields required for scan-duration computation are promoted to
    typed attributes; every other key present in the JSON sidecar is stored
    verbatim in :attr:`extra`.

    Duration is resolved in priority order (see spec):

    1. ``FrameAcquisitionDuration`` (ms) — most reliable when present.
    2. ``AcquisitionTime`` array — ``(last - first + TR)`` seconds where
       ``TR = AcquisitionTime[1] - AcquisitionTime[0]``.
    3. ``RepetitionTime`` (s) × ``NumberOfVolumes``.
    """

    TaskName: Optional[str] = Field(
        default=None,
        description="Name of the task performed during the acquisition "
        "(BIDS TaskName field).",
    )
    FrameAcquisitionDuration: Optional[float] = Field(
        default=None,
        description="Total frame acquisition duration in milliseconds (DICOM tag).",
    )
    AcquisitionTime: Optional[List[str]] = Field(
        default=None,
        description="Per-volume acquisition times in seconds since midnight.",
    )
    RepetitionTime: Optional[float] = Field(
        default=None,
        description="Repetition time (TR) in seconds.",
    )
    NumberOfVolumes: Optional[int] = Field(
        default=None,
        description="Number of volumes; may come from NIfTI header or JSON sidecar.",
    )
    extra: dict = Field(
        default_factory=dict,
        repr=False,
        description="All remaining sidecar keys not used for duration computation.",
    )


class ScanRecord(BaseModel):
    """A single row from a BIDS _scans.tsv file with optionally expanded metadata."""

    filename: str = Field(
        ..., description="Relative path to NIfTI within subject/session dir"
    )
    acq_time: str = Field(..., description="ISO 8601 acquisition start datetime")
    duration: Optional[float] = Field(
        default=None,
        description="Wallclock duration of the recording in seconds, optional.",
    )
    kind: ScanRecordKind = Field(
        default=ScanRecordKind.UNKNOWN,
        description="Classification of this row's filename (NIfTI vs. ReproStim "
        "media vs. other). Computed once via calc_scan_record_kind(filename) "
        "when a ScanRecord is parsed/built — not auto-recomputed if filename "
        "changes afterwards.",
    )
    extra: dict = Field(
        default_factory=dict,
        description="All remaining columns from the TSV row as key/value pairs",
    )
    metadata: Optional[ScanMetadata] = Field(
        default=None,
        description="Parsed BIDS JSON sidecar metadata for this scan record.",
    )
    duration_sec: Optional[float] = Field(
        default=None,
        description="Scan duration in seconds, computed from sidecar metadata.",
    )
    # reprostim_* annotation columns — read from _scans.tsv when present (prior run),
    # written back after successful injection.
    reprostim_path: Optional[str] = Field(
        default=None,
        description="Path to source .mkv file relative to videos.tsv location.",
    )
    reprostim_offset: Optional[float] = Field(
        default=None,
        description="Offset of the buffer-segment start into the source video, "
        "in seconds.",
    )
    reprostim_buffer_before: Optional[float] = Field(
        default=None,
        description="Actual buffer prepended before scan onset, in seconds.",
    )
    reprostim_buffer_after: Optional[float] = Field(
        default=None,
        description="Actual buffer appended after scan end, in seconds.",
    )
    qr_count: Optional[int] = Field(
        default=None,
        description="Number of unique QR code records found in the recording.",
    )
    qr_first_trigger_offset: Optional[float] = Field(
        default=None,
        description="Seconds from the recording start to the QR code with the "
        "first 'trigger' event.",
    )
    qr_first_trigger_abstime: Optional[str] = Field(
        default=None,
        description="Clock time (no date) parsed from the QR code when the "
        "first 'trigger' event was received.",
    )
    reprostim_isotime_start: Optional[str] = Field(
        default=None,
        description="ISO 8601 time of the original video file the recording "
        "was cut from.",
    )
    video_duration: Optional[float] = Field(
        default=None, description="Duration of the media file in seconds."
    )
    video_framecount: Optional[int] = Field(
        default=None, description="Number of video frames."
    )


class ScansModel(BaseModel):
    """Parsed representation of a single BIDS ``*_scans.tsv`` file."""

    path: str = Field(
        ..., description="Absolute or relative path to the ``*_scans.tsv`` file"
    )
    records: List[ScanRecord] = Field(
        default_factory=list,
        description="Ordered list of scan records parsed from the file",
    )
    orig_content: Optional[str] = Field(
        None, repr=False, description="Raw content of the original ``*_scans.tsv`` file"
    )


####################################################################
# Internal API
####################################################################


# Specify ordered list of basic _scans.tsv columns used by bids-inject tool
BASIC_COLS = ["filename", "acq_time", "duration"]

# Ordered list of reprostim_* annotation columns read from and written to _scans.tsv.
REPROSTIM_COLS = [
    "reprostim_path",
    "reprostim_offset",
    "reprostim_buffer_before",
    "reprostim_buffer_after",
    "reprostim_isotime_start",
    "video_duration",
    "video_framecount",
]

QR_COLS = [
    "qr_count",
    "qr_first_trigger_offset",
    "qr_first_trigger_abstime",
]


def _parse_bids_float(value: Optional[str]) -> Optional[float]:
    """Parse an optional TSV cell as float, returning ``None`` for ``'n/a'`` or absent.

    :param value: Raw cell string from a TSV row, or ``None`` when the column
        was not present in the file.
    :type value: Optional[str]
    :returns: Parsed float, or ``None``.
    :rtype: Optional[float]
    """
    return float(value) if value and value != "n/a" else None


def _parse_bids_int(value: Optional[str]) -> Optional[int]:
    """Parse an optional TSV cell as int, returning ``None`` for ``'n/a'`` or absent.

    :param value: Raw cell string, or ``None`` if the column is absent.
    :returns: Parsed integer, or ``None``.
    :rtype: Optional[int]
    """
    return int(value) if value and value != "n/a" else None


def _parse_bids_str(value: Optional[str]) -> Optional[str]:
    """Return a TSV cell string as-is, or ``None`` for ``'n/a'`` or absent.

    :param value: Raw cell string from a TSV row, or ``None`` when the column
        was not present in the file.
    :type value: Optional[str]
    :returns: The string value, or ``None``.
    :rtype: Optional[str]
    """
    return value if value and value != "n/a" else None


def _format_bids_str(value) -> str:
    """Serialise a field value to a TSV cell string, using ``'n/a'`` for ``None``.

    A ``datetime`` is written as ISO 8601 and a ``dict`` as compact JSON, which
    escapes tabs and newlines so it fits in one cell. Anything else is
    converted with ``str()``.

    :param value: Value to serialise.
    :returns: String representation, or ``'n/a'`` when *value* is ``None``.
    :rtype: str
    """
    if value is None:
        return "n/a"
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return json.dumps(value, separators=(",", ":"))
    return str(value)


def _get_mode_cols(inject_mode: InjectMode) -> List[str]:
    """Return the ordered annotation columns owned by *inject_mode*.

    :param inject_mode: Injection mode (or its string value).
    :type inject_mode: InjectMode
    :returns: Ordered list of ``_scans.tsv`` column names filled by the mode.
    :rtype: List[str]
    """

    _cols_map = {
        InjectMode.REPROSTIM: REPROSTIM_COLS,
        InjectMode.QR: QR_COLS,
    }

    return _cols_map[InjectMode(inject_mode)]


# Matches the Output A media filename suffix, e.g.
# "..._recording-reprostim_audiovideo.mkv". Capture group 1 ("video" / "audio"
# / "audiovideo") maps directly onto the ScanRecordKind.REPROSTIM_* values.
_MEDIA_FILENAME_RE = re.compile(
    r"_recording-reprostim_(video|audio|audiovideo)(__\S+?)?\.mkv$"
)


def calc_scan_record_kind(filename: str) -> ScanRecordKind:
    """Classify a ``_scans.tsv`` ``filename`` value into a :class:`ScanRecordKind`.

    Backs :attr:`ScanRecord.kind`. Dedicated ReproStim media rows (the
    injected ``.mkv`` files, see inject-spec.md Output A/D) are excluded from
    the main per-acquisition processing loop (via ``kind.is_reprostim_media``)
    and are only ever touched via the insert-or-update mechanism, keyed by
    this same filename.

    :param filename: ``filename`` column value of a :class:`ScanRecord`.
    :type filename: str
    :returns: The row's classification.
    :rtype: ScanRecordKind
    """

    if filename.endswith(".nii.gz"):
        return ScanRecordKind.NIFTI_GZ
    if filename.endswith(".nii"):
        return ScanRecordKind.NIFTI

    m = _MEDIA_FILENAME_RE.search(filename)
    if m:
        return ScanRecordKind(f"reprostim_{m.group(1)}")
    return ScanRecordKind.UNKNOWN


@contextlib.contextmanager
def open_dataset_file(path: str, encoding: str = "utf-8", newline=None):
    """Open a BIDS text file for reading, routing through FsspecAdapter when available.

    When :mod:`datalad_fuse` is installed the file is opened via
    ``FsspecAdapter`` so that git-annex–managed files (e.g. ``_scans.tsv``
    sidecars, JSON sidecars) can be read without a local fetch.  Falls back to
    a plain :func:`open` call when the package is not present.

    The adapter is read-only; callers that need to *write* a file (e.g.
    :func:`save_scans_model`) use a plain :func:`open` call directly.

    :param path: Path to the file to open.
    :type path: str
    :param encoding: Text encoding, forwarded to :class:`io.TextIOWrapper` or
        :func:`open`.
    :type encoding: str
    :param newline: Newline handling forwarded to :class:`io.TextIOWrapper` or
        :func:`open`.  Pass ``""`` when the caller handles line endings itself
        (e.g. :mod:`csv`).
    """
    f = None
    raw = None
    if DATALAD_FUSE_AVAILABLE:
        try:
            adapter = FsspecAdapter(os.path.dirname(path), caching=False)
            raw = adapter.open(path)
            f = io.TextIOWrapper(raw, encoding=encoding, newline=newline)
            logger.debug(f"Opened via FsspecAdapter: {path}")
        except Exception as e:
            logger.debug(
                f"FsspecAdapter failed ({e}); falling back to plain open: {path}"
            )
            if raw is not None:
                try:
                    raw.close()
                except Exception:
                    pass
            raw = None

    if f is None:
        with open(path, encoding=encoding, newline=newline) as f:
            yield f
    else:
        try:
            yield f
        finally:
            f.close()


def _calc_sidecar_json(sr: ScanRecord) -> Optional[str]:
    """Derive a scan record's JSON sidecar filename from its ``filename`` and ``kind``.

    Sidecar naming follows the same convention as the record's own file
    extension:

    - NIfTI rows (``NIFTI_GZ``/``NIFTI``) — standard BIDS convention: the
      NIfTI extension (``.nii.gz`` or ``.nii``) is replaced by ``.json``
      (e.g. ``*_bold.nii.gz`` -> ``*_bold.json``).
    - ReproStim media rows (``REPROSTIM_VIDEO``/``REPROSTIM_AUDIO``/
      ``REPROSTIM_AUDIOVIDEO``) — the ``.mkv`` extension is replaced by
      ``.json`` (see inject-spec.md Output B).
    - ``UNKNOWN`` — no sidecar naming convention is known; returns ``None``.

    :param sr: Scan record whose JSON sidecar filename to derive.
    :type sr: ScanRecord
    :returns: Sidecar filename, relative in the same way as
        :attr:`ScanRecord.filename`, or ``None`` when *sr*'s ``kind`` has no
        known sidecar naming convention.
    :rtype: Optional[str]
    """
    filename = sr.filename
    if sr.kind == ScanRecordKind.NIFTI_GZ:
        return filename[: -len(".nii.gz")] + ".json"
    if sr.kind == ScanRecordKind.NIFTI:
        return filename[: -len(".nii")] + ".json"
    if sr.kind.is_reprostim_media:
        return filename[: -len(".mkv")] + ".json"

    logger.warning(f"Cannot derive JSON sidecar path from: {filename}")
    return None


def parse_scan_metadata(
    model: ScansModel, record: ScanRecord
) -> Optional[ScanMetadata]:
    """Parse BIDS JSON sidecar metadata for a given scan record.

    Locates the JSON sidecar via :func:`_calc_sidecar_json`, resolved
    relative to the directory containing the ``*_scans.tsv`` file.

    The four duration-relevant keys (``FrameAcquisitionDuration``,
    ``AcquisitionTime``, ``RepetitionTime``, ``NumberOfVolumes``) are
    mapped to typed fields on :class:`ScanMetadata`; all remaining keys are
    stored verbatim in :attr:`ScanMetadata.extra`.

    :param model: Parent :class:`ScansModel` whose ``path`` is used to
        resolve the sidecar location.
    :type model: ScansModel
    :param record: Scan record whose JSON sidecar to parse.
    :type record: ScanRecord
    :returns: Parsed :class:`ScanMetadata` when the sidecar exists and can
        be read, ``None`` otherwise.
    :rtype: Optional[ScanMetadata]
    """
    if not record.kind.is_nifti:
        logger.warning(f"Skipping non-NIfTI scan record: {record.filename}")
        return None

    json_name = _calc_sidecar_json(record)
    if json_name is None:
        logger.warning(f"Cannot derive JSON sidecar path for: {record.filename}")
        return None

    scans_dir = os.path.dirname(os.path.abspath(model.path))
    json_path = os.path.join(scans_dir, json_name)

    if not os.path.isfile(json_path):
        logger.warning(f"JSON sidecar not found: {json_path}")
        return None

    with open_dataset_file(json_path) as f:
        data = json.load(f)

    # Per-volume AcquisitionTime array lives under time.samples, not at the
    # top level (which holds only the first volume's time as a plain string).
    acq_time_list: Optional[List[str]] = (
        data.get("time", {}).get("samples", {}).get("AcquisitionTime")
    )

    known_keys = {
        "TaskName",
        "FrameAcquisitionDuration",
        "RepetitionTime",
        "NumberOfVolumes",
    }
    return ScanMetadata(
        TaskName=data.get("TaskName"),
        FrameAcquisitionDuration=data.get("FrameAcquisitionDuration"),
        AcquisitionTime=acq_time_list,
        RepetitionTime=data.get("RepetitionTime"),
        NumberOfVolumes=data.get("NumberOfVolumes"),
        extra={k: v for k, v in data.items() if k not in known_keys},
    )


def parse_scans_model(
    path: str, inject_mode: InjectMode = InjectMode.REPROSTIM
) -> ScansModel:
    """Parse a ``*_scans.tsv`` file and return a :class:`ScansData` instance.

    Reads a tab-separated BIDS scans file. The columns ``filename`` and
    ``acq_time`` are required. ``duration`` is optional and parsed as float;
    absent/``'n/a'``/empty values become ``None``. Each record's ``kind`` is
    computed once here, from its raw ``filename``, via
    :func:`calc_scan_record_kind`.

    Annotation columns owned by *inject_mode* (see :func:`_get_mode_cols`)
    are managed by the model and excluded from :attr:`ScanRecord.extra`;
    all other non-basic columns, including those owned by other modes, are
    kept verbatim in :attr:`ScanRecord.extra` so they round-trip unchanged.

    :param path: Absolute or relative path to a ``*_scans.tsv`` file.
    :type path: str
    :param inject_mode: Injection mode whose annotation columns are managed.
        Defaults to :attr:`InjectMode.REPROSTIM`.
    :type inject_mode: InjectMode
    :returns: Parsed scans data containing the file path and one
        :class:`ScanRecord` per data row.
    :rtype: ScansModel
    :raises FileNotFoundError: If *path* does not exist.
    :raises KeyError: If a required column (``filename`` or ``acq_time``) is
        missing from the TSV header.
    """
    _known = set(BASIC_COLS) | set(_get_mode_cols(inject_mode))

    records: List[ScanRecord] = []
    raw_content: Optional[str] = None
    # cache file content
    with open_dataset_file(path, newline="") as f:
        raw_content = f.read()

    reader = csv.DictReader(io.StringIO(raw_content), delimiter="\t")
    for row in reader:
        records.append(
            ScanRecord(
                filename=row["filename"],
                acq_time=row["acq_time"],
                duration=_parse_bids_float(row.get("duration")),
                kind=calc_scan_record_kind(row["filename"]),
                extra={k: v for k, v in row.items() if k not in _known},
                reprostim_path=_parse_bids_str(row.get("reprostim_path")),
                reprostim_offset=_parse_bids_float(row.get("reprostim_offset")),
                reprostim_buffer_before=_parse_bids_float(
                    row.get("reprostim_buffer_before")
                ),
                reprostim_buffer_after=_parse_bids_float(
                    row.get("reprostim_buffer_after")
                ),
                qr_count=_parse_bids_int(row.get("qr_count")),
                qr_first_trigger_offset=_parse_bids_float(
                    row.get("qr_first_trigger_offset")
                ),
                qr_first_trigger_abstime=_parse_bids_str(
                    row.get("qr_first_trigger_abstime")
                ),
                reprostim_isotime_start=_parse_bids_str(
                    row.get("reprostim_isotime_start")
                ),
                video_duration=_parse_bids_float(row.get("video_duration")),
                video_framecount=_parse_bids_int(row.get("video_framecount")),
            )
        )
    logger.debug(f"Parsed {len(records)} scan records from: {path}")
    return ScansModel(path=path, records=records, orig_content=raw_content)


def save_scans_model(
    model: ScansModel, inject_mode: InjectMode = InjectMode.REPROSTIM
) -> None:
    """Write :class:`ScansModel` records back to the ``*_scans.tsv`` file.

    Derives column order from the already-parsed model data: ``filename`` and
    ``acq_time`` first, then any extra columns (in their original order from
    :attr:`ScanRecord.extra`), then the annotation columns owned by
    *inject_mode* (see :func:`_get_mode_cols`) appended on the right.  Only
    the owned columns are written from :class:`ScanRecord` fields; columns
    owned by other modes are written verbatim from :attr:`ScanRecord.extra`.
    ``None`` field values are serialised as ``'n/a'`` via
    :func:`_format_bids_str`.

    The content is serialised in memory first and compared against
    :attr:`ScansModel.orig_content`; if identical, the write is skipped
    entirely, so an unchanged file (including a git-annex symlink) is left
    untouched.  After a successful write, :attr:`ScansModel.orig_content` is
    updated to the new content, so saving the same model again is a no-op.
    A model with no ``orig_content`` (e.g. not loaded via
    :func:`parse_scans_model`) is always written.

    :param model: Scans model to persist.  :attr:`~ScansModel.path` must be
        writable, or removable if it is a read-only git-annex symlink.
    :type model: ScansModel
    :param inject_mode: Injection mode whose annotation columns are written
        from record fields. Must match the mode the model was parsed with.
        Defaults to :attr:`InjectMode.REPROSTIM`.
    :type inject_mode: InjectMode
    """
    mode_cols = _get_mode_cols(inject_mode)
    # Derive extra column names from the first record (order preserved by dict).
    extra_cols = list(model.records[0].extra.keys()) if model.records else []
    fieldnames = BASIC_COLS + extra_cols + [c for c in mode_cols if c not in extra_cols]

    rows = []
    for record in model.records:
        row = {
            "filename": record.filename,
            "acq_time": record.acq_time,
            "duration": _format_bids_str(record.duration),
            **record.extra,
            **{c: _format_bids_str(getattr(record, c)) for c in mode_cols},
        }
        rows.append(row)

    # first serialize content to str
    out_str = io.StringIO(newline="")
    writer = csv.DictWriter(
        out_str,
        fieldnames=fieldnames,
        delimiter="\t",
        extrasaction="ignore",
        lineterminator="\n",
    )
    writer.writeheader()
    writer.writerows(rows)

    # skip the write if content is unchanged:
    new_content = out_str.getvalue()
    if new_content == model.orig_content:
        logger.debug(
            f"Skip saving {len(rows)} scan records to: {model.path} as "
            f"nothing to update"
        )
        return

    # `_scans.tsv` can itself be annexed (a DataLad dataset may annex any file
    # by .gitattributes policy, not only large binaries), in which case it is
    # a read-only symlink into .git/annex/objects/ and a plain open(..., "w")
    # raises PermissionError. Since this function always rewrites the entire
    # file's content, remove any existing file/symlink first — os.remove()
    # unlinks the symlink without touching the annex object — mirroring the
    # --overwrite force remedy used for Output A/B media files.
    if os.path.lexists(model.path):
        os.remove(model.path)

    with open(model.path, "w", newline="", encoding="utf-8") as f:
        f.write(new_content)

    # also update content in model after file saved
    model.orig_content = new_content

    logger.debug(f"Saved {len(rows)} scan records to: {model.path}")


def is_scans_file(path: str) -> bool:
    """Check if the given path points to a BIDS ``*_scans.tsv`` file.

    Returns ``True`` only when *path* refers to an existing regular file
    whose name ends with ``_scans.tsv``.

    :param path: Path to test.
    :type path: str
    :returns: ``True`` if *path* is an existing ``*_scans.tsv`` file,
        ``False`` otherwise.
    :rtype: bool
    """
    return os.path.isfile(path) and path.endswith("_scans.tsv")


def upsert_media_row(scans: ScansModel, media_record: ScanRecord) -> None:
    """Insert or update the dedicated media row for an injected media file.

    Looks up an existing record in ``scans.records`` whose ``filename``
    equals ``media_record.filename`` (see inject-spec.md Output D /
    "Insert-or-update (idempotency) and sort order"). If found, it is
    replaced in place so re-running injection over an already-annotated file
    updates rather than duplicates the row; otherwise *media_record* is
    appended.

    :param scans: Parsed scans model to update in place.
    :type scans: ScansModel
    :param media_record: Dedicated media row to insert or update with.
    :type media_record: ScanRecord
    """
    for i, existing in enumerate(scans.records):
        if existing.filename == media_record.filename:
            scans.records[i] = media_record
            return
    scans.records.append(media_record)


def calc_scan_duration_sec(record: ScanRecord) -> Optional[float]:
    """Calculate scan duration in seconds from a :class:`ScanRecord`.

    Resolution follows the priority order defined in the spec:

    1. ``duration`` from ``_scans.tsv`` when provided.
    2. ``FrameAcquisitionDuration`` (ms) — most reliable; divided by 1000.
    3. ``AcquisitionTime`` array of DICOM TM strings —
       ``(t_last − t_first) + TR`` where ``TR = t_times[1] − t_times[0]``.
       Requires at least two elements.
    4. ``RepetitionTime`` (s) × ``NumberOfVolumes``.

    Returns ``None`` and logs a warning when none of the four sources are
    available or sufficient.

    :param record: Scan record with optional metadata and/or ``duration``.
    :type record: ScanRecord
    :returns: Scan duration in seconds, or ``None`` if it cannot be determined.
    :rtype: Optional[float]
    """

    # Priority 1: duration specified in _scans.tsv
    if record.duration is not None:
        logger.debug(
            f"Duration from scans.tsv: {record.duration:.3f} s" f" ({record.filename})"
        )
        return record.duration

    md = record.metadata
    if md is None:
        logger.warning(f"No metadata available for: {record.filename}")
        return None

    # Priority 2: FrameAcquisitionDuration (ms → seconds)
    if md.FrameAcquisitionDuration is not None:
        duration = md.FrameAcquisitionDuration / 1000.0
        logger.debug(
            f"Duration from FrameAcquisitionDuration: {duration:.3f} s"
            f" ({record.filename})"
        )
        return duration

    # Priority 3: AcquisitionTime array — (t_last - t_first) + TR
    if md.AcquisitionTime is not None and len(md.AcquisitionTime) >= 2:
        times = [dt_time_to_sec(dt_parse_dicom_time(s)) for s in md.AcquisitionTime]
        tr = times[1] - times[0]
        duration = times[-1] - times[0] + tr
        logger.debug(
            f"Duration from AcquisitionTime array: {duration:.3f} s"
            f" (TR={tr:.3f} s, {record.filename})"
        )
        return duration

    # Priority 4: RepetitionTime × NumberOfVolumes
    if md.RepetitionTime is not None and md.NumberOfVolumes is not None:
        duration = md.RepetitionTime * md.NumberOfVolumes
        logger.debug(
            f"Duration from RepetitionTime × NumberOfVolumes: {duration:.3f} s"
            f" ({record.filename})"
        )
        return duration

    logger.warning(f"Cannot determine scan duration for: {record.filename}")
    return None


def calc_scan_start_end_ts(
    record: ScanRecord,
    time_offset: float = 0.0,
    reprostim_tz: Optional[tzinfo] = None,
    bids_tz: Optional[tzinfo] = None,
) -> Optional[Tuple[datetime, datetime]]:
    """Calculate scan start and end timestamps from a :class:`ScanRecord`.

    Parses :attr:`ScanRecord.acq_time` as the scan start datetime, applies
    timezone conversion from BIDS domain to ReproStim domain (when
    *reprostim_tz* and *bids_tz* are provided), optionally applies
    *time_offset*, then derives the end timestamp from
    :attr:`ScanRecord.duration_sec`.

    Both timestamps are returned as naive :class:`datetime.datetime` objects
    in the ReproStim timezone, matching the convention used in ``videos.tsv``.

    Returns ``None`` when :attr:`ScanRecord.duration_sec` is ``None``.

    :param record: Scan record with ``acq_time`` and ``duration_sec`` populated.
    :type record: ScanRecord
    :param time_offset: Clock offset in seconds added to the start timestamp.
        Defaults to ``0.0``.
    :type time_offset: float
    :param reprostim_tz: ReproStim capture machine timezone
        (from ``--reprostim-timezone``). When ``None``, no conversion is done.
    :type reprostim_tz: Optional[datetime.tzinfo]
    :param bids_tz: BIDS dataset timezone (from ``--bids-timezone``).
        When ``None``, no conversion is done.
    :type bids_tz: Optional[datetime.tzinfo]
    :returns: ``(start_ts, end_ts)`` as naive :class:`datetime.datetime` objects,
        or ``None`` if the duration is unavailable.
    :rtype: Optional[Tuple[datetime, datetime]]
    """
    if record.duration_sec is None:
        logger.warning(
            f"Cannot compute scan timestamps: duration_sec is None"
            f" ({record.filename})"
        )
        return None

    start_dt = dt_parse_bids(record.acq_time)

    if reprostim_tz is not None and bids_tz is not None:
        start_dt = dt_bids_to_reprostim(start_dt, bids_tz, reprostim_tz)

    if time_offset:
        start_dt += timedelta(seconds=time_offset)

    end_dt = start_dt + timedelta(seconds=record.duration_sec)
    return start_dt, end_dt
