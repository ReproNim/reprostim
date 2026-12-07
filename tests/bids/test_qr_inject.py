# SPDX-FileCopyrightText: 2020-2026 ReproNim ReproStim Team <reprostim@repronim.org>
#
# SPDX-License-Identifier: MIT

"""Tests for reprostim.bids.qr_inject and the QR mode of bids inject."""

import csv
import json

import pytest

from reprostim.bids.inject import do_main
from reprostim.bids.qr_inject import (
    QrEventRecord,
    QrEventsModel,
    _load_qrinfo_jsonl,
    build_qr_events,
    calc_qr_columns,
    filter_qr_records,
    save_qr_events,
    update_qr_cols,
)
from reprostim.bids.scans import InjectMode, ScanRecord
from reprostim.qr.parse import QrRecord

_VIDEO = "2025.08.11-08.12.19.844--2025.08.11-09.44.03.638.mkv"
_VIDEO_PATH = f"Videos/2025/08/{_VIDEO}"
_MEDIA = "func/sub-qa_acq-a_recording-reprostim_audiovideo.mkv"


def _qr(time_start, event="trigger", clock="08:14:54.443698"):
    return QrRecord(
        time_start=time_start,
        data={"event": event, "time_formatted": f"2025-08-11T{clock}-04:00"},
    )


def _write_qrinfo(root, records, exit_code=0, name=_VIDEO, summary=True):
    path = root / "derivatives" / "qr" / "2025" / "08" / f"{_VIDEO}.qrinfo.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [r.model_dump_json() for r in records]
    if summary:
        lines.append(
            json.dumps(
                {
                    "type": "ParseSummary",
                    "exit_code": exit_code,
                    "video_file_name": name,
                }
            )
        )
    path.write_text("\n".join(lines) + "\n")
    return path


def _media_row(**kwargs):
    values = dict(
        filename=_MEDIA,
        acq_time="2025-08-11T08:14:47.737500",
        video_duration=10.0,
        reprostim_path=_VIDEO_PATH,
        reprostim_offset=100.0,
    )
    values.update(kwargs)
    return ScanRecord(**values)


def test_load_qrinfo(tmp_path):
    path = _write_qrinfo(tmp_path, [_qr(1.0), _qr(2.0)])
    info = _load_qrinfo_jsonl(str(path))
    assert info.summary.video_file_name == _VIDEO
    assert [r.time_start for r in info.records] == [1.0, 2.0]


def test_update_qr_cols_failed_parsing_raises(tmp_path):
    _write_qrinfo(tmp_path, [_qr(103.0)], exit_code=1)
    row = _media_row(qr_count=5)
    with pytest.raises(ValueError, match="exit_code=1"):
        update_qr_cols(row, str(tmp_path / "videos.tsv"))
    assert row.qr_count == 5


def test_filter_qr_records_window_bounds():
    records = [_qr(t) for t in (99.9, 100.0, 109.9, 110.0)]
    result = filter_qr_records(records, 100.0, 10.0)
    assert [r.time_start for r in result] == [100.0, 109.9]


def test_calc_qr_columns_uses_first_trigger():
    records = [
        _qr(101.0, event="other", clock="08:00:00"),
        _qr(106.5, clock="08:14:54.443698"),
        _qr(108.0, clock="08:14:56"),
    ]
    assert calc_qr_columns(records, 100.0) == {
        "qr_count": 3,
        "qr_first_trigger_offset": 6.5,
        "qr_first_trigger_abstime": "08:14:54.443698",
    }


def test_calc_qr_columns_no_records():
    assert calc_qr_columns([], 100.0) == {
        "qr_count": 0,
        "qr_first_trigger_offset": None,
        "qr_first_trigger_abstime": None,
    }


def test_update_qr_cols(tmp_path):
    _write_qrinfo(tmp_path, [_qr(103.0), _qr(200.0)])
    row = _media_row()
    assert update_qr_cols(row, str(tmp_path / "videos.tsv")) is True
    assert (row.qr_count, row.qr_first_trigger_offset) == (1, 3.0)


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"reprostim_path": None},
        {"reprostim_offset": None},
        {"video_duration": None},
    ],
    ids=["no-jsonl", "no-path", "no-offset", "no-video-duration"],
)
def test_update_qr_cols_unavailable_sets_na(tmp_path, caplog, kwargs):
    row = _media_row(qr_count=5, **kwargs)
    assert update_qr_cols(row, str(tmp_path / "videos.tsv")) is False
    assert row.qr_count is None
    assert "QR columns set to n/a" in caplog.text


def test_update_qr_cols_name_mismatch_raises(tmp_path):
    _write_qrinfo(tmp_path, [], name="other.mkv")
    row = _media_row(qr_count=5)
    with pytest.raises(ValueError):
        update_qr_cols(row, str(tmp_path / "videos.tsv"))
    assert row.qr_count == 5


def _write_dataset(tmp_path):
    scans = tmp_path / "sub-qa_scans.tsv"
    scans.write_text(
        "filename\tacq_time\tvideo_duration\treprostim_path\treprostim_offset\n"
        f"{_MEDIA}\t2025-08-11T08:14:47\t10.0\t{_VIDEO_PATH}\t100.0\n"
        "func/sub-qa_acq-a_bold.nii.gz\t2025-08-11T08:14:50\tn/a\tn/a\tn/a\n"
    )
    videos = tmp_path / "videos.tsv"
    videos.write_text("path\n")
    return scans, videos


