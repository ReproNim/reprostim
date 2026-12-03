# SPDX-FileCopyrightText: 2020-2026 ReproNim ReproStim Team <reprostim@repronim.org>
#
# SPDX-License-Identifier: MIT

"""
QR logic of ``bids-qr-inject``: locate the ``*.qrinfo.jsonl`` file of a
media row's source video and fill the ``qr_*`` columns of ``_scans.tsv``.

See .ai/bids/qr-inject-spec.md for the full specification.
"""

import logging
import os
import re
from datetime import datetime
from typing import Dict, List, Optional

from reprostim.bids.scans import QR_COLS, ScanRecord, open_dataset_file
from reprostim.qr.parse import QrInfo, QrRecord, parse_qrinfo_jsonl

# initialize the logger
logger = logging.getLogger(__name__)
logger.debug(f"name={__name__}")

# QR data location, relative to the directory of videos.tsv
QR_DATA_DIR = "derivatives/qr"

# Value of data["event"] marking a scanner trigger QR code
_TRIGGER_EVENT = "trigger"

# "YYYY.MM.DD-..." prefix of a ReproStim video file name
_VIDEO_DATE_RE = re.compile(r"^(\d{4})\.(\d{2})\.\d{2}-")


def find_qrinfo_path(
    videos_root: str, video_path: str, qr_data_dir: str = QR_DATA_DIR
) -> Optional[str]:
    """Locate the ``.qrinfo.jsonl`` file of a source video.

    The expected location is
    ``<videos_root>/<qr_data_dir>/<YYYY>/<MM>/<video name>.qrinfo.jsonl``,
    the layout written by ``video-audit``.

    :param videos_root: Directory containing ``videos.tsv``.
    :param video_path: Source video path (``reprostim_path`` column).
    :param qr_data_dir: QR data directory relative to *videos_root*.
    :returns: Path to the file, or ``None`` if it does not exist. A git-annex
        symlink without local content is still returned.
    """
    name = os.path.basename(video_path)
    m = _VIDEO_DATE_RE.match(name)
    date_dirs = m.groups() if m else ()
    path = os.path.join(videos_root, qr_data_dir, *date_dirs, f"{name}.qrinfo.jsonl")
    return path if os.path.lexists(path) else None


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


def fill_qr_columns(
    record: ScanRecord,
    videos_root: str,
    cache: Optional[Dict[str, QrInfo]] = None,
) -> bool:
    """Fill the ``qr_*`` fields of a media row from its source video QR data.

    When the QR data cannot be located, the fields are set to ``None``
    (written as ``n/a``) and a warning is logged.

    :param record: Media row to update in place.
    :param videos_root: Directory containing ``videos.tsv``.
    :param cache: Optional cache of loaded files, shared between rows of the
        same source video.
    :returns: ``True`` if filled from QR data, ``False`` if set to ``n/a``.
    :raises ValueError: If the QR data file is invalid; *record* is unchanged.
    """
    offset = record.reprostim_offset
    duration = record.duration
    if not record.reprostim_path or offset is None or duration is None:
        return _reset_qr_columns(
            record, "reprostim_path, reprostim_offset or duration is missing"
        )

    path = find_qrinfo_path(videos_root, record.reprostim_path)
    if path is None:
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
