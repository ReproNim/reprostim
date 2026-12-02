# SPDX-FileCopyrightText: 2020-2026 ReproNim ReproStim Team <reprostim@repronim.org>
#
# SPDX-License-Identifier: MIT

"""Tests for the Datetime / Timezone public API in reprostim.bids.inject."""

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest

from reprostim.__about__ import __version__
from reprostim.bids.dt import dt_parse_bids
from reprostim.bids.inject import (
    BiContext,
    MediaSuffix,
    _calc_bids_output_stem,
    _calc_media_acq_time,
    _calc_media_suffix,
    _calc_scan_duration_sec,
    _calc_scan_start_end_ts,
    _calc_sidecar_json,
    _do_inject_scans_json,
    _find_bids_root,
    _is_scans_file,
    _load_default_scans_json,
    _parse_scan_metadata,
    _parse_scans_model,
    _save_scans_model,
    _upsert_media_row,
    do_main,
)
from reprostim.bids.scans import (
    _BASIC_COLS,
    _QR_COLS,
    _REPROSTIM_COLS,
    InjectMode,
    ScanMetadata,
    ScanRecord,
    ScanRecordKind,
    ScansModel,
)
from reprostim.video.media_info import AudioInfo, VideoInfo
from reprostim.video.split import SplitResult
from tests.bids.helpers import (
    _BIDS_FIXTURE,
    _SCANS_TSV,
    _VA_V1,
    _VA_V2,
    _VA_V3,
    _copy_bids_fixture,
    _write_videos_tsv,
)

# ---------------------------------------------------------------------------
# Shared fixtures / helpers
# ---------------------------------------------------------------------------

UTC = timezone.utc
NY = ZoneInfo("America/New_York")  # UTC-5 (winter) / UTC-4 (summer)
BERLIN = ZoneInfo("Europe/Berlin")  # UTC+1 (winter) / UTC+2 (summer)

# A fixed naive datetime in winter so UTC offset is deterministic (-5 for NY)
_WINTER_NAIVE = datetime(2025, 1, 15, 12, 0, 0)  # 2025-01-15 12:00:00
_SUMMER_NAIVE = datetime(2025, 8, 14, 15, 6, 9, 742500)  # 2025-08-14 (DST)


# ===========================================================================
# _is_scans_file
# ===========================================================================


def test_is_scans_file_true(tmp_path):
    f = tmp_path / "sub-qa_ses-20250814_scans.tsv"
    f.write_text("filename\tacq_time\n")
    assert _is_scans_file(str(f)) is True


def test_is_scans_file_directory_false(tmp_path):
    assert _is_scans_file(str(tmp_path)) is False


def test_is_scans_file_non_matching_name_false(tmp_path):
    f = tmp_path / "something.tsv"
    f.write_text("")
    assert _is_scans_file(str(f)) is False


# ===========================================================================
# _parse_scans_model — reprostim_* columns
# ===========================================================================


def _write_scans_tsv(path: Path, rows: list[str], header: str) -> None:
    path.write_text("\n".join([header] + rows) + "\n", encoding="utf-8")


def test_parse_scans_model_reprostim_cols_absent(tmp_path):
    """reprostim_* fields default to None when columns are not in the TSV."""
    tsv = tmp_path / "sub-qa_ses-20250814_scans.tsv"
    _write_scans_tsv(
        tsv,
        ["func/bold.nii.gz\t2025-08-14T15:06:09.742500\tn/a\tabc123"],
        "filename\tacq_time\toperator\trandstr",
    )
    model = _parse_scans_model(str(tsv))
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
    model = _parse_scans_model(str(tsv))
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
    model = _parse_scans_model(str(tsv))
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
    model = _parse_scans_model(str(tsv))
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
    model = _parse_scans_model(str(tsv))
    for col in _REPROSTIM_COLS:
        assert col not in model.records[0].extra


# ===========================================================================
# _save_scans_model
# ===========================================================================


def _make_scans_model(tmp_path: Path, extra_header="", extra_values="") -> ScansModel:
    """Write a minimal _scans.tsv and parse it into a ScansModel."""
    header = "filename\tacq_time\toperator" + extra_header
    row = "func/bold.nii.gz\t2025-08-14T15:06:09.742500\tn/a" + extra_values
    tsv = tmp_path / "sub-qa_ses-20250814_scans.tsv"
    _write_scans_tsv(tsv, [row], header)
    return _parse_scans_model(str(tsv))


def test_save_scans_model_appends_reprostim_cols(tmp_path):
    """reprostim_* columns are appended to the right of existing columns."""
    model = _make_scans_model(tmp_path)
    model.records[0].reprostim_path = "video1.mkv"
    model.records[0].reprostim_offset = 560.3
    model.records[0].reprostim_buffer_before = 10.0
    model.records[0].reprostim_buffer_after = 10.0

    _save_scans_model(model)

    saved = _parse_scans_model(model.path)
    r = saved.records[0]
    assert r.reprostim_path == "video1.mkv"
    assert r.reprostim_offset == 560.3
    assert r.reprostim_buffer_before == 10.0
    assert r.reprostim_buffer_after == 10.0


def test_save_scans_model_none_written_as_na(tmp_path):
    """None reprostim_* fields are written as 'n/a' and round-trip back to None."""
    model = _make_scans_model(tmp_path)
    # Leave all reprostim_* fields as None (default).
    _save_scans_model(model)

    content = Path(model.path).read_text(encoding="utf-8")
    for col in _REPROSTIM_COLS:
        assert col in content

    saved = _parse_scans_model(model.path)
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
    _save_scans_model(model)

    saved = _parse_scans_model(model.path)
    assert saved.records[0].extra.get("operator") == "n/a"
    assert saved.records[0].extra.get("randstr") == "abc123"


def test_save_scans_model_reprostim_cols_order(tmp_path):
    """reprostim_* columns appear in _REPROSTIM_COLS order after existing columns."""
    model = _make_scans_model(tmp_path)
    _save_scans_model(model)

    with open(model.path, newline="", encoding="utf-8") as f:
        fieldnames = list(csv.DictReader(f, delimiter="\t").fieldnames or [])

    reprostim_positions = [fieldnames.index(c) for c in _REPROSTIM_COLS]
    assert reprostim_positions == sorted(
        reprostim_positions
    ), "reprostim_* columns are not in the expected order"
    # All reprostim_* cols appear after all non-reprostim cols.
    non_reprostim = [i for i, f in enumerate(fieldnames) if f not in _REPROSTIM_COLS]
    assert max(non_reprostim) < min(reprostim_positions)


