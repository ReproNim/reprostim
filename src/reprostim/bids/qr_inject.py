# SPDX-FileCopyrightText: 2020-2026 ReproNim ReproStim Team <reprostim@repronim.org>
#
# SPDX-License-Identifier: MIT

"""
QR logic of ``bids-qr-inject``: read the ``*.qrinfo.jsonl`` file of a
media row's source video and fill the ``qr_*`` columns of ``_scans.tsv``.

See .ai/bids/qr-inject-spec.md for the full specification.
"""

import csv
import logging
import os
from datetime import datetime
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from reprostim.bids.scans import (
    QR_COLS,
    ScanRecord,
    _format_bids_str,
    open_dataset_file,
)
from reprostim.qr.parse import QrInfo, parse_qrinfo_jsonl
from reprostim.video.audit import build_qrinfo_path

# initialize the logger
logger = logging.getLogger(__name__)
logger.debug(f"name={__name__}")


# Value of data["event"] marking a scanner trigger QR code
_TRIGGER_EVENT = "trigger"


class QrEventRecord(BaseModel):
    """One row of the QR codes ``_events.tsv`` file of a media file.

    The field order is the column order of the file.
    """

    onset: float = Field(
        ..., description="Seconds from the start of the media file to the QR code."
    )
    duration: float = Field(..., description="Seconds the QR code stayed visible.")
    trial_type: str = Field(default="qr", description="Event type, always 'qr'.")
    isotime_start: Optional[datetime] = Field(
        default=None,
        description="Isotime (host local time, no timezone) the QR code appeared.",
    )
    isotime_end: Optional[datetime] = Field(
        default=None,
        description="Isotime (host local time, no timezone) the QR code "
        "disappeared.",
    )
    frame_start: Optional[int] = Field(
        default=None, description="First frame of the media file with the QR code."
    )
    frame_end: Optional[int] = Field(
        default=None, description="Last frame of the media file with the QR code."
    )
    data: Optional[dict] = Field(
        default=None, description="Full decoded QR code payload."
    )


class QrEventsModel(BaseModel):
    """A QR codes ``_events.tsv`` file of a media file."""

    path: str = Field(..., description="Path to the ``_events.tsv`` file")
    records: List[QrEventRecord] = Field(
        default_factory=list, description="Events in file order"
    )


def _load_qrinfo_jsonl(path: str) -> QrInfo:
    """Load a ``.qrinfo.jsonl`` file, which may be git-annex managed.

    :param path: Path to the file.
    :returns: Parsed content, see :func:`parse_qrinfo_jsonl`.
    :raises FileNotFoundError: If the content is not available.
    :raises ValueError: If the content cannot be parsed.
    """
    with open_dataset_file(path) as f:
        return parse_qrinfo_jsonl(f)


def _filter_qr_records(info: QrInfo, offset: float, duration: float) -> QrInfo:
    """Select QR records starting within ``[offset, offset + duration)``.

    :param info: QR data of the source video, not modified.
    :param offset: Clip start in the source video, in seconds.
    :param duration: Clip duration in seconds.
    :returns: New QR data with the same summary and only the records of the clip.
    """
    return QrInfo(
        summary=info.summary,
        records=[
            r
            for r in info.records
            if r.time_start is not None and offset <= r.time_start < offset + duration
        ],
    )


def calc_qr_columns(info: QrInfo, offset: float) -> dict:
    """Calculate the ``qr_*`` column values for the QR data of one clip.

    The trigger clock time is taken as is, without timezone conversion.

    :param info: QR data of the clip, see :func:`load_qrinfo`.
    :param offset: Clip start in the source video, in seconds.
    :returns: Mapping of every name in :data:`~reprostim.bids.scans.QR_COLS`
        to its value.
    """
    trigger = next(
        (r for r in info.records if (r.data or {}).get("event") == _TRIGGER_EVENT),
        None,
    )
    trigger_offset: Optional[float] = None
    trigger_abstime: Optional[str] = None
    if trigger is not None:
        trigger_offset = round(trigger.time_start - offset, 3)
        value = trigger.data.get("time_formatted")
        if value:
            trigger_abstime = datetime.fromisoformat(value).time().isoformat()
    return {
        "qr_count": len(info.records),
        "qr_first_trigger_offset": trigger_offset,
        "qr_first_trigger_abstime": trigger_abstime,
    }


