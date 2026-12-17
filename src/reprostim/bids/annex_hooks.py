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
import os
import re
import subprocess
from enum import Enum
from typing import Callable, List, Optional, Set

# initialize the logger
logger = logging.getLogger(__name__)

# marker token of the "videos-curation" scenario
TOKEN_VIDEOS_CURATION: str = "REPROSTIM-VIDEOS-CURATION"

# marker token of the "no-action" scenario
TOKEN_NO_ACTION: str = "REPROSTIM-NO-ACTION"


class Scenario(str, Enum):
    """Hook scenario installed by ``setup-annex-hooks``."""

    # mark new videos, events and _scans.tsv files as sensitive-uncurated
    VIDEOS_CURATION = "videos-curation"

    # explicit opt-out: a no-action hook, files are deliberately not marked,
    # tools like bids-inject do not warn about a missing hook
    NO_ACTION = "no-action"


# name of the git hook file that all scenarios are patched into
HOOK_PRE_COMMIT_ANNEX: str = "pre-commit-annex"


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


def get_git_hooks_path(git_home: str, hook_name: Optional[str] = None) -> Optional[str]:
    """Return the absolute path of the git hooks directory or of one hook file.

    :param git_home: Git repository home directory.
    :param hook_name: Hook file name, e.g. ``pre-commit-annex``. When not
        specified, the hooks directory is returned.
    :return: Hooks directory, or the hook file path inside it, or ``None``
        when it cannot be resolved (a missing directory, a non-repository
        or a missing ``git``).
    """
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--git-path", "hooks"],
            cwd=git_home,
            capture_output=True,
            text=True,
        )
    except OSError as e:
        logger.debug(f"git rev-parse failed in {git_home}: {e}")
        return None
    out = res.stdout.strip()
    if res.returncode != 0 or not out:
        return None
    # git prints the path relative to its working directory
    path = os.path.abspath(os.path.join(git_home, out))
    return os.path.join(path, hook_name) if hook_name else path


def _has_line(text: str, marker: str) -> bool:
    """Tell whether a comment line of the text starts with the marker.

    :param text: Text of the hook file.
    :param marker: Marker text without ``#``, e.g. ``BEGIN <TOKEN>``.
    :return: ``True`` when such a line exists.
    """
    pat = rf"^[ \t]*#[ \t]*{re.escape(marker)}(?![\w-])"
    return re.search(pat, text, re.MULTILINE) is not None


def get_installed_scenarios(dataset_home: str) -> Set[Scenario]:
    """Return the git annex hook scenarios installed in the dataset.

    :param dataset_home: Dataset (git repo) home directory.
    :return: Set of installed scenarios, empty when none.
    """
    res = set()
    path = get_git_hooks_path(dataset_home, HOOK_PRE_COMMIT_ANNEX)
    if path is None:
        return res
    try:
        with open(path, errors="replace") as f:
            text = f.read()
    except OSError as e:
        logger.debug(f"cannot read {path}: {e}")
        return res

    # check for the "no-action" scenario
    if _has_line(text, f"BEGIN {TOKEN_NO_ACTION}") and _has_line(
        text, f"END {TOKEN_NO_ACTION}"
    ):
        res.add(Scenario.NO_ACTION)

    # check for the "videos-curation" scenario
    if _has_line(text, f"BEGIN {TOKEN_VIDEOS_CURATION}") and _has_line(
        text, f"END {TOKEN_VIDEOS_CURATION}"
    ):
        res.add(Scenario.VIDEOS_CURATION)

    return res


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
