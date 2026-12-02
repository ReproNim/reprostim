# SPDX-FileCopyrightText: 2020-2026 ReproNim ReproStim Team <reprostim@repronim.org>
#
# SPDX-License-Identifier: MIT

"""Tests for reprostim.bids.scans."""

import io
from unittest.mock import MagicMock, patch

import pytest

from reprostim.bids.scans import (
    DATALAD_FUSE_AVAILABLE,
    ScanMetadata,
    ScanRecord,
    ScanRecordKind,
    _calc_scan_record_kind,
    _format_bids_str,
    _open_dataset_file,
    _parse_bids_float,
    _parse_bids_str,
)

# ===========================================================================
# ScanRecordKind / _calc_scan_record_kind (issue #276 — row classification)
# ===========================================================================


@pytest.mark.parametrize(
    "filename,expected",
    [
        (
            "func/sub-qa_ses-20250814_acq-faX77_recording-reprostim_video.mkv",
            ScanRecordKind.REPROSTIM_VIDEO,
        ),
        (
            "func/sub-qa_ses-20250814_acq-faX77_recording-reprostim_audio.mkv",
            ScanRecordKind.REPROSTIM_AUDIO,
        ),
        (
            "func/sub-qa_ses-20250814_acq-faX77_recording-reprostim_audiovideo.mkv",
            ScanRecordKind.REPROSTIM_AUDIOVIDEO,
        ),
        ("func/sub-qa_ses-20250814_acq-faX77_bold.nii.gz", ScanRecordKind.NIFTI_GZ),
        ("anat/sub-qa_ses-20250814_T1w.nii", ScanRecordKind.NIFTI),
        (
            "func/sub-qa_ses-20250814_acq-faX77_recording-reprostim_events.tsv",
            ScanRecordKind.UNKNOWN,
        ),
    ],
)
def test_calc_scan_record_kind(filename, expected):
    assert _calc_scan_record_kind(filename) == expected


@pytest.mark.parametrize(
    "kind,expected",
    [
        (ScanRecordKind.REPROSTIM_VIDEO, True),
        (ScanRecordKind.REPROSTIM_AUDIO, True),
        (ScanRecordKind.REPROSTIM_AUDIOVIDEO, True),
        (ScanRecordKind.NIFTI_GZ, False),
        (ScanRecordKind.NIFTI, False),
        (ScanRecordKind.UNKNOWN, False),
    ],
)
def test_scan_record_kind_is_reprostim_media(kind, expected):
    assert kind.is_reprostim_media is expected


@pytest.mark.parametrize(
    "kind,expected",
    [
        (ScanRecordKind.NIFTI_GZ, True),
        (ScanRecordKind.NIFTI, True),
        (ScanRecordKind.REPROSTIM_VIDEO, False),
        (ScanRecordKind.REPROSTIM_AUDIO, False),
        (ScanRecordKind.REPROSTIM_AUDIOVIDEO, False),
        (ScanRecordKind.UNKNOWN, False),
    ],
)
def test_scan_record_kind_is_nifti(kind, expected):
    assert kind.is_nifti is expected


# ===========================================================================
# ScanRecord.kind
# ===========================================================================


def test_scan_record_kind_defaults_to_unknown_when_not_passed():
    """kind is a plain stored field, not auto-derived from filename on every
    construction — callers must compute and pass it explicitly (see
    _parse_scans_model / _call_split_video), otherwise it defaults to
    UNKNOWN even for a filename that _calc_scan_record_kind would classify."""
    rec = ScanRecord(
        filename="func/sub-qa_ses-20250814_acq-faX77_recording-reprostim_audiovideo.mkv",
        acq_time="2025-08-14T15:06:09.742500",
    )
    assert rec.kind == ScanRecordKind.UNKNOWN


def test_scan_record_kind_honors_explicit_value():
    rec = ScanRecord(
        filename="func/sub-qa_ses-20250814_acq-faX77_recording-reprostim_audiovideo.mkv",
        acq_time="2025-08-14T15:06:09.742500",
        kind=ScanRecordKind.REPROSTIM_AUDIOVIDEO,
    )
    assert rec.kind == ScanRecordKind.REPROSTIM_AUDIOVIDEO


# ===========================================================================
# ScanMetadata.TaskName
# ===========================================================================


def test_scan_metadata_task_name_defaults_to_none():
    """ScanMetadata.TaskName is None when not provided."""
    m = ScanMetadata()
    assert m.TaskName is None


def test_scan_metadata_task_name_set():
    """ScanMetadata.TaskName stores the task name string."""
    m = ScanMetadata(TaskName="rest")
    assert m.TaskName == "rest"


# ===========================================================================
# _parse_bids_float
# ===========================================================================


def test_parse_bids_float_valid():
    assert _parse_bids_float("10.5") == 10.5


def test_parse_bids_float_integer_string():
    assert _parse_bids_float("5") == 5.0


def test_parse_bids_float_na_returns_none():
    assert _parse_bids_float("n/a") is None


def test_parse_bids_float_none_returns_none():
    assert _parse_bids_float(None) is None


def test_parse_bids_float_empty_string_returns_none():
    assert _parse_bids_float("") is None


# ===========================================================================
# _parse_bids_str
# ===========================================================================