def build_qr_events(events_path: str, info: QrInfo, offset: float) -> QrEventsModel:
    """Build the events of one media file from its QR data.

    Times and frame numbers are converted from the source video to the media
    file, which starts at *offset* of the source video.

    :param events_path: Path of the ``_events.tsv`` file of the media file.
    :param info: QR data of the clip, see :func:`load_qrinfo`. The frame rate of
        the source video is taken from its summary.
    :param offset: Clip start in the source video, in seconds.
    :returns: Events model with records sorted by ``onset``.
    :raises ValueError: If the frame rate is unknown or a record has no times or
        frames.
    """
    frame_rate = info.summary.video_frame_rate
    if not frame_rate:
        raise ValueError("Frame rate of the source video is unknown")
    offset_frames = round(offset * frame_rate)

    events = []
    for r in info.records:
        if None in (r.time_start, r.time_end, r.frame_start, r.frame_end):
            raise ValueError(f"Incomplete QR record: {r}")
        events.append(
            QrEventRecord(
                onset=round(r.time_start - offset, 3),
                duration=round(r.time_end - r.time_start, 3),
                isotime_start=r.isotime_start,
                isotime_end=r.isotime_end,
                frame_start=r.frame_start - offset_frames,
                frame_end=r.frame_end - offset_frames,
                data=r.data,
            )
        )
    return QrEventsModel(
        path=events_path,
        records=sorted(events, key=lambda e: e.onset),
    )


def save_qr_events(model: QrEventsModel) -> None:
    """Write a :class:`QrEventsModel` to its file, replacing an existing one.

    Written with :mod:`csv`, like ``_scans.tsv``, but without CSV quoting:
    ``data`` is a compact JSON string put in its cell as it is. JSON escapes
    tabs and newlines, so the cell never breaks the row. With no events only
    the header is written. Whether an existing file may be replaced is up to
    the caller.

    :param model: Events to write, in order, to ``model.path``.
    """
    columns = list(QrEventRecord.model_fields)

    # an annexed file is a read-only symlink: remove it instead of writing through
    if os.path.lexists(model.path):
        os.remove(model.path)
    with open(model.path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=columns,
            delimiter="\t",
            lineterminator="\n",
            quoting=csv.QUOTE_NONE,
            quotechar=None,
        )
        writer.writeheader()
        writer.writerows(
            {c: _format_bids_str(getattr(e, c)) for c in columns} for e in model.records
        )
    logger.debug(f"Saved {len(model.records)} QR events to: {model.path}")


def load_qrinfo(
    record: ScanRecord,
    videos_tsv: str,
    cache: Optional[Dict[str, QrInfo]] = None,
) -> Optional[QrInfo]:
    """Load the QR data of the source video of a media row.

    :param record: Media row, with ``reprostim_path``, ``reprostim_offset`` and
        ``video_duration`` set.
    :param videos_tsv: Path to ``videos.tsv``; QR data is located relative to
        its directory.
    :param cache: Optional cache of loaded files, shared between rows of the
        same source video.
    :returns: The QR data limited to the records of the clip, or ``None`` (with a
        warning logged) when it cannot be located.
    :raises ValueError: If the QR data file is invalid.
    """
    if (
        not record.reprostim_path
        or record.reprostim_offset is None
        or record.video_duration is None
    ):
        logger.warning(
            "QR data unavailable, reprostim_path, reprostim_offset or "
            f"video_duration is missing: {record.filename}"
        )
        return None

    path = build_qrinfo_path(videos_tsv, record.reprostim_path)
    # lexists: let a git-annex symlink without local content through
    if not os.path.lexists(path):
        logger.warning(
            f"QR data unavailable, qrinfo.jsonl not found at {path} "
            f"(video {record.reprostim_path}): {record.filename}"
        )
        return None

    cache = {} if cache is None else cache
    if path not in cache:
        try:
            cache[path] = _load_qrinfo_jsonl(path)
        except FileNotFoundError:
            logger.warning(
                f"QR data unavailable, content not available for {path}: "
                f"{record.filename}"
            )
            return None
        except ValueError as e:
            raise ValueError(f"{e}: {path}") from e
    info = cache[path]

    if info.summary.exit_code != 0:
        raise ValueError(
            f"QR parsing failed (exit_code={info.summary.exit_code}): {path}"
        )

    name = os.path.basename(record.reprostim_path)
    if info.summary.video_file_name != name:
        raise ValueError(
            f"{path} describes {info.summary.video_file_name!r}, expected {name!r}"
        )
    # the cached file is shared by all clips of the source video: keep it whole
    return _filter_qr_records(info, record.reprostim_offset, record.video_duration)


def update_qr_cols(record: ScanRecord, info: Optional[QrInfo]) -> bool:
    """Fill the ``qr_*`` fields of a media row from its source video QR data.

    :param record: Media row to update in place.
    :param info: QR data of the clip, see :func:`load_qrinfo`. With ``None`` the
        fields are set to ``None`` (written as ``n/a``).
    :returns: ``True`` if filled from QR data, ``False`` if set to ``n/a``.
    """
    if info is None:
        for c in QR_COLS:
            setattr(record, c, None)
        return False

    values = calc_qr_columns(info, record.reprostim_offset)
    for c, v in values.items():
        setattr(record, c, v)
    logger.info(f"QR columns             : {values}")
    return True
