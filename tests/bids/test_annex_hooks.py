# SPDX-FileCopyrightText: 2020-2026 ReproNim ReproStim Team <reprostim@repronim.org>
#
# SPDX-License-Identifier: MIT

"""Tests for ``reprostim.bids.annex_hooks`` (stub: only the public API
surface is covered until the logic is implemented, issue #287)."""

import pytest

from reprostim.bids.annex_hooks import TOKEN_VIDEOS_CURATION, Scenario, do_main


def test_scenario_values():
    assert Scenario.VIDEOS_CURATION.value == "videos-curation"
    # str enum: usable as a plain string
    assert Scenario("videos-curation") is Scenario.VIDEOS_CURATION
    assert Scenario.VIDEOS_CURATION == "videos-curation"


def test_scenario_unknown_value():
    with pytest.raises(ValueError):
        Scenario("unknown")


def test_token_video_curation():
    """The token is the marker `bids-inject` looks for, must not change."""
    assert TOKEN_VIDEOS_CURATION == "REPROSTIM-VIDEOS-CURATION"


def test_do_main_not_implemented(tmp_path):
    with pytest.raises(NotImplementedError):
        do_main(str(tmp_path), [Scenario.VIDEOS_CURATION])