def _run_qr(tmp_path, scans, videos, **kwargs):
    args = dict(
        inject_mode=InjectMode.QR,
        paths=[str(scans)],
        videos_tsv=str(videos),
        dataset_home=str(tmp_path),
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
        dry_run=False,
        overwrite="skip",
        lock=False,
        verbose=False,
        out_func=None,
    )
    args.update(kwargs)
    return do_main(**args)


def test_do_main_qr_mode_fills_media_row_only(tmp_path):
    scans, videos = _write_dataset(tmp_path)
    _write_qrinfo(tmp_path, [_qr(103.0)])

    assert _run_qr(tmp_path, scans, videos) == 0

    header, media, nifti = [line.split("\t") for line in scans.read_text().splitlines()]
    assert dict(zip(header, media))["qr_count"] == "1"
    assert dict(zip(header, media))["reprostim_path"] == _VIDEO_PATH
    assert dict(zip(header, nifti))["qr_count"] == "n/a"
    # no media is sliced in QR mode
    assert not list(tmp_path.rglob("*.mkv"))


def test_do_main_qr_mode_missing_jsonl_writes_na(tmp_path):
    scans, videos = _write_dataset(tmp_path)

    assert _run_qr(tmp_path, scans, videos) == 0

    assert scans.read_text().splitlines()[1].endswith("n/a\tn/a\tn/a")


def test_do_main_qr_mode_dry_run_does_not_write(tmp_path):
    scans, videos = _write_dataset(tmp_path)
    _write_qrinfo(tmp_path, [_qr(103.0)])
    original = scans.read_text()

    assert _run_qr(tmp_path, scans, videos, dry_run=True) == 0

    assert scans.read_text() == original


def test_do_main_qr_mode_invalid_jsonl_is_error(tmp_path):
    scans, videos = _write_dataset(tmp_path)
    _write_qrinfo(tmp_path, [], exit_code=1)
    original = scans.read_text()

    assert _run_qr(tmp_path, scans, videos) == 1
    assert scans.read_text() == original


def test_update_qr_cols_ignores_duration_column(tmp_path):
    _write_qrinfo(tmp_path, [_qr(103.0)])
    row = _media_row(duration=10.0, video_duration=None)
    assert update_qr_cols(row, str(tmp_path / "videos.tsv")) is False
    assert row.qr_count is None


def test_qr_event_record_columns_and_defaults():
    event = QrEventRecord(onset=1.5, duration=0.5)
    assert list(QrEventRecord.model_fields) == [
        "onset",
        "duration",
        "trial_type",
        "isotime_start",
        "isotime_end",
        "frame_start",
        "frame_end",
        "data",
    ]
    assert event.trial_type == "qr"
    assert event.data is None


def test_build_qr_events_converts_to_clip_time_and_frames():
    def _record(time_start, frame_start):
        return QrRecord(
            time_start=time_start,
            time_end=time_start + 0.5,
            frame_start=frame_start,
            frame_end=frame_start + 30,
            isotime_start="2025-08-11T08:14:54.411000",
            data={"event": "trigger"},
        )

    # records are given out of order
    model = build_qr_events(
        "a_recording-reprostim_events.tsv",
        [_record(103.0, 6180), _record(101.0, 6060)],
        100.0,
        60.0,
    )
    assert model.path == "a_recording-reprostim_events.tsv"
    events = model.records

    assert [(e.onset, e.duration) for e in events] == [(1.0, 0.5), (3.0, 0.5)]
    assert [(e.frame_start, e.frame_end) for e in events] == [(60, 90), (180, 210)]
    assert events[0].trial_type == "qr"
    assert events[0].isotime_start.isoformat() == "2025-08-11T08:14:54.411000"
    assert events[0].isotime_end is None
    assert events[0].data == {"event": "trigger"}


def test_build_qr_events_no_records():
    assert build_qr_events("a_events.tsv", [], 100.0, 60.0).records == []


def test_save_qr_events_round_trip(tmp_path):
    data = {"event": "trigger", "keys": ["5"], "note": 'a "quoted"\tvalue\n'}
    path = tmp_path / "a_events.tsv"
    event = QrEventRecord(onset=1.0, duration=0.5, data=data)
    save_qr_events(QrEventsModel(path=str(path), records=[event]))

    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f, delimiter="\t")
        assert reader.fieldnames == list(QrEventRecord.model_fields)
        rows = list(reader)

    assert len(rows) == 1
    assert (rows[0]["onset"], rows[0]["trial_type"]) == ("1.0", "qr")
    assert rows[0]["frame_start"] == "n/a"
    assert json.loads(rows[0]["data"]) == data


def test_save_qr_events_empty_writes_header_only(tmp_path):
    path = tmp_path / "a_events.tsv"
    save_qr_events(QrEventsModel(path=str(path)))
    assert path.read_text() == "\t".join(QrEventRecord.model_fields) + "\n"


def test_save_qr_events_replaces_readonly_symlink(tmp_path):
    target = tmp_path / "annexed"
    target.write_text("old")
    target.chmod(0o444)
    path = tmp_path / "a_events.tsv"
    path.symlink_to(target)

    save_qr_events(QrEventsModel(path=str(path)))

    assert not path.is_symlink()
    assert target.read_text() == "old"
