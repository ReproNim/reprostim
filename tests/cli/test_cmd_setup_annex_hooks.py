# SPDX-FileCopyrightText: 2020-2026 ReproNim ReproStim Team <reprostim@repronim.org>
#
# SPDX-License-Identifier: MIT

"""Tests for the ``setup-annex-hooks`` CLI command (Click layer only)."""

from unittest.mock import patch

import click
import pytest
from click.testing import CliRunner

from reprostim.bids.annex_hooks import Scenario
from reprostim.cli.cmd_setup_annex_hooks import setup_annex_hooks
from reprostim.cli.entrypoint import main


def _invoke(args, ret=0):
    with patch("reprostim.bids.annex_hooks.do_main", return_value=ret) as mock_dm:
        result = CliRunner().invoke(setup_annex_hooks, args)
    return result, mock_dm


def _scenarios_option():
    return next(p for p in setup_annex_hooks.params if p.name == "scenarios")


def test_cli_registered_in_main_group():
    assert main.commands["setup-annex-hooks"] is setup_annex_hooks


def test_cli_choices_match_scenario_enum():
    """The literal click choices must not drift from the Scenario enum."""
    opt = _scenarios_option()
    assert isinstance(opt.type, click.Choice)
    assert list(opt.type.choices) == [s.value for s in Scenario]


def test_cli_defaults(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result, mock_dm = _invoke([])
    assert result.exit_code == 0, result.output
    kw = mock_dm.call_args.kwargs
    assert kw["dataset_home"] == "."
    assert kw["scenarios"] == [Scenario.VIDEOS_CURATION]
    assert kw["dry_run"] is False
    assert kw["force"] is False
    assert kw["verbose"] is False


def test_cli_passes_options(tmp_path):
    result, mock_dm = _invoke(
        ["-d", str(tmp_path), "-s", "VIDEOS-curation", "-n", "-f", "-v"]
    )
    assert result.exit_code == 0, result.output
    kw = mock_dm.call_args.kwargs
    assert kw["dataset_home"] == str(tmp_path)
    assert kw["scenarios"] == [Scenario.VIDEOS_CURATION]
    assert kw["dry_run"] is True
    assert kw["force"] is True
    assert kw["verbose"] is True


def test_cli_scenarios_are_enum_members(tmp_path):
    result, mock_dm = _invoke(["-d", str(tmp_path), "-s", "videos-curation"])
    assert result.exit_code == 0, result.output
    assert all(isinstance(s, Scenario) for s in mock_dm.call_args.kwargs["scenarios"])


def test_cli_unknown_scenario_is_usage_error(tmp_path):
    result, mock_dm = _invoke(["-d", str(tmp_path), "-s", "unknown"])
    assert result.exit_code == 2
    assert "videos-curation" in result.output
    mock_dm.assert_not_called()


def test_cli_dataset_must_exist(tmp_path):
    result, mock_dm = _invoke(["-d", str(tmp_path / "missing")])
    assert result.exit_code == 2
    mock_dm.assert_not_called()


@pytest.mark.parametrize("ret", [0, 1, 3])
def test_cli_exit_code_from_do_main(tmp_path, ret):
    result, _ = _invoke(["-d", str(tmp_path)], ret=ret)
    assert result.exit_code == ret


def test_cli_not_an_annex_dataset_is_an_error(tmp_path):
    """Not mocked: a directory that is no git-annex dataset gives exit code 1."""
    result = CliRunner().invoke(setup_annex_hooks, ["-d", str(tmp_path)])
    assert result.exit_code == 1
    assert "not a git-annex dataset" in result.output