def test_unfilled_reprostim_cols_default_na_and_roundtrip(tmp_path):
    """isotime/video columns are written as n/a, parsed back as None and round-trip
    values."""
    cols = _REPROSTIM_COLS[4:]
    assert cols[0] == "reprostim_isotime_start" and cols[-1] == "video_framecount"
    model = _make_scans_model(tmp_path)
    _save_scans_model(model)
    with open(model.path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    assert all(r[c] == "n/a" for r in rows for c in cols)

    parsed = _parse_scans_model(model.path)
    assert all(getattr(r, c) is None for r in parsed.records for c in cols)

    rec = parsed.records[0]
    rec.reprostim_isotime_start = "2026-01-01T12:00:00"
    rec.video_framecount = 615
    _save_scans_model(parsed)
    again = _parse_scans_model(model.path).records[0]
    assert again.reprostim_isotime_start == "2026-01-01T12:00:00"
    assert again.video_framecount == 615


def test_qr_cols_not_written_by_bids_inject(tmp_path):
    """qr_* columns belong to bids-qr-inject: bids-inject doesn't add them."""
    assert not set(_QR_COLS) & set(_REPROSTIM_COLS)
    model = _make_scans_model(tmp_path)
    _save_scans_model(model)
    with open(model.path, newline="", encoding="utf-8") as f:
        fieldnames = list(csv.DictReader(f, delimiter="\t").fieldnames or [])
    assert not set(_QR_COLS) & set(fieldnames)


def test_existing_qr_cols_preserved(tmp_path):
    """qr_* columns already present in _scans.tsv are kept as-is on save."""
    model = _make_scans_model(
        tmp_path,
        extra_header="\tqr_count\tqr_first_trigger_offset",
        extra_values="\t3\t1.5",
    )
    assert model.records[0].extra["qr_count"] == "3"
    model.records[0].reprostim_path = "video1.mkv"
    _save_scans_model(model)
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
    qr_model = _parse_scans_model(model.path, InjectMode.QR)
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
    model = _parse_scans_model(tsv_model.path, InjectMode.QR)
    rec = model.records[0]
    rec.qr_count = 5
    rec.qr_first_trigger_offset = 2.25
    # setting a reprostim field in QR mode must have no effect on output
    rec.reprostim_path = "other.mkv"
    _save_scans_model(model, InjectMode.QR)

    with open(model.path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f, delimiter="\t")
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)
    assert set(_QR_COLS) <= set(fieldnames)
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
    _save_scans_model(model, InjectMode.REPROSTIM)
    with open(model.path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    assert rows[0]["qr_count"] == "3"


def test_load_default_scans_json_base_and_reprostim_only():
    """Default scans.json = base + bids-inject columns, without qr_* ones."""
    default = _load_default_scans_json()
    assert set(_BASIC_COLS) <= set(default)
    assert set(_REPROSTIM_COLS) <= set(default)
    assert not set(_QR_COLS) & set(default)


def test_load_default_scans_json_reprostim_mode_explicit():
    """Explicit REPROSTIM mode matches the default (base + reprostim)."""
    assert _load_default_scans_json(InjectMode.REPROSTIM) == (
        _load_default_scans_json()
    )


def test_load_default_scans_json_qr_mode():
    """QR mode = base + bids-qr-inject columns, without reprostim_* ones."""
    default = _load_default_scans_json(InjectMode.QR)
    assert set(_BASIC_COLS) <= set(default)
    assert set(_QR_COLS) <= set(default)
    assert not set(_REPROSTIM_COLS) & set(default)


def test_load_default_scans_json_accepts_str_mode():
    """Mode may be passed as its string value."""
    assert _load_default_scans_json("qr") == _load_default_scans_json(InjectMode.QR)


def test_save_scans_model_unix_line_endings(tmp_path):
    """Saved file uses Unix line endings (LF only, no CR)."""
    model = _make_scans_model(tmp_path)
    _save_scans_model(model)
    raw = Path(model.path).read_bytes()
    assert b"\r" not in raw


def test_save_scans_model_idempotent(tmp_path):
    """Saving twice does not duplicate reprostim_* columns."""
    model = _make_scans_model(tmp_path)
    model.records[0].reprostim_path = "video1.mkv"
    _save_scans_model(model)

    model2 = _parse_scans_model(model.path)
    model2.records[0].reprostim_path = "video1.mkv"
    _save_scans_model(model2)

    with open(model.path, newline="", encoding="utf-8") as f:
        fieldnames = list(csv.DictReader(f, delimiter="\t").fieldnames or [])

    for col in _REPROSTIM_COLS:
        assert fieldnames.count(col) == 1, f"Column '{col}' duplicated after two saves"


def test_save_scans_model_handles_readonly_annex_symlink(tmp_path):
    """_scans.tsv itself may be a git-annex symlink to a read-only object
    (a DataLad dataset can annex any file by .gitattributes policy, not only
    large binaries). _save_scans_model must remove it first rather than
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
    _save_scans_model(model)

    assert not scans_path.is_symlink(), "symlink should be replaced by a regular file"
    saved = scans_path.read_text(encoding="utf-8")
    assert "video1.mkv" in saved
    # The read-only annex object itself must be untouched.
    assert annex_object.read_text(encoding="utf-8") == original_content


def test_parse_scans_model_stores_orig_content(tmp_path):
    """_parse_scans_model keeps the raw file content in orig_content."""
    model = _make_scans_model(tmp_path)
    assert model.orig_content == Path(model.path).read_text(encoding="utf-8")


def test_save_scans_model_unchanged_content_skips_write(tmp_path):
    """Saving a model whose serialised content equals the file on disk does
    not touch the file, so an annexed _scans.tsv symlink stays a symlink."""
    model = _make_scans_model(tmp_path)
    # First save normalises the layout (adds duration/reprostim_* columns).
    _save_scans_model(model)
    scans_path = Path(model.path)

    annex_object = tmp_path / "annex_object.tsv"
    annex_object.write_text(scans_path.read_text(encoding="utf-8"), encoding="utf-8")
    annex_object.chmod(0o444)
    scans_path.unlink()
    scans_path.symlink_to(annex_object)

    model2 = _parse_scans_model(str(scans_path))
    _save_scans_model(model2)

    assert scans_path.is_symlink(), "unchanged file must not be rewritten"


def test_save_scans_model_second_save_skipped(tmp_path):
    """After a write, orig_content is updated, so saving the same model again
    does not reopen the file for writing."""
    model = _make_scans_model(tmp_path)
    model.records[0].reprostim_path = "video1.mkv"

    with patch("reprostim.bids.inject.open", create=True, side_effect=open) as m:
        _save_scans_model(model)
        assert m.call_count == 1
        assert model.orig_content == Path(model.path).read_text(encoding="utf-8")

        _save_scans_model(model)
        assert m.call_count == 1, "second save of unchanged model must be skipped"


def test_save_scans_model_changed_record_is_written(tmp_path):
    """Modifying a record after loading an already-normalised file triggers
    a write."""
    model = _make_scans_model(tmp_path)
    _save_scans_model(model)

    model2 = _parse_scans_model(model.path)
    model2.records[0].reprostim_path = "video1.mkv"
    _save_scans_model(model2)

    saved = _parse_scans_model(model.path)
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

    _save_scans_model(model)

    assert scans_path.exists()
    saved = _parse_scans_model(str(scans_path))
    assert saved.records[0].filename == "func/bold.nii.gz"


# ===========================================================================
# _load_scan_metadata
# ===========================================================================

_BOLD_JSON = (
    _BIDS_FIXTURE
    / "sub-qa"
    / "ses-20250814"
    / "func"
    / "sub-qa_ses-20250814_task-rest_acq-p2_bold.json"
)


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
    meta = _parse_scan_metadata(model, record)
    assert meta is not None
    assert meta.TaskName == "rest"


def test_load_scan_metadata_task_name_absent(tmp_path):
    """_parse_scan_metadata sets TaskName to None when key absent from sidecar."""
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
    meta = _parse_scan_metadata(model, record)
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
    meta = _parse_scan_metadata(model, record)
    assert meta is not None
    assert "TaskName" not in meta.extra


# ===========================================================================
# _calc_scan_duration_sec
# ===========================================================================


def test_calc_scan_duration_sec_priority1_frame_acquisition():
    # 500 ms → 0.5 s
    r = ScanRecord(
        filename="func/test_bold.nii.gz",
        acq_time="2025-01-15T12:00:00",
        metadata=ScanMetadata(FrameAcquisitionDuration=500.0),
    )
    assert _calc_scan_duration_sec(r) == pytest.approx(0.5)


def test_calc_scan_duration_sec_priority2_acquisition_time():
    # 3 volumes with TR=2 s: times 0, 2, 4 s → duration = (4-0)+2 = 6 s
    r = ScanRecord(
        filename="func/test_bold.nii.gz",
        acq_time="2025-01-15T12:00:00",
        metadata=ScanMetadata(AcquisitionTime=["120000", "120002", "120004"]),
    )
    assert _calc_scan_duration_sec(r) == pytest.approx(6.0)


def test_calc_scan_duration_sec_priority2_single_element_falls_through():
    # Single AcquisitionTime element → insufficient for Priority 2; falls to Priority 3
    r = ScanRecord(
        filename="func/test_bold.nii.gz",
        acq_time="2025-01-15T12:00:00",
        metadata=ScanMetadata(
            AcquisitionTime=["120000"], RepetitionTime=2.0, NumberOfVolumes=10
        ),
    )
    assert _calc_scan_duration_sec(r) == pytest.approx(20.0)


def test_calc_scan_duration_sec_priority3_tr_times_volumes():
    r = ScanRecord(
        filename="func/test_bold.nii.gz",
        acq_time="2025-01-15T12:00:00",
        metadata=ScanMetadata(RepetitionTime=2.5, NumberOfVolumes=8),
    )
    assert _calc_scan_duration_sec(r) == pytest.approx(20.0)


def test_calc_scan_duration_sec_no_metadata_returns_none():
    r = ScanRecord(filename="func/test_bold.nii.gz", acq_time="2025-01-15T12:00:00")
    assert _calc_scan_duration_sec(r) is None


def test_calc_scan_duration_sec_no_metadata_uses_duration_column():
    r = ScanRecord(
        filename="func/test_bold.nii.gz", acq_time="2025-01-15T12:00:00", duration=12.5
    )
    assert _calc_scan_duration_sec(r) == pytest.approx(12.5)


def test_calc_scan_duration_sec_falls_back_to_duration_column():
    r = ScanRecord(
        filename="func/test_bold.nii.gz",
        acq_time="2025-01-15T12:00:00",
        duration=11.0,
        metadata=ScanMetadata(AcquisitionTime=["120000"]),
    )
    assert _calc_scan_duration_sec(r) == pytest.approx(11.0)


# ===========================================================================
# _calc_scan_start_end_ts
# ===========================================================================


def test_calc_scan_start_end_ts_basic():
    r = ScanRecord(
        filename="func/test_bold.nii.gz",
        acq_time="2025-01-15T12:00:00",
        duration_sec=300.0,
    )
    result = _calc_scan_start_end_ts(r)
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
    result = _calc_scan_start_end_ts(r, time_offset=10.0)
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
    result = _calc_scan_start_end_ts(r, reprostim_tz=NY, bids_tz=ZoneInfo("UTC"))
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
    assert _calc_scan_start_end_ts(r) is None


# ===========================================================================
# _calc_media_acq_time
# ===========================================================================


def test_calc_media_acq_time_subtracts_buffer_before():
    result = _calc_media_acq_time("2025-08-14T15:06:09.742500", 5.0)
    assert result == "2025-08-14T15:06:04.742500"


def test_calc_media_acq_time_always_microsecond_precision():
    result = _calc_media_acq_time("2025-08-14T15:06:09", 5.0)
    assert result == "2025-08-14T15:06:04.000000"


# ===========================================================================
# _upsert_media_row
# ===========================================================================


def test_upsert_media_row_appends_when_not_found():
    scans = ScansModel(
        path="x.tsv",
        records=[ScanRecord(filename="func/a_bold.nii.gz", acq_time="t")],
    )
    media = ScanRecord(filename="func/a_recording-reprostim_video.mkv", acq_time="t2")
    _upsert_media_row(scans, media)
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
    _upsert_media_row(scans, updated)
    assert len(scans.records) == 2
    assert scans.records[1] is updated
    assert scans.records[1].reprostim_path == "new.mkv"


# ===========================================================================
# _calc_media_suffix
# ===========================================================================


def test_calc_media_suffix_video_only():
    va = SimpleNamespace(video_res_detected="1920x1080", audio_sr="n/a")
    assert _calc_media_suffix(va) == MediaSuffix.VIDEO


def test_calc_media_suffix_audio_only():
    va = SimpleNamespace(video_res_detected="n/a", audio_sr="44100")
    assert _calc_media_suffix(va) == MediaSuffix.AUDIO


def test_calc_media_suffix_audiovideo():
    va = SimpleNamespace(video_res_detected="1920x1080", audio_sr="44100")
    assert _calc_media_suffix(va) == MediaSuffix.AUDIOVIDEO


def test_calc_media_suffix_neither_returns_none():
    va = SimpleNamespace(video_res_detected="n/a", audio_sr="n/a", name="test.mkv")
    assert _calc_media_suffix(va) is None


def test_parse_scans_model_computes_kind_from_filename(tmp_path):
    """_parse_scans_model is the authoritative point where kind is computed
    (via _calc_scan_record_kind) for every row, from its raw filename."""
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
    model = _parse_scans_model(str(tsv))
    assert model.records[0].kind == ScanRecordKind.NIFTI_GZ
    assert model.records[1].kind == ScanRecordKind.REPROSTIM_AUDIOVIDEO


# ===========================================================================
# _calc_bids_output_stem
# ===========================================================================


def test_calc_bids_output_stem_standard():
    stem, reproin = _calc_bids_output_stem(
        "func/sub-qa_ses-20250814_acq-faX77_bold.nii.gz"
    )
    assert stem == "func/sub-qa_ses-20250814_acq-faX77"
    assert reproin == ""


def test_calc_bids_output_stem_reproin_dup():
    stem, reproin = _calc_bids_output_stem(
        "func/sub-qa_ses-20250814_task-rest_acq-p2_bold__dup-01.nii.gz"
    )
    assert stem == "func/sub-qa_ses-20250814_task-rest_acq-p2"
    assert reproin == "__dup-01"


def test_calc_bids_output_stem_nii_not_gz():
    stem, reproin = _calc_bids_output_stem(
        "func/sub-qa_ses-20250814_acq-faX77_bold.nii"
    )
    assert stem == "func/sub-qa_ses-20250814_acq-faX77"
    assert reproin == ""


# ===========================================================================
# _find_bids_root
# ===========================================================================


def test_find_bids_root_dataset_description(tmp_path):
    (tmp_path / "dataset_description.json").write_text("{}")
    session_dir = tmp_path / "sub-qa" / "ses-20250814"
    session_dir.mkdir(parents=True)
    scans_file = session_dir / "sub-qa_ses-20250814_scans.tsv"
    scans_file.write_text("filename\tacq_time\n")
    assert _find_bids_root(str(scans_file)) == str(tmp_path)


def test_find_bids_root_fallback_sub_component(tmp_path):
    # No dataset_description.json — fallback uses parent of first sub- component
    session_dir = tmp_path / "sub-qa" / "ses-20250814"
    session_dir.mkdir(parents=True)
    scans_file = session_dir / "sub-qa_ses-20250814_scans.tsv"
    scans_file.write_text("filename\tacq_time\n")
    assert _find_bids_root(str(scans_file)) == str(tmp_path)


# ===========================================================================
# Integration tests (synthetic BIDS fixture)
# ===========================================================================


def _run(
    paths,
    videos_tsv,
    *,
    match=".*",
    dry_run=True,
    overwrite="skip",
    layout="nearby",
    reprostim_timezone="UTC",
    bids_timezone="UTC",
    metadata_only=False,
    verbose=False,
    ignore_paths=None,
):
    """Call do_main with sensible test defaults; return (exit_code, output_lines)."""
    output = []
    ret = do_main(
        inject_mode=InjectMode.REPROSTIM,
        paths=paths,
        videos_tsv=videos_tsv,
        # videos_tsv is always written under the test's tmp_path (see
        # _write_videos_tsv); anchoring dataset_home to its directory keeps
        # any scans.json writes inside tmp_path instead of polluting the
        # real CWD when a test calls _run with dry_run=False.
        dataset_home=str(Path(videos_tsv).parent),
        recursive=False,
        match=match,
        buffer_before="0",
        buffer_after="0",
        buffer_policy="flexible",
        time_offset=0.0,
        qr="none",
        layout=layout,
        reprostim_timezone=reprostim_timezone,
        bids_timezone=bids_timezone,
        dry_run=dry_run,
        overwrite=overwrite,
        lock=False,
        metadata_only=metadata_only,
        verbose=verbose,
        ignore_paths=ignore_paths,
        out_func=output.append,
    )
    return ret, output


# ===========================================================================
# _do_inject_scans_json
# ===========================================================================


def _bi_context(dataset_home: str, dry_run: bool = False, out_func=None) -> BiContext:
    """Minimal BiContext for unit-testing _do_inject_scans_json directly."""
    return BiContext(
        dataset_home=dataset_home,
        dry_run=dry_run,
        recursive=False,
        out_func=out_func,
    )


def test_do_inject_scans_json_creates_when_missing(tmp_path):
    """scans.json doesn't exist yet -> created verbatim from the default sample."""
    out = []
    ctx = _bi_context(str(tmp_path), out_func=out.append)

    _do_inject_scans_json(ctx)

    scans_json = tmp_path / "scans.json"
    assert scans_json.is_file()
    assert json.loads(scans_json.read_text()) == _load_default_scans_json()
    assert any("Created" in line for line in out)


def test_do_inject_scans_json_qr_mode_uses_qr_sample(tmp_path):
    """With inject_mode=QR, scans.json is created from base + qr columns."""
    ctx = BiContext(
        dataset_home=str(tmp_path),
        inject_mode=InjectMode.QR,
        dry_run=False,
        recursive=False,
    )

    _do_inject_scans_json(ctx)

    created = json.loads((tmp_path / "scans.json").read_text())
    assert created == _load_default_scans_json(InjectMode.QR)
    assert not set(_REPROSTIM_COLS) & set(created)


def test_do_inject_scans_json_noop_when_all_fields_present(tmp_path):
    """scans.json already has every default field -> left byte-for-byte untouched."""
    scans_json = tmp_path / "scans.json"
    default = _load_default_scans_json()
    # Extra custom field alongside every default field.
    content = {**default, "operator": {"Description": "Custom, non-default field"}}
    original_text = json.dumps(content, indent=2)
    scans_json.write_text(original_text)

    ctx = _bi_context(str(tmp_path))
    _do_inject_scans_json(ctx)

    assert scans_json.read_text() == original_text


def test_do_inject_scans_json_appends_missing_fields(tmp_path):
    """scans.json is missing some default fields -> only those are appended."""
    scans_json = tmp_path / "scans.json"
    default = _load_default_scans_json()
    assert "reprostim_path" in default and "reprostim_offset" in default
    existing_content = {
        "filename": default["filename"],
        "operator": {"Description": "Custom, non-default field"},
    }
    scans_json.write_text(json.dumps(existing_content, indent=2))

    out = []
    ctx = _bi_context(str(tmp_path), out_func=out.append)
    _do_inject_scans_json(ctx)

    updated = json.loads(scans_json.read_text())
    # Existing (default and custom) fields preserved untouched.
    assert updated["filename"] == default["filename"]
    assert updated["operator"] == {"Description": "Custom, non-default field"}
    # Missing default fields appended.
    for key in default:
        assert updated[key] == default[key]
    assert any("Added missing field" in line for line in out)


def test_do_inject_scans_json_dry_run_does_not_write(tmp_path):
    """--dry-run: reports what would happen but writes nothing."""
    out = []
    ctx = _bi_context(str(tmp_path), dry_run=True, out_func=out.append)

    _do_inject_scans_json(ctx)

    assert not (tmp_path / "scans.json").is_file()
    assert any("[DRY-RUN]" in line and "Would create" in line for line in out)


def test_do_inject_scans_json_dry_run_does_not_write_missing_fields(tmp_path):
    """--dry-run with an existing but incomplete scans.json: reports, doesn't write."""
    scans_json = tmp_path / "scans.json"
    original_text = json.dumps({"filename": _load_default_scans_json()["filename"]})
    scans_json.write_text(original_text)

    out = []
    ctx = _bi_context(str(tmp_path), dry_run=True, out_func=out.append)
    _do_inject_scans_json(ctx)

    assert scans_json.read_text() == original_text
    assert any(
        "[DRY-RUN]" in line and "Would add missing field" in line for line in out
    )


def test_do_inject_scans_json_invalid_json_reports_error_and_leaves_file(tmp_path):
    """A scans.json that fails to parse is reported as an error,
    not overwritten/raised."""
    scans_json = tmp_path / "scans.json"
    scans_json.write_text("{not valid json")

    out = []
    ctx = _bi_context(str(tmp_path), out_func=out.append)
    _do_inject_scans_json(ctx)

    assert scans_json.read_text() == "{not valid json"
    assert ctx.summary.n_errors == 1
    assert len(ctx.summary.errors) == 1
    assert any("ERROR" in line for line in out)


def test_do_main_invokes_scans_json_step_first(tmp_path):
    """do_main's real pipeline creates <dataset_home>/scans.json as its first step."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)
    ret, _output = _run([str(scans_tsv)], videos_tsv, dry_run=False, overwrite="always")

    scans_json = tmp_path / "scans.json"
    assert scans_json.is_file()
    assert json.loads(scans_json.read_text()) == _load_default_scans_json()


def test_do_main_reports_error_when_dataset_home_missing(tmp_path):
    """do_main() returns 1 and reports an error when dataset_home doesn't exist.

    The CLI layer already rejects a missing --dataset path via
    click.Path(exists=True), but do_main() is also callable directly
    (e.g. from other code or tests), so it must not silently accept an
    invalid dataset_home. Reported as a normal error result (matching the
    rest of do_main's error handling) rather than an exception, so it
    propagates as a non-zero CLI exit code via the usual do_main -> ctx.exit()
    path instead of an uncaught traceback.
    """
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)
    out = []
    ret = do_main(
        inject_mode=InjectMode.REPROSTIM,
        paths=[_SCANS_TSV],
        videos_tsv=videos_tsv,
        dataset_home=str(tmp_path / "does-not-exist"),
        recursive=False,
        match=".*",
        buffer_before="0",
        buffer_after="0",
        buffer_policy="flexible",
        time_offset=0.0,
        qr="none",
        layout="nearby",
        reprostim_timezone="UTC",
        bids_timezone="UTC",
        dry_run=True,
        overwrite="skip",
        lock=False,
        verbose=False,
        out_func=out.append,
    )
    assert ret == 1
    assert any("does-not-exist" in line for line in out)


def test_do_main_reports_error_when_dataset_home_is_file(tmp_path):
    """do_main() returns 1 and reports an error when dataset_home is a file,
    not a directory."""
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)
    not_a_dir = tmp_path / "not-a-dir.txt"
    not_a_dir.write_text("")
    out = []
    ret = do_main(
        inject_mode=InjectMode.REPROSTIM,
        paths=[_SCANS_TSV],
        videos_tsv=videos_tsv,
        dataset_home=str(not_a_dir),
        recursive=False,
        match=".*",
        buffer_before="0",
        buffer_after="0",
        buffer_policy="flexible",
        time_offset=0.0,
        qr="none",
        layout="nearby",
        reprostim_timezone="UTC",
        bids_timezone="UTC",
        dry_run=True,
        overwrite="skip",
        lock=False,
        verbose=False,
        out_func=out.append,
    )
    assert ret == 1
    assert any("not-a-dir.txt" in line for line in out)


def test_integration_dry_run_two_matching_videos(tmp_path):
    """Two functional scans each matched by a distinct video → 2 injected,
    1 skipped (anat)."""
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1, _VA_V2)
    ret, output = _run([_SCANS_TSV], videos_tsv)
    assert ret == 0
    summary = next(line for line in output if "injected" in line)
    assert "2 injected" in summary
    assert "1 skipped" in summary
    assert "0 errors" in summary


def test_integration_dry_run_no_matching_video(tmp_path):
    """No videos in TSV → all scans skipped, no errors."""
    videos_tsv = _write_videos_tsv(tmp_path)  # empty
    ret, output = _run([_SCANS_TSV], videos_tsv)
    assert ret == 0
    summary = next(line for line in output if "injected" in line)
    assert "0 injected" in summary
    assert "0 errors" in summary


def test_integration_dry_run_ambiguous_match(tmp_path):
    """Two videos both overlap scan 1 → ambiguous match counted as error."""
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1, _VA_V3)
    # Match only scan 1 (not the __dup-01 variant or anat)
    ret, output = _run(
        [_SCANS_TSV],
        videos_tsv,
        match=r"task-rest_acq-p2_bold\.nii\.gz$",
    )
    assert ret == 1  # non-zero because of error
    summary = next(line for line in output if "injected" in line)
    assert "0 injected" in summary
    assert "1 errors" in summary


def test_integration_dry_run_reproin_dup_suffix(tmp_path):
    """Scan with __dup-01 → output path preserves the suffix."""
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V2)
    # Match only the __dup-01 scan
    ret, output = _run([_SCANS_TSV], videos_tsv, match=r"__dup-01")
    assert ret == 0
    scan_lines = [line for line in output if "[DRY-RUN] scan" in line]
    assert len(scan_lines) == 1
    output_line = next(
        line for line in output if "output" in line and "__dup-01" in line
    )
    assert "__dup-01" in output_line


def test_integration_dry_run_top_stimuli_layout(tmp_path):
    """top-stimuli layout → output path contains a stimuli/ component."""
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)
    ret, output = _run(
        [_SCANS_TSV],
        videos_tsv,
        match=r"task-rest_acq-p2_bold\.nii\.gz$",
        layout="top-stimuli",
    )
    assert ret == 0
    output_line = next(line for line in output if "output" in line)
    assert "stimuli" in output_line


def test_integration_dry_run_match_func_only(tmp_path):
    """match=func/ → anat scan counted as skipped by filter, func scans injected."""
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1, _VA_V2)
    ret, output = _run([_SCANS_TSV], videos_tsv, match=r"^func/")
    assert ret == 0
    summary = next(line for line in output if "injected" in line)
    assert "2 injected" in summary
    assert "1 skipped" in summary  # anat filtered by --match


# ===========================================================================
# Overwrite mode tests
# ===========================================================================

# Relative output path produced for the task-rest_acq-p2 scan (nearby layout,
# audiovideo source) — relative to the session directory containing scans.tsv.
_TASK_REST_OUTPUT_MKV = (
    "func/sub-qa_ses-20250814_task-rest_acq-p2" "_recording-reprostim_audiovideo.mkv"
)
_TASK_REST_OUTPUT_JSON = (
    "func/sub-qa_ses-20250814_task-rest_acq-p2" "_recording-reprostim_audiovideo.json"
)
# regex that matches only the first functional scan (not __dup-01 or anat)
_MATCH_TASK_REST = r"task-rest_acq-p2_bold\.nii\.gz$"


def _pre_create_output(scans_tsv: Path) -> tuple:
    """Create placeholder output mkv and sidecar json next to scans_tsv.

    Returns (mkv_path, json_path) as Path objects.
    """
    ses_dir = scans_tsv.parent
    mkv = ses_dir / _TASK_REST_OUTPUT_MKV
    jsn = ses_dir / _TASK_REST_OUTPUT_JSON
    mkv.parent.mkdir(parents=True, exist_ok=True)
    mkv.write_bytes(b"placeholder")
    jsn.write_text("{}")
    return mkv, jsn


def test_overwrite_skip_skips_when_output_exists(tmp_path):
    """skip mode: existing output → scan counted as skipped, files untouched."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)
    mkv, jsn = _pre_create_output(scans_tsv)

    ret, output = _run(
        [str(scans_tsv)],
        videos_tsv,
        match=_MATCH_TASK_REST,
        overwrite="skip",
    )

    assert ret == 0
    summary = next(line for line in output if "injected" in line)
    assert "0 injected" in summary
    assert mkv.exists()  # untouched
    assert jsn.exists()  # untouched


def test_overwrite_skip_proceeds_when_no_output(tmp_path):
    """skip mode: no existing output → injection proceeds normally."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)

    ret, output = _run(
        [str(scans_tsv)],
        videos_tsv,
        match=_MATCH_TASK_REST,
        overwrite="skip",
    )

    assert ret == 0
    summary = next(line for line in output if "injected" in line)
    assert "1 injected" in summary


def test_overwrite_force_removes_existing_and_reinjects(tmp_path):
    """force mode: existing output → files removed, injection replanned."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)
    mkv, jsn = _pre_create_output(scans_tsv)

    ret, output = _run(
        [str(scans_tsv)],
        videos_tsv,
        match=_MATCH_TASK_REST,
        overwrite="force",
    )

    assert ret == 0
    summary = next(line for line in output if "injected" in line)
    assert "1 injected" in summary
    assert not mkv.exists()  # removed by force
    assert not jsn.exists()  # removed by force


def test_overwrite_always_proceeds_without_removing(tmp_path):
    """always mode: existing output → injection proceeds, files not pre-removed."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)
    mkv, jsn = _pre_create_output(scans_tsv)

    ret, output = _run(
        [str(scans_tsv)],
        videos_tsv,
        match=_MATCH_TASK_REST,
        overwrite="always",
    )

    assert ret == 0
    summary = next(line for line in output if "injected" in line)
    assert "1 injected" in summary
    assert mkv.exists()  # not removed — always just passes through


def test_overwrite_error_fails_when_output_exists(tmp_path):
    """error mode: existing output → counted as error, non-zero exit."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)
    mkv, _ = _pre_create_output(scans_tsv)

    ret, output = _run(
        [str(scans_tsv)],
        videos_tsv,
        match=_MATCH_TASK_REST,
        overwrite="error",
        verbose=True,
    )

    assert ret == 1
    summary = next(line for line in output if "injected" in line)
    assert "0 injected" in summary
    assert "1 errors" in summary
    error_detail = next(
        (line for line in output if "already exists" in line.lower()), None
    )
    assert error_detail is not None
    assert mkv.exists()  # untouched


def test_overwrite_error_proceeds_when_no_output(tmp_path):
    """error mode: no existing output → injection proceeds normally."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)

    ret, output = _run(
        [str(scans_tsv)],
        videos_tsv,
        match=_MATCH_TASK_REST,
        overwrite="error",
    )

    assert ret == 0
    summary = next(line for line in output if "injected" in line)
    assert "1 injected" in summary


# ===========================================================================
# Metadata-only mode (--metadata-only)
# ===========================================================================


def test_metadata_only_existing_media_upserts_without_touching_files(tmp_path):
    """--metadata-only + existing media file → media row upserted with
    recomputed values, but the .mkv/sidecar .json are never touched, and
    --overwrite (set to 'error' here) has no effect."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)
    mkv, jsn = _pre_create_output(scans_tsv)
    mkv_before = mkv.read_bytes()
    jsn_before = jsn.read_text()

    sr = _fake_split_result(
        buffer_before=5.0, buffer_after=3.0, orig_buffer_offset=69.7
    )
    captured = {}

    def _fake_split(**kwargs):
        captured.update(kwargs)
        return 0, [sr]

    with patch("reprostim.video.split.do_main", side_effect=_fake_split):
        ret, output = _run(
            [str(scans_tsv)],
            videos_tsv,
            match=_MATCH_TASK_REST,
            dry_run=False,
            overwrite="error",  # would normally fail — must be bypassed
            metadata_only=True,
        )

    assert ret == 0
    summary = next(line for line in output if "injected" in line)
    assert "1 injected" in summary
    assert "0 errors" in summary

    assert captured["phantom_mode"] is True
    assert captured["sidecar_json"] is None

    # Files on disk are byte-for-byte untouched.
    assert mkv.read_bytes() == mkv_before
    assert jsn.read_text() == jsn_before

    media = _tsv_rows(scans_tsv)[_TASK_REST_OUTPUT_MKV]
    assert media["reprostim_path"] == "video1.mkv"
    assert float(media["reprostim_offset"]) == pytest.approx(69.7)
    assert float(media["reprostim_buffer_before"]) == pytest.approx(5.0)
    assert float(media["reprostim_buffer_after"]) == pytest.approx(3.0)


def test_metadata_only_missing_media_errors(tmp_path):
    """--metadata-only + no existing media file → error, no row upserted,
    split-video is never even invoked (existence check happens first)."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)

    with patch("reprostim.video.split.do_main") as mock_split:
        ret, output = _run(
            [str(scans_tsv)],
            videos_tsv,
            match=_MATCH_TASK_REST,
            dry_run=False,
            metadata_only=True,
        )

    mock_split.assert_not_called()
    assert ret == 1
    summary = next(line for line in output if "injected" in line)
    assert "0 injected" in summary
    assert "1 errors" in summary
    assert _TASK_REST_OUTPUT_MKV not in _tsv_rows(scans_tsv)


def test_metadata_only_dry_run_does_not_modify_file(tmp_path):
    """--metadata-only --dry-run → no _scans.tsv write, same as plain --dry-run."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)
    _pre_create_output(scans_tsv)
    original_content = scans_tsv.read_text(encoding="utf-8")

    with patch("reprostim.video.split.do_main") as mock_split:
        ret, output = _run(
            [str(scans_tsv)],
            videos_tsv,
            match=_MATCH_TASK_REST,
            dry_run=True,
            metadata_only=True,
        )

    mock_split.assert_not_called()
    assert ret == 0
    assert scans_tsv.read_text(encoding="utf-8") == original_content
    summary = next(line for line in output if "injected" in line)
    assert "[DRY-RUN]" in summary
    assert "1 injected" in summary


def test_metadata_only_skips_ffprobe_call(tmp_path):
    """--metadata-only never calls bids_properties_from_ffprobe (no sidecar
    to enrich)."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)
    _pre_create_output(scans_tsv)

    def _fake_split(**kwargs):
        return 0, [_fake_split_result()]

    with patch("reprostim.video.split.do_main", side_effect=_fake_split), patch(
        "reprostim.bids.inject.bids_properties_from_ffprobe"
    ) as mock_ffprobe:
        ret, _ = _run(
            [str(scans_tsv)],
            videos_tsv,
            match=_MATCH_TASK_REST,
            dry_run=False,
            metadata_only=True,
        )

    assert ret == 0
    mock_ffprobe.assert_not_called()


def test_metadata_only_skips_makedirs(tmp_path):
    """--metadata-only never calls os.makedirs for the output directory."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)
    _pre_create_output(scans_tsv)

    def _fake_split(**kwargs):
        return 0, [_fake_split_result()]

    with patch("reprostim.video.split.do_main", side_effect=_fake_split), patch(
        "reprostim.bids.inject.os.makedirs"
    ) as mock_makedirs:
        ret, _ = _run(
            [str(scans_tsv)],
            videos_tsv,
            match=_MATCH_TASK_REST,
            dry_run=False,
            metadata_only=True,
        )

    assert ret == 0
    mock_makedirs.assert_not_called()


def test_metadata_only_excludes_nifti_and_json_from_existence_check(tmp_path):
    """The existence check applies only to the ReproStim .mkv media file —
    not the sidecar .json (missing here) and not the NIfTI acquisition file."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)
    ses_dir = scans_tsv.parent
    mkv = ses_dir / _TASK_REST_OUTPUT_MKV
    mkv.parent.mkdir(parents=True, exist_ok=True)
    mkv.write_bytes(b"placeholder")
    # Deliberately do NOT create the sidecar .json.

    def _fake_split(**kwargs):
        return 0, [_fake_split_result()]

    with patch("reprostim.video.split.do_main", side_effect=_fake_split):
        ret, output = _run(
            [str(scans_tsv)],
            videos_tsv,
            match=_MATCH_TASK_REST,
            dry_run=False,
            metadata_only=True,
        )

    assert ret == 0
    summary = next(line for line in output if "injected" in line)
    assert "1 injected" in summary


# ===========================================================================
# sidecar_metadata propagation from bids_inject → split_video
# ===========================================================================


def test_call_split_video_passes_task_name_in_sidecar_metadata(tmp_path):
    """_call_split_video passes sidecar_metadata with TaskName to split-video."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)

    captured = {}

    def _fake_split_video_main(**kwargs):
        captured.update(kwargs)
        return 0, []

    with patch("reprostim.video.split.do_main", side_effect=_fake_split_video_main):
        ret, _ = _run(
            [str(scans_tsv)],
            videos_tsv,
            match=_MATCH_TASK_REST,
            overwrite="skip",
            dry_run=False,
        )

    assert ret == 0
    assert "sidecar_metadata" in captured
    assert captured["sidecar_metadata"].get("TaskName") == "rest"


def test_call_split_video_empty_sidecar_metadata_when_no_task_name(tmp_path):
    """_call_split_video passes empty sidecar_metadata when TaskName absent."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V2)

    # Overwrite sidecar JSON to remove TaskName
    sidecar_json = (
        scans_tsv.parent
        / "func"
        / "sub-qa_ses-20250814_task-rest_acq-p2_bold__dup-01.json"
    )
    sidecar_json.write_text('{"RepetitionTime": 2.0, "NumberOfVolumes": 10}')

    captured = {}

    def _fake_split_video_main(**kwargs):
        captured.update(kwargs)
        return 0, []

    with patch("reprostim.video.split.do_main", side_effect=_fake_split_video_main):
        ret, _ = _run(
            [str(scans_tsv)],
            videos_tsv,
            match=r"__dup-01",
            overwrite="skip",
            dry_run=False,
        )

    assert ret == 0
    assert "sidecar_metadata" in captured
    assert captured["sidecar_metadata"] == {}


def test_call_split_video_passes_rfc6381_in_sidecar_metadata(tmp_path):
    """_call_split_video adds VideoCodecRFC6381 and AudioCodecRFC6381
    to sidecar_metadata."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)

    captured = {}

    def _fake_split_video_main(**kwargs):
        captured.update(kwargs)
        return 0, []

    fake_ai = AudioInfo(codec="aac", codec_rfc6381="mp4a.40.2")
    fake_vi = VideoInfo(codec="h264", codec_rfc6381="avc1.640028")

    with patch("reprostim.video.split.do_main", side_effect=_fake_split_video_main):
        with patch(
            "reprostim.bids.properties.get_audio_video_info_ffprobe",
            return_value=(fake_ai, fake_vi),
        ):
            ret, _ = _run(
                [str(scans_tsv)],
                videos_tsv,
                match=_MATCH_TASK_REST,
                overwrite="skip",
                dry_run=False,
            )

    assert ret == 0
    assert "sidecar_metadata" in captured
    assert captured["sidecar_metadata"].get("VideoCodecRFC6381") == "avc1.640028"
    assert captured["sidecar_metadata"].get("AudioCodecRFC6381") == "mp4a.40.2"


def test_call_split_video_passes_bit_depth_and_pixel_format_in_sidecar_metadata(
    tmp_path,
):
    """_call_split_video adds ImageBitDepth and ImagePixelFormat to
    sidecar_metadata via ffprobe."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)

    captured = {}

    def _fake_split_video_main(**kwargs):
        captured.update(kwargs)
        return 0, []

    fake_ai = AudioInfo()
    fake_vi = VideoInfo(codec="h264", bit_depth=10, pix_fmt="yuv420p10le")

    with patch("reprostim.video.split.do_main", side_effect=_fake_split_video_main):
        with patch(
            "reprostim.bids.properties.get_audio_video_info_ffprobe",
            return_value=(fake_ai, fake_vi),
        ):
            ret, _ = _run(
                [str(scans_tsv)],
                videos_tsv,
                match=_MATCH_TASK_REST,
                overwrite="skip",
                dry_run=False,
            )

    assert ret == 0
    assert "sidecar_metadata" in captured
    assert captured["sidecar_metadata"].get("ImageBitDepth") == 10
    assert captured["sidecar_metadata"].get("ImagePixelFormat") == "yuv420p10le"


def test_call_split_video_rfc6381_ffprobe_error_continues(tmp_path):
    """ffprobe failure logs an error but injection still proceeds."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)

    captured = {}

    def _fake_split_video_main(**kwargs):
        captured.update(kwargs)
        return 0, []

    with patch("reprostim.video.split.do_main", side_effect=_fake_split_video_main):
        with patch(
            "reprostim.bids.properties.get_audio_video_info_ffprobe",
            side_effect=RuntimeError("ffprobe not found"),
        ):
            ret, _ = _run(
                [str(scans_tsv)],
                videos_tsv,
                match=_MATCH_TASK_REST,
                overwrite="skip",
                dry_run=False,
            )

    assert ret == 0
    assert "sidecar_metadata" in captured
    assert "VideoCodecRFC6381" not in captured["sidecar_metadata"]
    assert "AudioCodecRFC6381" not in captured["sidecar_metadata"]


# ===========================================================================
# _scans.tsv annotation write-back (integration)
# ===========================================================================


def _fake_split_result(*, buffer_before=5.0, buffer_after=3.0, orig_buffer_offset=69.7):
    """Build a SplitResult with known field values for testing."""
    return SplitResult(
        success=True,
        buffer_before=buffer_before,
        buffer_after=buffer_after,
        orig_buffer_offset=orig_buffer_offset,
    )


def _tsv_rows(path: Path) -> dict:
    """Read TSV into {filename: row_dict}."""
    with open(path, newline="", encoding="utf-8") as f:
        return {r["filename"]: r for r in csv.DictReader(f, delimiter="\t")}


def test_scans_tsv_media_row_not_reprocessed_as_acquisition(tmp_path):
    """Regression: a media row appended mid-loop (via _upsert_media_row) must
    not be revisited by the same `for sr in scans.records` loop as if it were
    an acquisition. Python's list iterator does visit items appended during
    iteration, so the newly built media ScanRecord's `kind` must be set
    explicitly (not left to the UNKNOWN default) in _call_split_video —
    otherwise it would fail the `kind.is_reprostim_media` check and fall
    into the unconditional acquisition-row reset, wiping the reprostim_*
    values it was just given."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)

    sr = _fake_split_result(
        buffer_before=5.0, buffer_after=3.0, orig_buffer_offset=69.7
    )
    call_count = 0

    def _fake_split(**kwargs):
        nonlocal call_count
        call_count += 1
        return 0, [sr]

    with patch("reprostim.video.split.do_main", side_effect=_fake_split):
        _run(
            [str(scans_tsv)],
            videos_tsv,
            # Broad enough to also "match" the media filename appended mid-loop.
            match=".*",
            dry_run=False,
            overwrite="always",
        )

    assert call_count == 1, "split-video should run once, not once per revisit"

    media = _tsv_rows(scans_tsv)[_TASK_REST_OUTPUT_MKV]
    # the isotime/video_* columns (_REPROSTIM_COLS[4:]) are not filled yet (n/a)
    for col in _REPROSTIM_COLS[:4]:
        assert media[col] != "n/a", f"{col} was wiped — media row got reprocessed"


def test_scans_tsv_successful_injection_writes_reprostim_cols(tmp_path):
    """Successful injection → a dedicated media row is written with correct
    reprostim_* values (issue #276), while the source acquisition row's own
    reprostim_* columns are always n/a.

    Also verifies reprostim_path is stored relative to the videos.tsv directory,
    the media row's acq_time/operator, and that non-injected rows receive n/a.
    """
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)  # va.path == "video1.mkv"

    sr = _fake_split_result(
        buffer_before=5.0, buffer_after=3.0, orig_buffer_offset=69.7
    )

    def _fake_split(**kwargs):
        return 0, [sr]

    with patch("reprostim.video.split.do_main", side_effect=_fake_split):
        _run(
            [str(scans_tsv)],
            videos_tsv,
            match=_MATCH_TASK_REST,
            dry_run=False,
            overwrite="always",
        )

    rows = _tsv_rows(scans_tsv)

    # Source acquisition row: reprostim_* always n/a under the new design.
    matched = rows["func/sub-qa_ses-20250814_task-rest_acq-p2_bold.nii.gz"]
    for col in _REPROSTIM_COLS:
        assert matched[col] == "n/a"

    # Dedicated media row carries the real values.
    media = rows[_TASK_REST_OUTPUT_MKV]
    assert media["reprostim_path"] == "video1.mkv"
    assert float(media["reprostim_offset"]) == pytest.approx(69.7)
    assert float(media["reprostim_buffer_before"]) == pytest.approx(5.0)
    assert float(media["reprostim_buffer_after"]) == pytest.approx(3.0)
    # acq_time = acquisition's acq_time (2025-08-14T15:06:09.742500) -
    # buffer_before (5s).
    assert media["acq_time"] == "2025-08-14T15:06:04.742500"
    # operator column pre-exists in the fixture → gets the reprostim:{version} marker.
    assert media["operator"] == f"reprostim:{__version__}"
    assert media["randstr"] == "n/a"

    # Non-injected rows get n/a.
    anat = rows["anat/sub-qa_ses-20250814_T1w.nii.gz"]
    for col in _REPROSTIM_COLS:
        assert anat[col] == "n/a"


def test_scans_tsv_failed_split_clears_stale_reprostim_cols(tmp_path):
    """split-video failure → reprostim_* written as n/a, clearing any stale values."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)

    # Pre-populate reprostim_* with stale values (simulates a prior successful run).
    model = _parse_scans_model(str(scans_tsv))
    for rec in model.records:
        if rec.filename.endswith("task-rest_acq-p2_bold.nii.gz"):
            rec.reprostim_path = "old_video.mkv"
            rec.reprostim_offset = 999.0
            rec.reprostim_buffer_before = 20.0
            rec.reprostim_buffer_after = 20.0
    _save_scans_model(model)

    def _fake_split(**kwargs):
        return 1, []  # failure

    with patch("reprostim.video.split.do_main", side_effect=_fake_split):
        _run(
            [str(scans_tsv)],
            videos_tsv,
            match=_MATCH_TASK_REST,
            dry_run=False,
            overwrite="always",
        )

    matched = _tsv_rows(scans_tsv)[
        "func/sub-qa_ses-20250814_task-rest_acq-p2_bold.nii.gz"
    ]
    for col in _REPROSTIM_COLS:
        assert matched[col] == "n/a", f"{col} should be n/a after failed split"


def test_scans_tsv_rerun_updates_in_place_no_duplication(tmp_path):
    """Re-run over a file that already has a dedicated media row (from a prior
    #276-compliant run) → that row is updated in place, no duplicate row."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)

    # Simulate a prior run that already produced a correct dedicated media row.
    model = _parse_scans_model(str(scans_tsv))
    model.records.append(
        ScanRecord(
            filename=_TASK_REST_OUTPUT_MKV,
            acq_time="2025-08-14T15:06:09.742500",
            extra={"operator": f"reprostim:{__version__}", "randstr": "n/a"},
            reprostim_path="old_video.mkv",
            reprostim_offset=100.0,
            reprostim_buffer_before=0.0,
            reprostim_buffer_after=0.0,
        )
    )
    _save_scans_model(model)
    n_rows_before = len(_tsv_rows(scans_tsv))

    sr = _fake_split_result(
        buffer_before=10.0, buffer_after=8.0, orig_buffer_offset=42.5
    )

    def _fake_split(**kwargs):
        return 0, [sr]

    with patch("reprostim.video.split.do_main", side_effect=_fake_split):
        _run(
            [str(scans_tsv)],
            videos_tsv,
            match=_MATCH_TASK_REST,
            dry_run=False,
            overwrite="always",
        )

    with open(scans_tsv, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f, delimiter="\t")
        fieldnames = list(reader.fieldnames or [])
        rows = {r["filename"]: r for r in reader}

    for col in _REPROSTIM_COLS:
        assert fieldnames.count(col) == 1, f"Column '{col}' duplicated after re-run"
    assert len(rows) == n_rows_before, "media row should be updated, not duplicated"

    media = rows[_TASK_REST_OUTPUT_MKV]
    assert float(media["reprostim_offset"]) == pytest.approx(42.5)
    assert float(media["reprostim_buffer_before"]) == pytest.approx(10.0)
    assert float(media["reprostim_buffer_after"]) == pytest.approx(8.0)
    assert media["reprostim_path"] == "video1.mkv"
    # acq_time refreshed too: acquisition's acq_time - new buffer_before (10s).
    assert media["acq_time"] == "2025-08-14T15:05:59.742500"


def test_scans_tsv_existing_media_row_untouched_when_not_reinjected(tmp_path):
    """An existing media row is left byte-for-byte untouched when this run's
    --match excludes the acquisition it belongs to (not re-injected)."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)

    stale_media_row = ScanRecord(
        filename=_TASK_REST_OUTPUT_MKV,
        acq_time="2025-08-14T15:06:04.742500",
        extra={"operator": f"reprostim:{__version__}", "randstr": "n/a"},
        reprostim_path="video1.mkv",
        reprostim_offset=69.7,
        reprostim_buffer_before=5.0,
        reprostim_buffer_after=3.0,
    )
    model = _parse_scans_model(str(scans_tsv))
    model.records.append(stale_media_row)
    _save_scans_model(model)
    before = _tsv_rows(scans_tsv)[_TASK_REST_OUTPUT_MKV]

    def _fake_split(**kwargs):
        return 0, [_fake_split_result()]

    # --match excludes the task-rest_acq-p2 scan this media row belongs to.
    with patch("reprostim.video.split.do_main", side_effect=_fake_split):
        _run(
            [str(scans_tsv)],
            videos_tsv,
            match=r"__dup-01",
            dry_run=False,
            overwrite="always",
        )

    after = _tsv_rows(scans_tsv)[_TASK_REST_OUTPUT_MKV]
    assert after == before


def test_scans_tsv_migrates_pre_276_layout_in_one_run(tmp_path):
    """A file annotated by the pre-#276 tool (real reprostim_* values on the
    acquisition row, no dedicated media row) is fully migrated by a single run:
    the acquisition row's reprostim_* are reset to n/a and a new media row is
    created — including for a row excluded by --match this run."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)

    # Simulate pre-#276 output: both scan rows have stale real values.
    model = _parse_scans_model(str(scans_tsv))
    for rec in model.records:
        if rec.filename.endswith(
            "task-rest_acq-p2_bold.nii.gz"
        ) or rec.filename.endswith("task-rest_acq-p2_bold__dup-01.nii.gz"):
            rec.reprostim_path = "old_video.mkv"
            rec.reprostim_offset = 100.0
            rec.reprostim_buffer_before = 1.0
            rec.reprostim_buffer_after = 1.0
    _save_scans_model(model)

    sr = _fake_split_result(
        buffer_before=5.0, buffer_after=3.0, orig_buffer_offset=69.7
    )

    def _fake_split(**kwargs):
        return 0, [sr]

    # --match only re-injects task-rest_acq-p2_bold.nii.gz, NOT the __dup-01 row.
    with patch("reprostim.video.split.do_main", side_effect=_fake_split):
        _run(
            [str(scans_tsv)],
            videos_tsv,
            match=_MATCH_TASK_REST,
            dry_run=False,
            overwrite="always",
        )

    rows = _tsv_rows(scans_tsv)

    # Re-injected row: reprostim_* n/a, dedicated media row created.
    matched = rows["func/sub-qa_ses-20250814_task-rest_acq-p2_bold.nii.gz"]
    for col in _REPROSTIM_COLS:
        assert matched[col] == "n/a"
    assert _TASK_REST_OUTPUT_MKV in rows

    # __dup-01 row wasn't re-injected this run (excluded by --match), but its
    # stale reprostim_* values are still forced to n/a on save.
    dup_row = rows["func/sub-qa_ses-20250814_task-rest_acq-p2_bold__dup-01.nii.gz"]
    for col in _REPROSTIM_COLS:
        assert dup_row[col] == "n/a"


def test_scans_tsv_media_rows_sorted_by_acq_time(tmp_path):
    """After processing, records are sorted by acq_time ascending — a media
    row is interleaved right after (chronologically) the acquisition it was
    sliced from, rather than always trailing at the end of the file."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    # V2 covers the __dup-01 scan window (15:13:03); match both func scans so
    # each gets its own media row, sliced from two different fake results.
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1, _VA_V2)

    def _fake_split(**kwargs):
        return 0, [_fake_split_result(buffer_before=2.0)]

    with patch("reprostim.video.split.do_main", side_effect=_fake_split):
        _run(
            [str(scans_tsv)],
            videos_tsv,
            match=r"task-rest_acq-p2_bold(__dup-01)?\.nii\.gz$",
            dry_run=False,
            overwrite="always",
        )

    with open(scans_tsv, newline="", encoding="utf-8") as f:
        filenames = [r["filename"] for r in csv.DictReader(f, delimiter="\t")]

    acq_times = [
        dt_parse_bids(_tsv_rows(scans_tsv)[fn]["acq_time"]) for fn in filenames
    ]
    assert acq_times == sorted(acq_times)


def test_scans_tsv_top_stimuli_layout_creates_no_media_row(tmp_path):
    """--layout top-stimuli → media file is written, but no dedicated media
    row is inserted into _scans.tsv (out of scope for now, spec Open
    Questions #16); the acquisition row's reprostim_* stay n/a."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)

    def _fake_split(**kwargs):
        return 0, [_fake_split_result()]

    with patch("reprostim.video.split.do_main", side_effect=_fake_split):
        _run(
            [str(scans_tsv)],
            videos_tsv,
            match=_MATCH_TASK_REST,
            dry_run=False,
            overwrite="always",
            layout="top-stimuli",
        )

    rows = _tsv_rows(scans_tsv)
    assert _TASK_REST_OUTPUT_MKV not in rows
    matched = rows["func/sub-qa_ses-20250814_task-rest_acq-p2_bold.nii.gz"]
    for col in _REPROSTIM_COLS:
        assert matched[col] == "n/a"


def test_scans_tsv_dry_run_does_not_modify_file(tmp_path):
    """--dry-run → _scans.tsv is not modified even when a video match is found."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)
    original_content = scans_tsv.read_text(encoding="utf-8")

    _run(
        [str(scans_tsv)],
        videos_tsv,
        match=_MATCH_TASK_REST,
        dry_run=True,
        overwrite="always",
    )

    assert scans_tsv.read_text(encoding="utf-8") == original_content


def test_bicontext_metadata_only_defaults_to_false():
    """BiContext.metadata_only defaults to False when not passed."""
    ctx = BiContext(dry_run=True, recursive=False)
    assert ctx.metadata_only is False


def test_bicontext_metadata_only_explicit_true():
    """BiContext.metadata_only stores an explicit True value."""
    ctx = BiContext(dry_run=True, recursive=False, metadata_only=True)
    assert ctx.metadata_only is True


# ---------------------------------------------------------------------------
# --ignore-path
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "patterns,rel,expected",
    [
        ([], "sub-01/ses-01/sub-01_scans.tsv", False),
        (["sub-01"], "sub-01/ses-01/sub-01_scans.tsv", True),
        (["sub-01/"], "sub-01/ses-01/sub-01_scans.tsv", True),
        (["./sub-01/ses-01"], "sub-01/ses-01/func/a.nii.gz", True),
        (["sub-02"], "sub-01/ses-01/sub-01_scans.tsv", False),
        (["*/func/*_rest_*"], "sub-01/func/sub-01_task_rest_bold.nii.gz", True),
        (["*/func/*_rest_*"], "sub-01/anat/sub-01_T1w.nii.gz", False),
    ],
)
def test_is_ignored_patterns(tmp_path, patterns, rel, expected):
    from reprostim.bids.inject import BiContext, _is_ignored_path

    ctx = BiContext(
        dataset_home=str(tmp_path), dry_run=True, recursive=True, ignore_paths=patterns
    )
    assert _is_ignored_path(ctx, str(tmp_path / rel)) is expected


def test_is_ignored_absolute_pattern(tmp_path):
    from reprostim.bids.inject import BiContext, _is_ignored_path

    ctx = BiContext(
        dataset_home=str(tmp_path),
        dry_run=True,
        recursive=True,
        ignore_paths=[str(tmp_path / "sub-01")],
    )
    assert _is_ignored_path(ctx, str(tmp_path / "sub-01" / "x_scans.tsv"))
    assert not _is_ignored_path(ctx, str(tmp_path / "sub-02" / "x_scans.tsv"))


# _run() anchors dataset_home at tmp_path; the fixture lives under tmp_path/bids
_IGNORE_SES_DIR = "bids/sub-qa/ses-20250814"


def test_ignore_path_baseline_processes_scan(tmp_path):
    """Sanity check for the ignore tests below: without --ignore-path the scan is
    processed."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)

    ret, output = _run([str(scans_tsv)], videos_tsv, match=_MATCH_TASK_REST)

    assert ret == 0
    assert any("1 processed" in line for line in output)


def test_ignore_path_scans_file_skipped(tmp_path):
    """An ignored _scans.tsv is not processed at all: no split-video call, file
    untouched, nothing counted in the summary."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)
    original = scans_tsv.read_bytes()

    with patch("reprostim.video.split.do_main") as mock_split:
        ret, output = _run(
            [str(scans_tsv)],
            videos_tsv,
            match=_MATCH_TASK_REST,
            dry_run=False,
            ignore_paths=[f"{_IGNORE_SES_DIR}/*_scans.tsv"],
        )

    mock_split.assert_not_called()
    assert ret == 0
    assert scans_tsv.read_bytes() == original
    summary = next(line for line in output if "processed" in line)
    assert summary == "0 processed, 0 injected, 0 skipped, 0 errors"


def test_ignore_path_scans_dir_skipped(tmp_path):
    """An ignored session directory passed as PATH is skipped as a whole."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)
    original = scans_tsv.read_bytes()

    with patch("reprostim.video.split.do_main") as mock_split:
        ret, output = _run(
            [str(scans_tsv.parent)],
            videos_tsv,
            match=_MATCH_TASK_REST,
            dry_run=False,
            ignore_paths=[_IGNORE_SES_DIR],
        )

    mock_split.assert_not_called()
    assert ret == 0
    assert scans_tsv.read_bytes() == original
    assert any("0 processed" in line for line in output)


def test_ignore_path_scan_row_skipped(tmp_path):
    """Ignored acquisition rows are neither processed nor counted; only the
    remaining (anat) row is evaluated and no media row is created for func."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)

    with patch("reprostim.video.split.do_main") as mock_split:
        ret, output = _run(
            [str(scans_tsv)],
            videos_tsv,
            match=".*",
            dry_run=False,
            ignore_paths=[f"{_IGNORE_SES_DIR}/func/*"],
        )

    for call in mock_split.call_args_list:
        assert "func" not in str(call)
    summary = next(line for line in output if "processed" in line)
    assert summary.startswith("1 processed")
    assert not [f for f in _tsv_rows(scans_tsv) if "recording-reprostim" in f]


def test_ignore_path_all_rows_ignored_nothing_processed(tmp_path):
    """When every row is ignored nothing is processed, split-video is never
    called and no media row is added."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)

    with patch("reprostim.video.split.do_main") as mock_split:
        ret, output = _run(
            [str(scans_tsv)],
            videos_tsv,
            dry_run=False,
            ignore_paths=[f"{_IGNORE_SES_DIR}/func/*", f"{_IGNORE_SES_DIR}/anat/*"],
        )

    mock_split.assert_not_called()
    assert ret == 0
    assert output[-1] == "0 processed, 0 injected, 0 skipped, 0 errors"
    assert not [f for f in _tsv_rows(scans_tsv) if "recording-reprostim" in f]
