# SPDX-FileCopyrightText: 2020-2026 ReproNim ReproStim Team <reprostim@repronim.org>
#
# SPDX-License-Identifier: MIT

"""Tests for reprostim.bids.scans."""

import csv
import io
import json
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import pytest

from reprostim.bids.scans import (
    DATALAD_FUSE_AVAILABLE,
    QR_COLS,
    REPROSTIM_COLS,
    InjectMode,
    ScanMetadata,
    ScanRecord,
    ScanRecordKind,
    ScansModel,
    _calc_sidecar_json,
    _format_bids_str,
    _get_mode_cols,
    _parse_bids_float,
    _parse_bids_int,
    _parse_bids_str,
    calc_scan_duration_sec,
    calc_scan_record_kind,
    calc_scan_start_end_ts,
    is_scans_file,
    open_dataset_file,
    parse_scan_metadata,
    parse_scans_model,
    save_scans_model,
    upsert_media_row,
)

NY = ZoneInfo("America/New_York")  # UTC-5 (winter) / UTC-4 (summer)

# ===========================================================================
# ScanRecordKind / calc_scan_record_kind (issue #276 — row classification)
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
        (
            "func/"
            "sub-qa_ses-20250814_acq-faX77_recording-reprostim_audiovideo__dup-01.mkv",
            ScanRecordKind.REPROSTIM_AUDIOVIDEO,
        ),
        ("anat/sub-qa_ses-20250814_T1w.nii", ScanRecordKind.NIFTI),
        (
            "func/sub-qa_ses-20250814_acq-faX77_recording-reprostim_events.tsv",
            ScanRecordKind.UNKNOWN,
        ),
    ],
)
def test_calc_scan_record_kind(filename, expected):
    assert calc_scan_record_kind(filename) == expected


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
    parse_scans_model / _call_split_video), otherwise it defaults to
    UNKNOWN even for a filename that calc_scan_record_kind would classify."""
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


def test_format_bids_str_datetime_is_iso_with_t_separator():
    assert (
        _format_bids_str(datetime(2025, 8, 11, 8, 14, 54, 411000))
        == "2025-08-11T08:14:54.411000"
    )


def test_format_bids_str_dict_is_compact_json_in_one_line():
    value = {"event": "trigger", "keys": ["5"], "note": "a\tb\nc"}
    cell = _format_bids_str(value)
    assert "\t" not in cell and "\n" not in cell
    assert json.loads(cell) == value
    assert cell.startswith('{"event":"trigger",')


# ===========================================================================
# DATALAD_FUSE_AVAILABLE / open_dataset_file
# ===========================================================================


def test_datalad_fuse_available_is_bool():
    """DATALAD_FUSE_AVAILABLE must be a plain bool set at import time."""
    assert isinstance(DATALAD_FUSE_AVAILABLE, bool)


def test_open_dataset_file_plain_fallback_reads_content(tmp_path):
    """With DATALAD_FUSE_AVAILABLE=False, file is read via plain open."""
    f = tmp_path / "test.tsv"
    f.write_text("col1\tcol2\nval1\tval2\n", encoding="utf-8")

    with patch("reprostim.bids.scans.DATALAD_FUSE_AVAILABLE", False):
        with open_dataset_file(str(f)) as fh:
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
        with open_dataset_file(str(tmp_path / "dummy.tsv")) as fh:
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
        with open_dataset_file(str(f)) as fh:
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
        with open_dataset_file(str(f)) as fh:
            content = fh.read()

    assert content == "ok\n"


def test_open_dataset_file_caller_exception_propagates(tmp_path):
    """Exceptions raised inside the with-block propagate; they are not swallowed."""
    f = tmp_path / "test.tsv"
    f.write_text("data\n", encoding="utf-8")

    with pytest.raises(ValueError, match="boom"):
        with patch("reprostim.bids.scans.DATALAD_FUSE_AVAILABLE", False):
            with open_dataset_file(str(f)):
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
            with open_dataset_file(str(tmp_path / "dummy.tsv")):
                raise ValueError("boom")


def test_open_dataset_file_newline_forwarded(tmp_path):
    """newline='' is forwarded so CR+LF is not translated (required by csv)."""
    f = tmp_path / "test.tsv"
    f.write_bytes(b"col1\tcol2\r\nval1\tval2\r\n")

    with patch("reprostim.bids.scans.DATALAD_FUSE_AVAILABLE", False):
        with open_dataset_file(str(f), newline="") as fh:
            content = fh.read()

    assert "\r\n" in content


def _write_scans_tsv(path: Path, rows: list[str], header: str) -> None:
    path.write_text("\n".join([header] + rows) + "\n", encoding="utf-8")


def _make_scans_model(tmp_path: Path, extra_header="", extra_values="") -> ScansModel:
    """Write a minimal _scans.tsv and parse it into a ScansModel."""
    header = "filename\tacq_time\toperator" + extra_header
    row = "func/bold.nii.gz\t2025-08-14T15:06:09.742500\tn/a" + extra_values
    tsv = tmp_path / "sub-qa_ses-20250814_scans.tsv"
    _write_scans_tsv(tsv, [row], header)
    return parse_scans_model(str(tsv))


# ===========================================================================
# parse_scans_model — reprostim_* columns
# ===========================================================================


def test_parse_scans_model_reprostim_cols_absent(tmp_path):
    """reprostim_* fields default to None when columns are not in the TSV."""
    tsv = tmp_path / "sub-qa_ses-20250814_scans.tsv"
    _write_scans_tsv(
        tsv,
        ["func/bold.nii.gz\t2025-08-14T15:06:09.742500\tn/a\tabc123"],
        "filename\tacq_time\toperator\trandstr",
    )
    model = parse_scans_model(str(tsv))
    r = model.records[0]
    assert r.duration is None
    assert r.reprostim_path is None
    assert r.reprostim_offset is None
    assert r.reprostim_buffer_before is None
    assert r.reprostim_buffer_after is None


def test_parse_scans_model_duration_parsed_as_float(tmp_path):
    """duration is parsed as float when present in the TSV."""
    tsv = tmp_path / "sub-qa_ses-20250814_scans.tsv"
    _write_scans_tsv(
        tsv,
        ["func/bold.nii.gz\t2025-08-14T15:06:09.742500\t12.5\tn/a\tabc123"],
        "filename\tacq_time\tduration\toperator\trandstr",
    )
    model = parse_scans_model(str(tsv))
    assert model.records[0].duration == pytest.approx(12.5)


def test_parse_scans_model_reprostim_cols_present(tmp_path):
    """reprostim_* fields are parsed correctly when columns exist in the TSV."""
    tsv = tmp_path / "sub-qa_ses-20250814_scans.tsv"
    _write_scans_tsv(
        tsv,
        [
            "func/bold.nii.gz\t2025-08-14T15:06:09.742500\tn/a\tabc123"
            "\tvideo1.mkv\t560.3\t10.0\t10.0"
        ],
        "filename\tacq_time\toperator\trandstr"
        "\treprostim_path\treprostim_offset\treprostim_buffer_before\t"
        "reprostim_buffer_after",
    )
    model = parse_scans_model(str(tsv))
    r = model.records[0]
    assert r.reprostim_path == "video1.mkv"
    assert r.reprostim_offset == 560.3
    assert r.reprostim_buffer_before == 10.0
    assert r.reprostim_buffer_after == 10.0


def test_parse_scans_model_reprostim_cols_na(tmp_path):
    """reprostim_* fields become None when TSV cells contain 'n/a'."""
    tsv = tmp_path / "sub-qa_ses-20250814_scans.tsv"
    _write_scans_tsv(
        tsv,
        [
            "func/bold.nii.gz\t2025-08-14T15:06:09.742500\tn/a\tabc123"
            "\tn/a\tn/a\tn/a\tn/a"
        ],
        "filename\tacq_time\toperator\trandstr"
        "\treprostim_path\treprostim_offset\treprostim_buffer_before\t"
        "reprostim_buffer_after",
    )
    model = parse_scans_model(str(tsv))
    r = model.records[0]
    assert r.reprostim_path is None
    assert r.reprostim_offset is None
    assert r.reprostim_buffer_before is None
    assert r.reprostim_buffer_after is None


def test_parse_scans_model_reprostim_cols_not_in_extra(tmp_path):
    """reprostim_* columns are excluded from ScanRecord.extra."""
    tsv = tmp_path / "sub-qa_ses-20250814_scans.tsv"
    _write_scans_tsv(
        tsv,
        [
            "func/bold.nii.gz\t2025-08-14T15:06:09.742500\tn/a\tabc123"
            "\tvideo1.mkv\t560.3\t10.0\t10.0"
        ],
        "filename\tacq_time\toperator\trandstr"
        "\treprostim_path\treprostim_offset\treprostim_buffer_before\t"
        "reprostim_buffer_after",
    )
    model = parse_scans_model(str(tsv))
    for col in REPROSTIM_COLS:
        assert col not in model.records[0].extra


# ===========================================================================
# save_scans_model
# ===========================================================================


def test_save_scans_model_appends_reprostim_cols(tmp_path):
    """reprostim_* columns are appended to the right of existing columns."""
    model = _make_scans_model(tmp_path)
    model.records[0].reprostim_path = "video1.mkv"
    model.records[0].reprostim_offset = 560.3
    model.records[0].reprostim_buffer_before = 10.0
    model.records[0].reprostim_buffer_after = 10.0

    save_scans_model(model)

    saved = parse_scans_model(model.path)
    r = saved.records[0]
    assert r.reprostim_path == "video1.mkv"
    assert r.reprostim_offset == 560.3
    assert r.reprostim_buffer_before == 10.0
    assert r.reprostim_buffer_after == 10.0


def test_save_scans_model_none_written_as_na(tmp_path):
    """None reprostim_* fields are written as 'n/a' and round-trip back to None."""
    model = _make_scans_model(tmp_path)
    # Leave all reprostim_* fields as None (default).
    save_scans_model(model)

    content = Path(model.path).read_text(encoding="utf-8")
    for col in REPROSTIM_COLS:
        assert col in content

    saved = parse_scans_model(model.path)
    r = saved.records[0]
    assert r.reprostim_path is None
    assert r.reprostim_offset is None
    assert r.reprostim_buffer_before is None
    assert r.reprostim_buffer_after is None


def test_save_scans_model_preserves_existing_columns(tmp_path):
    """Existing columns (operator, randstr) are preserved after save."""
    model = _make_scans_model(
        tmp_path, extra_header="\trandstr", extra_values="\tabc123"
    )
    save_scans_model(model)

    saved = parse_scans_model(model.path)
    assert saved.records[0].extra.get("operator") == "n/a"
    assert saved.records[0].extra.get("randstr") == "abc123"


def test_save_scans_model_reprostim_cols_order(tmp_path):
    """reprostim_* columns appear in REPROSTIM_COLS order after existing columns."""
    model = _make_scans_model(tmp_path)
    save_scans_model(model)

    with open(model.path, newline="", encoding="utf-8") as f:
        fieldnames = list(csv.DictReader(f, delimiter="\t").fieldnames or [])

    reprostim_positions = [fieldnames.index(c) for c in REPROSTIM_COLS]
    assert reprostim_positions == sorted(
        reprostim_positions
    ), "reprostim_* columns are not in the expected order"
    # All reprostim_* cols appear after all non-reprostim cols.
    non_reprostim = [i for i, f in enumerate(fieldnames) if f not in REPROSTIM_COLS]
    assert max(non_reprostim) < min(reprostim_positions)


def test_unfilled_reprostim_cols_default_na_and_roundtrip(tmp_path):
    """isotime/video columns are written as n/a, parsed back as None and round-trip
    values."""
    cols = REPROSTIM_COLS[4:]
    assert cols[0] == "reprostim_isotime_start" and cols[-1] == "video_framecount"
    model = _make_scans_model(tmp_path)
    save_scans_model(model)
    with open(model.path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    assert all(r[c] == "n/a" for r in rows for c in cols)

    parsed = parse_scans_model(model.path)
    assert all(getattr(r, c) is None for r in parsed.records for c in cols)

    rec = parsed.records[0]
    rec.reprostim_isotime_start = "2026-01-01T12:00:00"
    rec.video_framecount = 615
    save_scans_model(parsed)
    again = parse_scans_model(model.path).records[0]
    assert again.reprostim_isotime_start == "2026-01-01T12:00:00"
    assert again.video_framecount == 615


def test_qr_cols_not_written_by_bids_inject(tmp_path):
    """qr_* columns belong to bids-qr-inject: bids-inject doesn't add them."""
    assert not set(QR_COLS) & set(REPROSTIM_COLS)
    model = _make_scans_model(tmp_path)
    save_scans_model(model)
    with open(model.path, newline="", encoding="utf-8") as f:
        fieldnames = list(csv.DictReader(f, delimiter="\t").fieldnames or [])
    assert not set(QR_COLS) & set(fieldnames)


