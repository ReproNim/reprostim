# SPDX-FileCopyrightText: 2020-2026 ReproNim ReproStim Team <reprostim@repronim.org>
#
# SPDX-License-Identifier: MIT

"""
Git-annex hooks of ``setup-annex-hooks``: install a ``pre-commit-annex`` hook
that marks newly added media, `events.tsv`, and ``_scans.tsv`` files with
``distribution-restrictions=sensitive-uncurated``, and check that the hook
is installed.
"""

import logging
import subprocess
from enum import Enum
from typing import Callable, List, Set

# initialize the logger
logger = logging.getLogger(__name__)

# marker token of the "videos-curation" scenario, checked by `bids-inject`
TOKEN_VIDEOS_CURATION: str = "REPROSTIM-VIDEOS-CURATION"


class Scenario(str, Enum):
    """Hook scenario installed by ``setup-annex-hooks``."""

    # mark new videos, events and _scans.tsv files as sensitive-uncurated
    VIDEOS_CURATION = "videos-curation"


def is_annex_dataset(dataset_home: str) -> bool:
    """Tell whether the dataset is a git repository with git-annex initialized.

    :param dataset_home: Dataset (git repo) home directory.
    :return: ``True`` for an initialized git-annex repository.
    """
    try:
        # run: git config --local --get-regexp '^annex\.uuid'
        res = subprocess.run(
            ["git", "config", "--local", "--get-regexp", r"^annex\.uuid"],
            cwd=dataset_home,
            capture_output=True,
            text=True,
        )
        logger.debug(res.stdout)
    except OSError as e:
        logger.debug(f"git config failed in {dataset_home}: {e}")
        return False
    return "annex.uuid" in res.stdout


def get_installed_scenarios(dataset_home: str) -> Set[Scenario]:
    """Return the git annex hook scenarios installed in the dataset.

    :param dataset_home: Dataset (git repo) home directory.
    :return: Set of installed scenarios, empty when none.
    :raises NotImplementedError: Always, until the logic is implemented.
    """
    raise NotImplementedError(
        "get_installed_scenarios is not implemented yet (issue #287)"
    )


def do_main(
    dataset_home: str,
    scenarios: List[Scenario],
    dry_run: bool = False,
    force: bool = False,
    verbose: bool = False,
    out_func: Callable[[str], None] = print,
) -> int:
    """Install the git hooks of the given scenarios into the dataset repository.

    :param dataset_home: Dataset (git repo) home directory.
    :param scenarios: Scenario names to install, see ``Scenario``.
    :param dry_run: Report what would be installed, write nothing.
    :param force: Rewrite the scenario block even if it is up to date.
    :param verbose: Enable verbose output.
    :param out_func: Function used to print user-facing messages.
    :return: Process exit code, ``0`` on success.
    :raises NotImplementedError: Always, until the logic is implemented.
    """
    raise NotImplementedError("setup-annex-hooks is not implemented yet (issue #287)")
