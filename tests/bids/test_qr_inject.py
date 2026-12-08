# SPDX-FileCopyrightText: 2020-2026 ReproNim ReproStim Team <reprostim@repronim.org>
#
# SPDX-License-Identifier: MIT

"""Tests for reprostim.bids.qr_inject and the QR mode of bids inject."""

import csv
import json
from unittest.mock import patch

import pytest

from reprostim.bids.inject import _load_default_events_json, do_main
from reprostim.bids.qr_inject import (
    QrEventRecord,
    QrEventsModel,
    _filter_qr_records,
    _load_qrinfo_jsonl,
    build_qr_events,
    calc_qr_columns,
    load_qrinfo,
    save_qr_events,
    update_qr_cols,
)
from reprostim.bids.scans import InjectMode, ScanRecord
from reprostim.qr.parse import ParseSummary, QrInfo, QrRecord

_VIDEO = "2025.08.11-08.12.19.844--2025.08.11-09.44.03.638.mkv"
_VIDEO_PATH = f"Videos/2025/08/{_VIDEO}"
_MEDIA = "func/sub-qa_acq-a_recording-reprostim_audiovideo.mkv"


def _qr(time_start, event="trigger", clock="08:14:54.443698"):
    frame_start = round(time_start * 60)
    return QrRecord(
        time_start=time_start,
        time_end=time_start + 0.5,
        frame_start=frame_start,
        frame_end=frame_start + 30,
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
                    "video_frame_rate": 60.0,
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


def test_load_qrinfo_jsonl(tmp_path):
    path = _write_qrinfo(tmp_path, [_qr(1.0), _qr(2.0)])
    info = _load_qrinfo_jsonl(str(path))
    assert info.summary.video_file_name == _VIDEO
    assert [r.time_start for r in info.records] == [1.0, 2.0]


def test_filter_qr_records_window_bounds():
    records = [_qr(t) for t in (99.9, 100.0, 109.9, 110.0)]
    info = QrInfo(summary=ParseSummary(), records=records)
    result = _filter_qr_records(info, 100.0, 10.0)
    assert [r.time_start for r in result.records] == [100.0, 109.9]
    assert result.summary is info.summary
    # the source data is not modified
    assert len(info.records) == 4


def test_calc_qr_columns_uses_first_trigger():
    records = [
        _qr(101.0, event="other", clock="08:00:00"),
        _qr(106.5, clock="08:14:54.443698"),
        _qr(108.0, clock="08:14:56"),
    ]
    assert calc_qr_columns(_info(records), 100.0) == {
        "qr_count": 3,
        "qr_first_trigger_offset": 6.5,
        "qr_first_trigger_abstime": "08:14:54.443698",
    }


def test_calc_qr_columns_no_records():
    assert calc_qr_columns(_info([]), 100.0) == {
        "qr_count": 0,
        "qr_first_trigger_offset": None,
        "qr_first_trigger_abstime": None,
    }


def _load(row, tmp_path):
    return load_qrinfo(row, str(tmp_path / "videos.tsv"))


def test_update_qr_cols(tmp_path):
    _write_qrinfo(tmp_path, [_qr(103.0), _qr(200.0)])
    row = _media_row()
    assert update_qr_cols(row, _load(row, tmp_path)) is True
    assert (row.qr_count, row.qr_first_trigger_offset) == (1, 3.0)


def test_update_qr_cols_without_info_sets_na():
    row = _media_row(qr_count=5)
    assert update_qr_cols(row, None) is False
    assert (row.qr_count, row.qr_first_trigger_abstime) == (None, None)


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
def test_load_qrinfo_unavailable_returns_none(tmp_path, caplog, kwargs):
    row = _media_row(**kwargs)
    assert _load(row, tmp_path) is None
    assert "QR data unavailable" in caplog.text


def test_load_qrinfo_reads_each_file_once(tmp_path):
    _write_qrinfo(tmp_path, [_qr(103.0)])
    row = _media_row()
    videos_tsv = str(tmp_path / "videos.tsv")
    cache = {}
    with patch(
        "reprostim.bids.qr_inject._load_qrinfo_jsonl", wraps=_load_qrinfo_jsonl
    ) as mock_load:
        load_qrinfo(row, videos_tsv, cache)
        load_qrinfo(row, videos_tsv, cache)
    assert mock_load.call_count == 1
    assert len(cache) == 1


def test_load_qrinfo_failed_parsing_raises(tmp_path):
    _write_qrinfo(tmp_path, [_qr(103.0)], exit_code=1)
    with pytest.raises(ValueError, match="exit_code=1"):
        _load(_media_row(), tmp_path)


def test_load_qrinfo_name_mismatch_raises(tmp_path):
    _write_qrinfo(tmp_path, [], name="other.mkv")
    with pytest.raises(ValueError):
        _load(_media_row(), tmp_path)


def _write_dataset(tmp_path):
    scans = tmp_path / "sub-qa_scans.tsv"
    scans.write_text(
        "filename\tacq_time\tvideo_duration\treprostim_path\treprostim_offset\n"
        f"{_MEDIA}\t2025-08-11T08:14:47\t10.0\t{_VIDEO_PATH}\t100.0\n"
        "func/sub-qa_acq-a_bold.nii.gz\t2025-08-11T08:14:50\tn/a\tn/a\tn/a\n"
    )
    videos = tmp_path / "videos.tsv"
    videos.write_text("path\n")
    (tmp_path / "func").mkdir()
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


_EVENTS = "func/sub-qa_acq-a_recording-reprostim_events.tsv"


def _read_events(tmp_path):
    with open(tmp_path / _EVENTS, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def _info(records, frame_rate=60.0):
    return QrInfo(
        summary=ParseSummary(video_frame_rate=frame_rate),
        records=records,
    )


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
    info = _info([_record(103.0, 6180), _record(101.0, 6060)])
    model = build_qr_events("a_recording-reprostim_events.tsv", info, 100.0)

    assert model.path == "a_recording-reprostim_events.tsv"
    events = model.records
    assert [(e.onset, e.duration) for e in events] == [(1.0, 0.5), (3.0, 0.5)]
    assert [(e.frame_start, e.frame_end) for e in events] == [(60, 90), (180, 210)]
    assert events[0].trial_type == "qr"
    assert events[0].isotime_start.isoformat() == "2025-08-11T08:14:54.411000"
    assert events[0].isotime_end is None
    assert events[0].data == {"event": "trigger"}


def test_build_qr_events_no_records():
    assert build_qr_events("a_events.tsv", _info([]), 100.0).records == []


def test_save_qr_events_round_trip(tmp_path):
    data = {"event": "trigger", "keys": ["5"], "note": 'a "quoted"\tvalue\n'}
    path = tmp_path / "a_events.tsv"
    event = QrEventRecord(onset=1.0, duration=0.5, data=data)
    save_qr_events(QrEventsModel(path=str(path), records=[event]))

    # the JSON is put in the cell as it is, without CSV quoting
    assert '\t{"event":"trigger","keys":["5"],' in path.read_text()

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


def test_build_qr_events_incomplete_record_raises():
    with pytest.raises(ValueError, match="Incomplete"):
        build_qr_events("a_events.tsv", _info([QrRecord(time_start=101.0)]), 100.0)


def test_build_qr_events_unknown_frame_rate_raises():
    with pytest.raises(ValueError, match="Frame rate"):
        build_qr_events(
            "a_events.tsv",
            _info([_qr(101.0)], frame_rate=None),
            100.0,
        )


def test_do_main_qr_mode_writes_events_file(tmp_path):
    scans, videos = _write_dataset(tmp_path)
    _write_qrinfo(tmp_path, [_qr(103.0), _qr(101.0), _qr(200.0)])

    assert _run_qr(tmp_path, scans, videos) == 0

    rows = _read_events(tmp_path)
    # only the window, in clip time and frames, sorted by onset
    assert [(r["onset"], r["duration"], r["trial_type"]) for r in rows] == [
        ("1.0", "0.5", "qr"),
        ("3.0", "0.5", "qr"),
    ]
    assert [(r["frame_start"], r["frame_end"]) for r in rows] == [
        ("60", "90"),
        ("180", "210"),
    ]
    assert json.loads(rows[0]["data"])["event"] == "trigger"
    # the same records give qr_count
    header, media, _ = [line.split("\t") for line in scans.read_text().splitlines()]
    assert dict(zip(header, media))["qr_count"] == str(len(rows))


def test_do_main_qr_mode_missing_jsonl_writes_no_events(tmp_path):
    scans, videos = _write_dataset(tmp_path)

    assert _run_qr(tmp_path, scans, videos) == 0

    assert not (tmp_path / _EVENTS).exists()


def test_do_main_qr_mode_no_codes_in_window_writes_header_only(tmp_path):
    scans, videos = _write_dataset(tmp_path)
    _write_qrinfo(tmp_path, [_qr(200.0)])

    assert _run_qr(tmp_path, scans, videos) == 0

    assert (tmp_path / _EVENTS).read_text() == (
        "\t".join(QrEventRecord.model_fields) + "\n"
    )


def test_do_main_qr_mode_dry_run_writes_no_events(tmp_path):
    scans, videos = _write_dataset(tmp_path)
    _write_qrinfo(tmp_path, [_qr(103.0)])
    lines = []

    assert _run_qr(tmp_path, scans, videos, dry_run=True, out_func=lines.append) == 0

    assert not (tmp_path / _EVENTS).exists()
    assert any("Would write 1 QR events" in line for line in lines)


@pytest.mark.parametrize(
    "overwrite,exit_code,kept",
    [
        ("skip", 0, True),
        ("error", 1, True),
        ("force", 0, False),
        ("always", 0, False),
    ],
)
def test_do_main_qr_mode_overwrite_policy_for_existing_events(
    tmp_path, overwrite, exit_code, kept
):
    scans, videos = _write_dataset(tmp_path)
    _write_qrinfo(tmp_path, [_qr(103.0)])
    (tmp_path / _EVENTS).write_text("old\n")

    assert _run_qr(tmp_path, scans, videos, overwrite=overwrite) == exit_code

    assert ((tmp_path / _EVENTS).read_text() == "old\n") is kept
    # the _scans.tsv columns are refreshed regardless of the policy
    header, media, _ = [line.split("\t") for line in scans.read_text().splitlines()]
    assert dict(zip(header, media))["qr_count"] == "1"


def test_do_main_qr_mode_incomplete_record_is_row_error(tmp_path):
    scans, videos = _write_dataset(tmp_path)
    _write_qrinfo(tmp_path, [QrRecord(time_start=103.0, data={"event": "trigger"})])
    original = scans.read_text()

    assert _run_qr(tmp_path, scans, videos) == 1

    assert scans.read_text() == original
    assert not (tmp_path / _EVENTS).exists()


def test_load_qrinfo_returns_only_records_of_the_clip(tmp_path):
    _write_qrinfo(tmp_path, [_qr(99.0), _qr(103.0), _qr(200.0)])
    row = _media_row()
    cache = {}
    info = load_qrinfo(row, str(tmp_path / "videos.tsv"), cache)
    assert [r.time_start for r in info.records] == [103.0]
    # the cache keeps the whole file for the other clips of the same video
    assert len(next(iter(cache.values())).records) == 3


def test_default_events_json_describes_every_events_column():
    default = _load_default_events_json()
    assert list(default) == list(QrEventRecord.model_fields)
    assert "qr" in default["trial_type"]["Levels"]


def test_do_main_qr_mode_creates_events_json_when_missing(tmp_path):
    scans, videos = _write_dataset(tmp_path)

    assert _run_qr(tmp_path, scans, videos) == 0

    created = json.loads((tmp_path / "events.json").read_text())
    assert created == _load_default_events_json()


def test_do_main_qr_mode_adds_missing_fields_to_existing_events_json(tmp_path):
    scans, videos = _write_dataset(tmp_path)
    custom = {"LongName": "Task event type", "Levels": {"go": "Go trial"}}
    (tmp_path / "events.json").write_text(json.dumps({"trial_type": custom}))

    assert _run_qr(tmp_path, scans, videos) == 0

    updated = json.loads((tmp_path / "events.json").read_text())
    default = _load_default_events_json()
    # existing fields are kept as they are, the others are added
    assert updated["trial_type"] == custom
    assert {k: v for k, v in updated.items() if k != "trial_type"} == {
        k: v for k, v in default.items() if k != "trial_type"
    }


def test_do_main_qr_mode_complete_events_json_is_not_rewritten(tmp_path):
    scans, videos = _write_dataset(tmp_path)
    text = json.dumps(_load_default_events_json())  # no indent: easy to spot a rewrite
    (tmp_path / "events.json").write_text(text)

    assert _run_qr(tmp_path, scans, videos) == 0

    assert (tmp_path / "events.json").read_text() == text


def test_do_main_qr_mode_dry_run_does_not_create_events_json(tmp_path):
    scans, videos = _write_dataset(tmp_path)
    lines = []

    assert _run_qr(tmp_path, scans, videos, dry_run=True, out_func=lines.append) == 0

    assert not (tmp_path / "events.json").exists()
    assert any("Would create" in line and "events.json" in line for line in lines)
