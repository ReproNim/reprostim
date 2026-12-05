# SPDX-FileCopyrightText: 2020-2026 ReproNim ReproStim Team <reprostim@repronim.org>
#
# SPDX-License-Identifier: MIT

"""
QR logic of ``bids-qr-inject``: read the ``*.qrinfo.jsonl`` file of a
media row's source video and fill the ``qr_*`` columns of ``_scans.tsv``.

See .ai/bids/qr-inject-spec.md for the full specification.
"""

import logging
import os
from datetime import datetime
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from reprostim.bids.scans import QR_COLS, ScanRecord, open_dataset_file
from reprostim.qr.parse import QrInfo, QrRecord, parse_qrinfo_jsonl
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


def _load_qrinfo_jsonl(path: str) -> QrInfo:
    """Load a ``.qrinfo.jsonl`` file, which may be git-annex managed.

    :param path: Path to the file.
    :returns: Parsed content, see :func:`parse_qrinfo_jsonl`.
    :raises FileNotFoundError: If the content is not available.
    :raises ValueError: If the content cannot be parsed.
    """
    with open_dataset_file(path) as f:
        return parse_qrinfo_jsonl(f)


def filter_qr_records(
    records: List[QrRecord], offset: float, duration: float
) -> List[QrRecord]:
    """Select QR records starting within ``[offset, offset + duration)``.

    :param records: QR records of the source video.
    :param offset: Clip start in the source video, in seconds.
    :param duration: Clip duration in seconds.
    """
    return [
        r
        for r in records
        if r.time_start is not None and offset <= r.time_start < offset + duration
    ]


def calc_qr_columns(records: List[QrRecord], offset: float) -> dict:
    """Calculate the ``qr_*`` column values for the QR records of one clip.

    The trigger clock time is taken as is, without timezone conversion.

    :param records: QR records of the clip, see :func:`filter_qr_records`.
    :param offset: Clip start in the source video, in seconds.
    :returns: Mapping of every name in :data:`~reprostim.bids.scans.QR_COLS`
        to its value.
    """
    trigger = next(
        (r for r in records if (r.data or {}).get("event") == _TRIGGER_EVENT), None
    )
    trigger_offset: Optional[float] = None
    trigger_abstime: Optional[str] = None
    if trigger is not None:
        trigger_offset = round(trigger.time_start - offset, 3)
        value = trigger.data.get("time_formatted")
        if value:
            trigger_abstime = datetime.fromisoformat(value).time().isoformat()
    return {
        "qr_count": len(records),
        "qr_first_trigger_offset": trigger_offset,
        "qr_first_trigger_abstime": trigger_abstime,
    }


def _reset_qr_columns(record: ScanRecord, reason: str) -> bool:
    logger.warning(f"QR columns set to n/a, {reason}: {record.filename}")
    for c in QR_COLS:
        setattr(record, c, None)
    return False


def update_qr_cols(
    record: ScanRecord,
    videos_tsv: str,
    cache: Optional[Dict[str, QrInfo]] = None,
) -> bool:
    """Fill the ``qr_*`` fields of a media row from its source video QR data.

    When the QR data cannot be located, the fields are set to ``None``
    (written as ``n/a``) and a warning is logged.

    :param record: Media row to update in place.
    :param videos_tsv: Path to ``videos.tsv``; QR data is located relative to
        its directory.
    :param cache: Optional cache of loaded files, shared between rows of the
        same source video.
    :returns: ``True`` if filled from QR data, ``False`` if set to ``n/a``.
    :raises ValueError: If the QR data file is invalid; *record* is unchanged.
    """
    offset = record.reprostim_offset
    duration = record.video_duration
    if not record.reprostim_path or offset is None or duration is None:
        return _reset_qr_columns(
            record, "reprostim_path, reprostim_offset or video_duration is missing"
        )

    path = build_qrinfo_path(videos_tsv, record.reprostim_path)
    # lexists: let a git-annex symlink without local content through
    if not os.path.lexists(path):
        return _reset_qr_columns(record, f"no qrinfo.jsonl for {record.reprostim_path}")

    cache = {} if cache is None else cache
    if path not in cache:
        try:
            cache[path] = _load_qrinfo_jsonl(path)
        except FileNotFoundError:
            return _reset_qr_columns(record, f"content not available for {path}")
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

    values = calc_qr_columns(filter_qr_records(info.records, offset, duration), offset)
    for c, v in values.items():
        setattr(record, c, v)
    logger.info(f"QR columns             : {values}")
    return True
