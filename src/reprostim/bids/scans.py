# SPDX-FileCopyrightText: 2020-2026 ReproNim ReproStim Team <reprostim@repronim.org>
#
# SPDX-License-Identifier: MIT

"""
BIDS ``_scans.tsv`` model: basic structures and APIs shared by the
``bids-inject`` and ``bids-qr-inject`` tools.

See .ai/bids/inject-spec.md for the full specification.
"""

import contextlib
import io
import logging
import os
import re
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field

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
    :func:`_calc_scan_record_kind` — see :attr:`ScanRecord.kind`. Replaces the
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
        "media vs. other). Computed once via _calc_scan_record_kind(filename) "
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
_BASIC_COLS = ["filename", "acq_time", "duration"]

# Ordered list of reprostim_* annotation columns read from and written to _scans.tsv.
_REPROSTIM_COLS = [
    "reprostim_path",
    "reprostim_offset",
    "reprostim_buffer_before",
    "reprostim_buffer_after",
    "reprostim_isotime_start",
    "video_framecount",
]

_QR_COLS = [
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

    :param value: Value to serialise; any type accepted by ``str()``.
    :returns: String representation, or ``'n/a'`` when *value* is ``None``.
    :rtype: str
    """
    return "n/a" if value is None else str(value)


def _get_mode_cols(inject_mode: InjectMode) -> List[str]:
    """Return the ordered annotation columns owned by *inject_mode*.

    :param inject_mode: Injection mode (or its string value).
    :type inject_mode: InjectMode
    :returns: Ordered list of ``_scans.tsv`` column names filled by the mode.
    :rtype: List[str]
    """

    _cols_map = {
        InjectMode.REPROSTIM: _REPROSTIM_COLS,
        InjectMode.QR: _QR_COLS,
    }

    return _cols_map[InjectMode(inject_mode)]


# Matches the Output A media filename suffix, e.g.
# "..._recording-reprostim_audiovideo.mkv". Capture group 1 ("video" / "audio"
# / "audiovideo") maps directly onto the ScanRecordKind.REPROSTIM_* values.
_MEDIA_FILENAME_RE = re.compile(r"_recording-reprostim_(video|audio|audiovideo)\.mkv$")


def _calc_scan_record_kind(filename: str) -> ScanRecordKind:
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
def _open_dataset_file(path: str, encoding: str = "utf-8", newline=None):
    """Open a BIDS text file for reading, routing through FsspecAdapter when available.

    When :mod:`datalad_fuse` is installed the file is opened via
    ``FsspecAdapter`` so that git-annex–managed files (e.g. ``_scans.tsv``
    sidecars, JSON sidecars) can be read without a local fetch.  Falls back to
    a plain :func:`open` call when the package is not present.

    The adapter is read-only; callers that need to *write* a file (e.g.
    :func:`_save_scans_model`) use a plain :func:`open` call directly.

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
