# SPDX-FileCopyrightText: 2020-2026 ReproNim ReproStim Team <reprostim@repronim.org>
#
# SPDX-License-Identifier: MIT

"""Shared helpers for bids-inject tests (BIDS fixture and videos.tsv builders)."""

import shutil
from pathlib import Path

# Path to the static BIDS fixture committed under tests/data/bids/
_BIDS_FIXTURE = Path(__file__).parent.parent / "data" / "bids"
_SCANS_TSV = str(
    _BIDS_FIXTURE / "sub-qa" / "ses-20250814" / "sub-qa_ses-20250814_scans.tsv"
)

# Columns required by VaRecord / _load_tsv
_VA_HEADER = (
    "path\tpresent\tcomplete\tname\tstart_date\tstart_time\tend_date\tend_time\t"
    "video_res_detected\tvideo_fps_detected\tvideo_dur_detected\t"
    "video_res_recorded\tvideo_fps_recorded\tvideo_dur_recorded\t"
    "video_size_mb\tvideo_rate_mbpm\taudio_sr\taudio_dur\tduration\tduration_h\t"
    "no_signal_frames\tqr_records_number\tfile_log_coherent\t"
    "no_signal_updated_on\tqr_updated_on\tupdated_on"
)

# Pre-built video row strings.
# V1 covers scan 1 window [15:06:09, 15:06:29] on 2025-08-14.
_VA_V1 = (
    "video1.mkv\tTrue\tTrue\tvideo1.mkv\t2025-08-14\t15:05:00.000\t"
    "2025-08-14\t15:10:00.000\t"
    "1920x1080\t60\t300.0\t1920x1080\t60.0\tn/a\t100.0\t20.0\t"
    "48000Hz 2ch aac\tn/a\t300.0\t00:05:00.000\tn/a\tn/a\tTrue\tn/a\tn/a\t"
    "2025-08-14 15:05:00"
)
# V2 covers scan 2 window [15:13:03, 15:13:23] on 2025-08-14.
_VA_V2 = (
    "video2.mkv\tTrue\tTrue\tvideo2.mkv\t2025-08-14\t15:12:00.000\t"
    "2025-08-14\t15:17:00.000\t"
    "1920x1080\t60\t300.0\t1920x1080\t60.0\tn/a\t100.0\t20.0\t"
    "48000Hz 2ch aac\tn/a\t300.0\t00:05:00.000\tn/a\tn/a\tTrue\tn/a\tn/a\t"
    "2025-08-14 15:12:00"
)
# V3 also overlaps scan 1 window — used for the ambiguous-match test.
_VA_V3 = (
    "video3.mkv\tTrue\tTrue\tvideo3.mkv\t2025-08-14\t15:05:30.000\t"
    "2025-08-14\t15:08:00.000\t"
    "1920x1080\t60\t150.0\t1920x1080\t60.0\tn/a\t50.0\t10.0\t"
    "48000Hz 2ch aac\tn/a\t150.0\t00:02:30.000\tn/a\tn/a\tTrue\tn/a\tn/a\t"
    "2025-08-14 15:05:30"
)


def _write_videos_tsv(tmp_path: Path, *rows: str) -> str:
    """Write a videos.tsv with the given row strings and return its path."""
    content = "\n".join([_VA_HEADER] + list(rows)) + "\n"
    p = tmp_path / "videos.tsv"
    p.write_text(content)
    return str(p)


def _copy_bids_fixture(tmp_path: Path) -> Path:
    """Copy the static BIDS fixture into tmp_path.

    Returns the path to the copied scans.tsv so that output files will be
    written next to it (under tmp_path), not into the committed fixture.
    """
    dst = tmp_path / "bids"
    shutil.copytree(_BIDS_FIXTURE, dst)
    return dst / "sub-qa" / "ses-20250814" / "sub-qa_ses-20250814_scans.tsv"