def test_existing_qr_cols_preserved(tmp_path):
    """qr_* columns already present in _scans.tsv are kept as-is on save."""
    model = _make_scans_model(
        tmp_path,
        extra_header="\tqr_count\tqr_first_trigger_offset",
        extra_values="\t3\t1.5",
    )
    assert model.records[0].extra["qr_count"] == "3"
    model.records[0].reprostim_path = "video1.mkv"
    save_scans_model(model)
    with open(model.path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    assert rows[0]["qr_count"] == "3"
    assert rows[0]["qr_first_trigger_offset"] == "1.5"
    assert rows[0]["reprostim_path"] == "video1.mkv"


def test_qr_mode_parse_manages_qr_cols_only(tmp_path):
    """In QR mode qr_* cols are managed, reprostim_* cols kept in extra."""
    model = _make_scans_model(
        tmp_path,
        extra_header="\treprostim_path\tqr_count",
        extra_values="\tvideo1.mkv\t3",
    )
    qr_model = parse_scans_model(model.path, InjectMode.QR)
    rec = qr_model.records[0]
    assert rec.qr_count == 3
    assert "qr_count" not in rec.extra
    assert rec.extra["reprostim_path"] == "video1.mkv"


def test_qr_mode_save_writes_qr_cols_and_preserves_reprostim(tmp_path):
    """QR mode fills qr_* cols, leaves reprostim_* values untouched."""
    tsv_model = _make_scans_model(
        tmp_path,
        extra_header="\treprostim_path\treprostim_offset",
        extra_values="\tvideo1.mkv\t560.3",
    )
    model = parse_scans_model(tsv_model.path, InjectMode.QR)
    rec = model.records[0]
    rec.qr_count = 5
    rec.qr_first_trigger_offset = 2.25
    # setting a reprostim field in QR mode must have no effect on output
    rec.reprostim_path = "other.mkv"
    save_scans_model(model, InjectMode.QR)

    with open(model.path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f, delimiter="\t")
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)
    assert set(QR_COLS) <= set(fieldnames)
    assert rows[0]["qr_count"] == "5"
    assert rows[0]["qr_first_trigger_offset"] == "2.25"
    assert rows[0]["qr_first_trigger_abstime"] == "n/a"
    assert rows[0]["reprostim_path"] == "video1.mkv"
    assert rows[0]["reprostim_offset"] == "560.3"
    # QR mode doesn't add reprostim_* cols that weren't there
    assert "reprostim_buffer_before" not in fieldnames