def test_parse_bids_str_valid():
    assert _parse_bids_str("video1.mkv") == "video1.mkv"


def test_parse_bids_str_na_returns_none():
    assert _parse_bids_str("n/a") is None


def test_parse_bids_str_none_returns_none():
    assert _parse_bids_str(None) is None


def test_parse_bids_str_empty_string_returns_none():
    assert _parse_bids_str("") is None


# ===========================================================================
# _format_bids_str
# ===========================================================================


def test_format_bids_str_none_returns_na():
    assert _format_bids_str(None) == "n/a"


def test_format_bids_str_float():
    assert _format_bids_str(10.5) == "10.5"


def test_format_bids_str_string_passthrough():
    assert _format_bids_str("video1.mkv") == "video1.mkv"


def test_format_bids_str_zero():
    assert _format_bids_str(0.0) == "0.0"


# ===========================================================================
# DATALAD_FUSE_AVAILABLE / _open_dataset_file
# ===========================================================================


def test_datalad_fuse_available_is_bool():
    """DATALAD_FUSE_AVAILABLE must be a plain bool set at import time."""
    assert isinstance(DATALAD_FUSE_AVAILABLE, bool)


def test_open_dataset_file_plain_fallback_reads_content(tmp_path):
    """With DATALAD_FUSE_AVAILABLE=False, file is read via plain open."""
    f = tmp_path / "test.tsv"
    f.write_text("col1\tcol2\nval1\tval2\n", encoding="utf-8")

    with patch("reprostim.bids.scans.DATALAD_FUSE_AVAILABLE", False):
        with _open_dataset_file(str(f)) as fh:
            content = fh.read()

    assert content == "col1\tcol2\nval1\tval2\n"


def test_open_dataset_file_adapter_reads_content(tmp_path):
    """When FsspecAdapter is available and succeeds, content is read via it."""
    raw = b"col1\tcol2\nval1\tval2\n"
    mock_adapter = MagicMock()
    mock_adapter.open.return_value = io.BytesIO(raw)

    with (
        patch("reprostim.bids.scans.DATALAD_FUSE_AVAILABLE", True),
        patch("reprostim.bids.scans.FsspecAdapter", return_value=mock_adapter),
    ):
        with _open_dataset_file(str(tmp_path / "dummy.tsv")) as fh:
            content = fh.read()

    assert content == "col1\tcol2\nval1\tval2\n"
    mock_adapter.open.assert_called_once()


def test_open_dataset_file_adapter_setup_failure_falls_back(tmp_path):
    """FsspecAdapter() raising (non-DataLad dataset) falls back to plain open."""
    f = tmp_path / "test.tsv"
    f.write_text("fallback\n", encoding="utf-8")

    with (
        patch("reprostim.bids.scans.DATALAD_FUSE_AVAILABLE", True),
        patch(
            "reprostim.bids.scans.FsspecAdapter",
            side_effect=RuntimeError("not a DataLad dataset"),
        ),
    ):
        with _open_dataset_file(str(f)) as fh:
            content = fh.read()

    assert content == "fallback\n"


def test_open_dataset_file_adapter_open_failure_falls_back(tmp_path):
    """adapter.open() raising (annex object absent) falls back to plain open."""
    f = tmp_path / "test.tsv"
    f.write_text("ok\n", encoding="utf-8")

    mock_adapter = MagicMock()
    mock_adapter.open.side_effect = FileNotFoundError("annex object not present")

    with (
        patch("reprostim.bids.scans.DATALAD_FUSE_AVAILABLE", True),
        patch("reprostim.bids.scans.FsspecAdapter", return_value=mock_adapter),
    ):
        with _open_dataset_file(str(f)) as fh:
            content = fh.read()

    assert content == "ok\n"


def test_open_dataset_file_caller_exception_propagates(tmp_path):
    """Exceptions raised inside the with-block propagate; they are not swallowed."""
    f = tmp_path / "test.tsv"
    f.write_text("data\n", encoding="utf-8")

    with pytest.raises(ValueError, match="boom"):
        with patch("reprostim.bids.scans.DATALAD_FUSE_AVAILABLE", False):
            with _open_dataset_file(str(f)):
                raise ValueError("boom")


def test_open_dataset_file_caller_exception_propagates_adapter_path(tmp_path):
    """Caller exceptions propagate even when the adapter path was used."""
    mock_adapter = MagicMock()
    mock_adapter.open.return_value = io.BytesIO(b"data\n")

    with pytest.raises(ValueError, match="boom"):
        with (
            patch("reprostim.bids.scans.DATALAD_FUSE_AVAILABLE", True),
            patch("reprostim.bids.scans.FsspecAdapter", return_value=mock_adapter),
        ):
            with _open_dataset_file(str(tmp_path / "dummy.tsv")):
                raise ValueError("boom")


def test_open_dataset_file_newline_forwarded(tmp_path):
    """newline='' is forwarded so CR+LF is not translated (required by csv)."""
    f = tmp_path / "test.tsv"
    f.write_bytes(b"col1\tcol2\r\nval1\tval2\r\n")

    with patch("reprostim.bids.scans.DATALAD_FUSE_AVAILABLE", False):
        with _open_dataset_file(str(f), newline="") as fh:
            content = fh.read()

    assert "\r\n" in content
