# SPDX-FileCopyrightText: 2020-2026 ReproNim ReproStim Team <reprostim@repronim.org>
#
# SPDX-License-Identifier: MIT

"""Tests for the ``bids-inject`` CLI command (reprostim.cli.cmd_bids_inject)."""

from unittest.mock import patch

from click.testing import CliRunner

from reprostim.cli.cmd_bids_inject import bids_inject
from tests.bids.helpers import _VA_V1, _copy_bids_fixture, _write_videos_tsv


def test_cli_help_renders_without_error():
    """--help exits with code 0 and produces output."""
    result = CliRunner().invoke(bids_inject, ["--help"])
    assert result.exit_code == 0
    assert "Usage" in result.output


def test_cli_missing_videos_option_nonzero_exit(tmp_path):
    """Omitting the required -f/--videos option produces a non-zero exit."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    result = CliRunner().invoke(bids_inject, [str(scans_tsv)])
    assert result.exit_code != 0


def test_cli_nonzero_do_main_result_propagated_to_exit_code(tmp_path):
    """A non-zero do_main() result must become the process exit code.

    Regression test: the command used to `return res` from the Click
    callback, which Click's standalone-mode main() silently discards
    (the process exits 0 no matter what `res` was, unless an exception
    is raised or ctx.exit()/sys.exit() is called explicitly). This is
    the exact bug reported from a real Linux run of bids-inject.
    """
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)

    with patch("reprostim.bids.inject.do_main", return_value=3):
        result = CliRunner().invoke(
            bids_inject,
            [str(scans_tsv), "-f", videos_tsv],
        )
    assert result.exit_code == 3


def test_cli_zero_do_main_result_exits_zero(tmp_path):
    """A zero do_main() result still exits 0 (baseline success case)."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)

    with patch("reprostim.bids.inject.do_main", return_value=0):
        result = CliRunner().invoke(
            bids_inject,
            [str(scans_tsv), "-f", videos_tsv],
        )
    assert result.exit_code == 0


def test_cli_dry_run_short_flag_is_n(tmp_path):
    """`-n` is the --dry-run short flag; forwarded to do_main as dry_run=True.

    Regression test: `--dry-run`'s short flag was changed from `-d` to `-n`
    (rsync/make "no-op" convention) to free up `-d` for a planned
    `--dataset` option.
    """
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)

    with patch("reprostim.bids.inject.do_main", return_value=0) as mock_dm:
        result = CliRunner().invoke(
            bids_inject,
            [str(scans_tsv), "-f", videos_tsv, "-n"],
        )
    assert result.exit_code == 0
    assert mock_dm.call_args.kwargs["dry_run"] is True


def test_cli_dataset_defaults_to_current_directory(tmp_path):
    """--dataset defaults to '.' when not specified."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)

    with patch("reprostim.bids.inject.do_main", return_value=0) as mock_dm:
        result = CliRunner().invoke(
            bids_inject,
            [str(scans_tsv), "-f", videos_tsv],
        )
    assert result.exit_code == 0
    assert mock_dm.call_args.kwargs["dataset_home"] == "."


def test_cli_dataset_short_flag_forwarded(tmp_path):
    """-d/--dataset is forwarded to do_main as dataset_home."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)
    dataset_dir = tmp_path / "dataset"
    dataset_dir.mkdir()

    with patch("reprostim.bids.inject.do_main", return_value=0) as mock_dm:
        result = CliRunner().invoke(
            bids_inject,
            [str(scans_tsv), "-f", videos_tsv, "-d", str(dataset_dir)],
        )
    assert result.exit_code == 0
    assert mock_dm.call_args.kwargs["dataset_home"] == str(dataset_dir)


def test_cli_metadata_only_defaults_to_false(tmp_path):
    """--metadata-only defaults to False when not specified."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)

    with patch("reprostim.bids.inject.do_main", return_value=0) as mock_dm:
        result = CliRunner().invoke(
            bids_inject,
            [str(scans_tsv), "-f", videos_tsv],
        )
    assert result.exit_code == 0
    assert mock_dm.call_args.kwargs["metadata_only"] is False


def test_cli_metadata_only_short_flag_forwarded(tmp_path):
    """-M/--metadata-only is forwarded to do_main as metadata_only=True.

    STUB: only checks CLI → do_main plumbing; --metadata-only has no
    processing behavior implemented yet (see inject-spec.md Metadata-Only
    Mode).
    """
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)

    with patch("reprostim.bids.inject.do_main", return_value=0) as mock_dm:
        result = CliRunner().invoke(
            bids_inject,
            [str(scans_tsv), "-f", videos_tsv, "-M"],
        )
    assert result.exit_code == 0
    assert mock_dm.call_args.kwargs["metadata_only"] is True


def test_cli_dataset_nonexistent_dir_nonzero_exit(tmp_path):
    """A --dataset path that doesn't exist is rejected by Click's Path(exists=True)."""
    scans_tsv = _copy_bids_fixture(tmp_path)
    videos_tsv = _write_videos_tsv(tmp_path, _VA_V1)

    result = CliRunner().invoke(
        bids_inject,
        [str(scans_tsv), "-f", videos_tsv, "-d", str(tmp_path / "missing")],
    )
    assert result.exit_code != 0


def test_cli_ignore_path_repeatable(tmp_path):
    with patch("reprostim.bids.inject.do_main", return_value=0) as m:
        videos = tmp_path / "videos.tsv"
        videos.write_text("")
        res = CliRunner().invoke(
            bids_inject,
            [
                str(tmp_path),
                "-f",
                str(videos),
                "-d",
                str(tmp_path),
                "--ignore-path",
                "sub-01",
                "-i",
                "sub-02/*",
            ],
        )
    assert res.exit_code == 0, res.output
    assert m.call_args.kwargs["ignore_paths"] == ["sub-01", "sub-02/*"]