def test_reprostim_mode_ignores_qr_field_changes(tmp_path):
    """REPROSTIM mode doesn't write qr_* from record fields (extra wins)."""
    model = _make_scans_model(tmp_path, extra_header="\tqr_count", extra_values="\t3")
    model.records[0].qr_count = 99
    save_scans_model(model, InjectMode.REPROSTIM)
    with open(model.path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    assert rows[0]["qr_count"] == "3"


def test_save_scans_model_unix_line_endings(tmp_path):
    """Saved file uses Unix line endings (LF only, no CR)."""
    model = _make_scans_model(tmp_path)
    save_scans_model(model)
    raw = Path(model.path).read_bytes()
    assert b"\r" not in raw


def test_save_scans_model_idempotent(tmp_path):
    """Saving twice does not duplicate reprostim_* columns."""
    model = _make_scans_model(tmp_path)
    model.records[0].reprostim_path = "video1.mkv"
    save_scans_model(model)

    model2 = parse_scans_model(model.path)
    model2.records[0].reprostim_path = "video1.mkv"
    save_scans_model(model2)

    with open(model.path, newline="", encoding="utf-8") as f:
        fieldnames = list(csv.DictReader(f, delimiter="\t").fieldnames or [])

    for col in REPROSTIM_COLS:
        assert fieldnames.count(col) == 1, f"Column '{col}' duplicated after two saves"


def test_save_scans_model_handles_readonly_annex_symlink(tmp_path):
    """_scans.tsv itself may be a git-annex symlink to a read-only object
    (a DataLad dataset can annex any file by .gitattributes policy, not only
    large binaries). save_scans_model must remove it first rather than
    raising PermissionError trying to write through the symlink."""
    model = _make_scans_model(tmp_path)
    scans_path = Path(model.path)

    # Simulate a git-annex object store with a read-only object file, and
    # replace the real scans.tsv with a symlink pointing to it.
    annex_object = tmp_path / "annex_object.tsv"
    annex_object.write_text(scans_path.read_text(encoding="utf-8"), encoding="utf-8")
    annex_object.chmod(0o444)
    original_content = scans_path.read_text(encoding="utf-8")
    scans_path.unlink()
    scans_path.symlink_to(annex_object)
    assert scans_path.is_symlink()

    model.records[0].reprostim_path = "video1.mkv"
    save_scans_model(model)

    assert not scans_path.is_symlink(), "symlink should be replaced by a regular file"
    saved = scans_path.read_text(encoding="utf-8")
    assert "video1.mkv" in saved
    # The read-only annex object itself must be untouched.
    assert annex_object.read_text(encoding="utf-8") == original_content


def test_parse_scans_model_stores_orig_content(tmp_path):
    """parse_scans_model keeps the raw file content in orig_content."""
    model = _make_scans_model(tmp_path)
    assert model.orig_content == Path(model.path).read_text(encoding="utf-8")


def test_save_scans_model_unchanged_content_skips_write(tmp_path):
    """Saving a model whose serialised content equals the file on disk does
    not touch the file, so an annexed _scans.tsv symlink stays a symlink."""
    model = _make_scans_model(tmp_path)
    # First save normalises the layout (adds duration/reprostim_* columns).
    save_scans_model(model)
    scans_path = Path(model.path)

    annex_object = tmp_path / "annex_object.tsv"
    annex_object.write_text(scans_path.read_text(encoding="utf-8"), encoding="utf-8")
    annex_object.chmod(0o444)
    scans_path.unlink()
    scans_path.symlink_to(annex_object)

    model2 = parse_scans_model(str(scans_path))
    save_scans_model(model2)

    assert scans_path.is_symlink(), "unchanged file must not be rewritten"


def test_save_scans_model_changed_record_is_written(tmp_path):
    """Modifying a record after loading an already-normalised file triggers
    a write."""
    model = _make_scans_model(tmp_path)
    save_scans_model(model)

    model2 = parse_scans_model(model.path)
    model2.records[0].reprostim_path = "video1.mkv"
    save_scans_model(model2)

    saved = parse_scans_model(model.path)
    assert saved.records[0].reprostim_path == "video1.mkv"


def test_save_scans_model_without_orig_content_always_writes(tmp_path):
    """A model constructed directly (orig_content is None) is always written."""
    scans_path = tmp_path / "sub-qa_ses-20250814_scans.tsv"
    record = ScanRecord(
        filename="func/bold.nii.gz",
        acq_time="2025-08-14T15:06:09.742500",
        kind=ScanRecordKind.NIFTI_GZ,
    )
    model = ScansModel(path=str(scans_path), records=[record])
    assert model.orig_content is None

    save_scans_model(model)

    assert scans_path.exists()
    saved = parse_scans_model(str(scans_path))
    assert saved.records[0].filename == "func/bold.nii.gz"


# ===========================================================================
# _calc_sidecar_json
# ===========================================================================


def test_calc_sidecar_json_nifti_gz():
    sr = ScanRecord(
        filename="func/sub-qa_ses-20250814_task-rest_bold.nii.gz",
        acq_time="2025-01-15T12:00:00",
        kind=ScanRecordKind.NIFTI_GZ,
    )
    assert _calc_sidecar_json(sr) == "func/sub-qa_ses-20250814_task-rest_bold.json"


def test_calc_sidecar_json_nifti_uncompressed():
    sr = ScanRecord(
        filename="func/sub-qa_ses-20250814_task-rest_bold.nii",
        acq_time="2025-01-15T12:00:00",
        kind=ScanRecordKind.NIFTI,
    )
    assert _calc_sidecar_json(sr) == "func/sub-qa_ses-20250814_task-rest_bold.json"


@pytest.mark.parametrize(
    "kind,filename",
    [
        (
            ScanRecordKind.REPROSTIM_VIDEO,
            "func/sub-qa_ses-20250814_acq-faX77_recording-reprostim_video.mkv",
        ),
        (
            ScanRecordKind.REPROSTIM_AUDIO,
            "func/sub-qa_ses-20250814_acq-faX77_recording-reprostim_audio.mkv",
        ),
        (
            ScanRecordKind.REPROSTIM_AUDIOVIDEO,
            "func/sub-qa_ses-20250814_acq-faX77_recording-reprostim_audiovideo.mkv",
        ),
    ],
)
def test_calc_sidecar_json_reprostim_media(kind, filename):
    sr = ScanRecord(filename=filename, acq_time="2025-01-15T12:00:00", kind=kind)
    assert _calc_sidecar_json(sr) == filename[: -len(".mkv")] + ".json"


def test_calc_sidecar_json_unknown_kind_returns_none():
    sr = ScanRecord(
        filename="func/sub-qa_ses-20250814_task-rest_events.tsv",
        acq_time="2025-01-15T12:00:00",
        kind=ScanRecordKind.UNKNOWN,
    )
    assert _calc_sidecar_json(sr) is None


def test_load_scan_metadata_task_name_present(tmp_path):
    """_load_scan_metadata reads TaskName from JSON sidecar."""
    scans_tsv = tmp_path / "sub-qa_ses-20250814_scans.tsv"
    scans_tsv.write_text("filename\tacq_time\n")
    json_sidecar = tmp_path / "func" / "sub-qa_ses-20250814_task-rest_bold.json"
    json_sidecar.parent.mkdir()
    json_sidecar.write_text(
        '{"TaskName": "rest", "RepetitionTime": 2.0, "NumberOfVolumes": 5}'
    )
    record = ScanRecord(
        filename="func/sub-qa_ses-20250814_task-rest_bold.nii.gz",
        acq_time="2025-01-15T12:00:00",
        kind=ScanRecordKind.NIFTI_GZ,
    )
    model = ScansModel(path=str(scans_tsv), records=[record])
    meta = parse_scan_metadata(model, record)
    assert meta is not None
    assert meta.TaskName == "rest"


def test_load_scan_metadata_task_name_absent(tmp_path):
    """parse_scan_metadata sets TaskName to None when key absent from sidecar."""
    scans_tsv = tmp_path / "sub-qa_ses-20250814_scans.tsv"
    scans_tsv.write_text("filename\tacq_time\n")
    json_sidecar = tmp_path / "func" / "sub-qa_ses-20250814_task-rest_bold.json"
    json_sidecar.parent.mkdir()
    json_sidecar.write_text('{"RepetitionTime": 2.0, "NumberOfVolumes": 5}')
    record = ScanRecord(
        filename="func/sub-qa_ses-20250814_task-rest_bold.nii.gz",
        acq_time="2025-01-15T12:00:00",
        kind=ScanRecordKind.NIFTI_GZ,
    )
    model = ScansModel(path=str(scans_tsv), records=[record])
    meta = parse_scan_metadata(model, record)
    assert meta is not None
    assert meta.TaskName is None


def test_load_scan_metadata_task_name_not_in_extra(tmp_path):
    """TaskName is a known key and must not appear in ScanMetadata.extra."""
    scans_tsv = tmp_path / "sub-qa_ses-20250814_scans.tsv"
    scans_tsv.write_text("filename\tacq_time\n")
    json_sidecar = tmp_path / "func" / "sub-qa_ses-20250814_task-rest_bold.json"
    json_sidecar.parent.mkdir()
    json_sidecar.write_text('{"TaskName": "rest", "RepetitionTime": 2.0}')
    record = ScanRecord(
        filename="func/sub-qa_ses-20250814_task-rest_bold.nii.gz",
        acq_time="2025-01-15T12:00:00",
        kind=ScanRecordKind.NIFTI_GZ,
    )
    model = ScansModel(path=str(scans_tsv), records=[record])
    meta = parse_scan_metadata(model, record)
    assert meta is not None
    assert "TaskName" not in meta.extra


# ===========================================================================
# parse_scans_model — row kind
# ===========================================================================


def test_parse_scans_model_computes_kind_from_filename(tmp_path):
    """parse_scans_model is the authoritative point where kind is computed
    (via calc_scan_record_kind) for every row, from its raw filename."""
    tsv = tmp_path / "sub-qa_ses-20250814_scans.tsv"
    _write_scans_tsv(
        tsv,
        [
            "func/sub-qa_ses-20250814_acq-faX77_bold.nii.gz"
            "\t2025-08-14T15:06:09.742500\tn/a\tabc123",
            "func/sub-qa_ses-20250814_acq-faX77"
            "_recording-reprostim_audiovideo.mkv"
            "\t2025-08-14T15:06:04.742500\treprostim:0.0.0\tn/a",
        ],
        "filename\tacq_time\toperator\trandstr",
    )
    model = parse_scans_model(str(tsv))
    assert model.records[0].kind == ScanRecordKind.NIFTI_GZ
    assert model.records[1].kind == ScanRecordKind.REPROSTIM_AUDIOVIDEO


def test_save_scans_model_second_save_skipped(tmp_path):
    """After a write, orig_content is updated, so saving the same model again
    does not reopen the file for writing."""
    model = _make_scans_model(tmp_path)
    model.records[0].reprostim_path = "video1.mkv"

    with patch("reprostim.bids.scans.open", create=True, side_effect=open) as m:
        save_scans_model(model)
        assert m.call_count == 1
        assert model.orig_content == Path(model.path).read_text(encoding="utf-8")

        save_scans_model(model)
        assert m.call_count == 1, "second save of unchanged model must be skipped"


# ===========================================================================
# is_scans_file
# ===========================================================================


def test_is_scans_file_true(tmp_path):
    f = tmp_path / "sub-qa_ses-20250814_scans.tsv"
    f.write_text("filename\tacq_time\n")
    assert is_scans_file(str(f)) is True


def test_is_scans_file_directory_false(tmp_path):
    assert is_scans_file(str(tmp_path)) is False


def test_is_scans_file_non_matching_name_false(tmp_path):
    f = tmp_path / "something.tsv"
    f.write_text("")
    assert is_scans_file(str(f)) is False


# ===========================================================================
# calc_scan_duration_sec
# ===========================================================================


def test_calc_scan_duration_sec_priority1_frame_acquisition():
    # 500 ms → 0.5 s
    r = ScanRecord(
        filename="func/test_bold.nii.gz",
        acq_time="2025-01-15T12:00:00",
        metadata=ScanMetadata(FrameAcquisitionDuration=500.0),
    )
    assert calc_scan_duration_sec(r) == pytest.approx(0.5)


def test_calc_scan_duration_sec_priority2_acquisition_time():
    # 3 volumes with TR=2 s: times 0, 2, 4 s → duration = (4-0)+2 = 6 s
    r = ScanRecord(
        filename="func/test_bold.nii.gz",
        acq_time="2025-01-15T12:00:00",
        metadata=ScanMetadata(AcquisitionTime=["120000", "120002", "120004"]),
    )
    assert calc_scan_duration_sec(r) == pytest.approx(6.0)


def test_calc_scan_duration_sec_priority2_single_element_falls_through():
    # Single AcquisitionTime element → insufficient for Priority 2; falls to Priority 3
    r = ScanRecord(
        filename="func/test_bold.nii.gz",
        acq_time="2025-01-15T12:00:00",
        metadata=ScanMetadata(
            AcquisitionTime=["120000"], RepetitionTime=2.0, NumberOfVolumes=10
        ),
    )
    assert calc_scan_duration_sec(r) == pytest.approx(20.0)


def test_calc_scan_duration_sec_priority3_tr_times_volumes():
    r = ScanRecord(
        filename="func/test_bold.nii.gz",
        acq_time="2025-01-15T12:00:00",
        metadata=ScanMetadata(RepetitionTime=2.5, NumberOfVolumes=8),
    )
    assert calc_scan_duration_sec(r) == pytest.approx(20.0)


def test_calc_scan_duration_sec_no_metadata_returns_none():
    r = ScanRecord(filename="func/test_bold.nii.gz", acq_time="2025-01-15T12:00:00")
    assert calc_scan_duration_sec(r) is None


def test_calc_scan_duration_sec_no_metadata_uses_duration_column():
    r = ScanRecord(
        filename="func/test_bold.nii.gz", acq_time="2025-01-15T12:00:00", duration=12.5
    )
    assert calc_scan_duration_sec(r) == pytest.approx(12.5)


def test_calc_scan_duration_sec_falls_back_to_duration_column():
    r = ScanRecord(
        filename="func/test_bold.nii.gz",
        acq_time="2025-01-15T12:00:00",
        duration=11.0,
        metadata=ScanMetadata(AcquisitionTime=["120000"]),
    )
    assert calc_scan_duration_sec(r) == pytest.approx(11.0)


# ===========================================================================
# calc_scan_start_end_ts
# ===========================================================================


def test_calc_scan_start_end_ts_basic():
    r = ScanRecord(
        filename="func/test_bold.nii.gz",
        acq_time="2025-01-15T12:00:00",
        duration_sec=300.0,
    )
    result = calc_scan_start_end_ts(r)
    assert result is not None
    start, end = result
    assert start == datetime(2025, 1, 15, 12, 0, 0)
    assert end == datetime(2025, 1, 15, 12, 5, 0)


def test_calc_scan_start_end_ts_time_offset():
    r = ScanRecord(
        filename="func/test_bold.nii.gz",
        acq_time="2025-01-15T12:00:00",
        duration_sec=300.0,
    )
    result = calc_scan_start_end_ts(r, time_offset=10.0)
    assert result is not None
    start, end = result
    assert start == datetime(2025, 1, 15, 12, 0, 10)
    assert end == datetime(2025, 1, 15, 12, 5, 10)


def test_calc_scan_start_end_ts_timezone_conversion():
    # BIDS acq_time stored as UTC 17:00; ReproStim is NY (UTC-5 in January)
    # Expected: start shifted to NY 12:00
    r = ScanRecord(
        filename="func/test_bold.nii.gz",
        acq_time="2025-01-15T17:00:00",
        duration_sec=60.0,
    )
    result = calc_scan_start_end_ts(r, reprostim_tz=NY, bids_tz=ZoneInfo("UTC"))
    assert result is not None
    start, end = result
    assert start == datetime(2025, 1, 15, 12, 0, 0)
    assert end == datetime(2025, 1, 15, 12, 1, 0)


def test_calc_scan_start_end_ts_none_duration_returns_none():
    r = ScanRecord(
        filename="func/test_bold.nii.gz",
        acq_time="2025-01-15T12:00:00",
        duration_sec=None,
    )
    assert calc_scan_start_end_ts(r) is None


# ===========================================================================
# upsert_media_row
# ===========================================================================


def test_upsert_media_row_appends_when_not_found():
    scans = ScansModel(
        path="x.tsv",
        records=[ScanRecord(filename="func/a_bold.nii.gz", acq_time="t")],
    )
    media = ScanRecord(filename="func/a_recording-reprostim_video.mkv", acq_time="t2")
    upsert_media_row(scans, media)
    assert len(scans.records) == 2
    assert scans.records[-1] is media


def test_upsert_media_row_updates_in_place_when_found():
    existing = ScanRecord(
        filename="func/a_recording-reprostim_video.mkv",
        acq_time="old",
        reprostim_path="old.mkv",
    )
    scans = ScansModel(
        path="x.tsv",
        records=[ScanRecord(filename="func/a_bold.nii.gz", acq_time="t"), existing],
    )
    updated = ScanRecord(
        filename="func/a_recording-reprostim_video.mkv",
        acq_time="new",
        reprostim_path="new.mkv",
    )
    upsert_media_row(scans, updated)
    assert len(scans.records) == 2
    assert scans.records[1] is updated
    assert scans.records[1].reprostim_path == "new.mkv"


# ===========================================================================
# _parse_bids_int
# ===========================================================================


@pytest.mark.parametrize(
    "value,expected",
    [("42", 42), ("0", 0), ("-3", -3), ("n/a", None), ("", None), (None, None)],
)
def test_parse_bids_int(value, expected):
    assert _parse_bids_int(value) == expected


def test_parse_bids_int_non_integer_raises():
    with pytest.raises(ValueError):
        _parse_bids_int("5.5")


# ===========================================================================
# _get_mode_cols
# ===========================================================================


@pytest.mark.parametrize(
    "mode,expected",
    [
        (InjectMode.REPROSTIM, REPROSTIM_COLS),
        ("reprostim", REPROSTIM_COLS),
        (InjectMode.QR, QR_COLS),
        ("qr", QR_COLS),
    ],
)
def test_get_mode_cols(mode, expected):
    assert _get_mode_cols(mode) == expected


def test_get_mode_cols_unknown_mode_raises():
    with pytest.raises(ValueError):
        _get_mode_cols("unknown")


def test_mode_cols_do_not_overlap():
    assert not set(REPROSTIM_COLS) & set(QR_COLS)
