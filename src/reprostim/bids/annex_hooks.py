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
from dataclasses import dataclass
from enum import Enum
from importlib.resources import files
from typing import Callable, List, Optional, Set, Tuple

from pydantic import BaseModel, Field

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

# mapping of scenarios to their marker token, template file name and script
_SCENARIO_METADATA = {
    Scenario.VIDEOS_CURATION: {
        "token": TOKEN_VIDEOS_CURATION,
        "template": "pre-commit-annex.videos-curation.template",
        "script": "reprostim-videos-curation",
    },
    Scenario.NO_ACTION: {
        "token": TOKEN_NO_ACTION,
        "template": "pre-commit-annex.no-action.template",
        "script": None,
    },
}


class AhContext(BaseModel):
    """Context of ``setup-annex-hooks``: the common parameters of ``do_main``
    and of the helpers it calls."""

    dataset_home: str = Field(
        default=".",
        description="Home directory of the dataset (git repository) to "
        "install hooks into. Defaults to the current directory.",
    )
    scenarios: List[Scenario] = Field(
        default_factory=list,
        description="Scenarios to install, see Scenario. Scenario values "
        "such as 'videos-curation' are converted.",
    )
    dry_run: bool = Field(
        default=False,
        description="When True, report what would be installed, write nothing.",
    )
    force: bool = Field(
        default=False,
        description="When True, let 'no-action' go into a hook that has the "
        "'videos-curation' block.",
    )
    verbose: bool = Field(
        default=False,
        description="When True, emit verbose progress output.",
    )
    out_func: Callable[[str], None] = Field(
        default=print,
        description="Callable used for user-facing output (e.g. click.echo), "
        "print by default.",
    )


@dataclass(init=False)
class TextBuffer:
    """Text held in memory as 1-based lines, with the original text to detect changes.

    :ivar lines: Current text split into lines, line endings are kept. The
        only stored copy of the current text.
    :ivar original: The text as loaded, kept to tell whether it was changed.
    """

    lines: List[str]
    original: str

    def __init__(self, text: Optional[str] = None):
        """Create the buffer from text.

        :param text: Initial text, ``None`` or empty for an empty buffer.
        """
        text = text or ""
        self.lines = self._split(text)
        self.original = text

    @property
    def text(self) -> str:
        """Current text, the lines joined. Read-only, computed from ``lines``."""
        return "".join(self.lines)

    @staticmethod
    def _split(text: str) -> List[str]:
        """Split text into lines on ``\\n`` only, every line keeps its ending."""
        return re.findall(r"[^\n]*\n|[^\n]+", text)

    def find_marker(self, marker: str, start_line: int = 1, comment: str = "#") -> int:
        """Find the first 1-based line-no that holds the marker in a comment.

        :param marker: Marker text without the comment prefix.
        :param start_line: 1-based line to start the search from, inclusive,
            a value below 1 means from the first line.
        :param comment: Comment prefix, ``#`` for shell.
        :return: 1-based number of the first matching line, ``-1`` if none.
        """
        if not marker:
            return -1

        n = len(marker)
        k = len(comment)
        for line_no in range(max(start_line, 1), len(self.lines) + 1):
            line = self.lines[line_no - 1]
            if marker not in line:  # cheap pre-check, skips most lines
                continue
            s = line.lstrip(" \t")
            if not s.startswith(comment):
                continue
            s = s[k:].lstrip(" \t")
            if not s.startswith(marker):
                continue
            rest = s[n:]  # the marker must end here: whitespace or line end
            if not rest or rest[0].isspace():
                return line_no
        return -1

    def replace(self, begin: int, end: int, text: str) -> Tuple[int, int]:
        """Replace lines ``begin..end`` with the text, which may be multiline.

        :param begin: 1-based first line to replace.
        :param end: 1-based last line to replace, inclusive.
        :param text: New text, any number of lines.
        :return: 1-based ``(begin, end)`` of the new lines, an empty range
            ``end == begin - 1`` when the text is empty.
        :raises ValueError: When the range is outside of the lines, nothing
            is changed.
        """
        n = len(self.lines)
        if not (1 <= begin <= end <= n):
            raise ValueError(f"invalid line range {begin}..{end} of {n} lines")
        new_lines = self._split(text)
        if new_lines and not new_lines[-1].endswith("\n"):
            new_lines[-1] += "\n"
        first = begin - 1
        self.lines[first:end] = new_lines
        return begin, begin + len(new_lines) - 1

    def append(self, text: str) -> Tuple[int, int]:
        """Append the text, which may be multiline, after the last line.

        :param text: Text to append, any number of lines.
        :return: 1-based ``(begin, end)`` of the appended lines, an empty range
            ``end == begin - 1`` when the text is empty.
        """
        begin = len(self.lines) + 1
        new_lines = self._split(text)
        if not new_lines:
            return begin, begin - 1
        if not new_lines[-1].endswith("\n"):
            new_lines[-1] += "\n"
        if self.lines and not self.lines[-1].endswith("\n"):
            self.lines[-1] += "\n"
        self.lines.extend(new_lines)
        return begin, len(self.lines)


def _find_block(
    buf: TextBuffer, token: str, start_line: int = 1
) -> Optional[Tuple[int, int]]:
    """Find the first block of the token in the text buffer surrounded by comment
    lines with BEGIN and END markers.

    :param buf: Text buffer, e.g. of a git hook.
    :param token: Token of the block, e.g. ``REPROSTIM-VIDEOS-CURATION``.
    :param start_line: 1-based line to start the search for the BEGIN from,
        inclusive, a value below 1 means from the first line. The END is
        always searched after the BEGIN.
    :return: 1-based ``(begin, end)`` line numbers, ``None`` if there is no block.
    """
    begin = buf.find_marker(f"BEGIN {token}", start_line)
    if begin < 0:
        return None
    end = buf.find_marker(f"END {token}", begin + 1)
    if end < 0:
        return None
    return begin, end


def _copy_script(dataset_home: str, script: str) -> None:
    """Copy a hook script of the assets into the hooks directory when it is
    missing or differs from the packaged one.

    :param dataset_home: Dataset (git repo) home directory.
    :param script: Script file name, e.g. ``reprostim-videos-curation``.
    """

    if not script:
        logger.error("Script name is empty, cannot copy")
        return

    text = (_get_assets_hooks_dir() / script).read_text()
    path = get_git_hooks_path(dataset_home, script)

    # if path exists and the content is the same, skip copying
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            old_text = f.read()
        if old_text == text:
            logger.debug(f"Script {script}: already installed")
            return
    # copy the script to the hooks directory and overwrite if it exists
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(path, 0o755)


def _has_block(buf: TextBuffer, token: str) -> bool:
    """Tell whether the text buffer has a block of the token, see ``_find_block``."""
    return _find_block(buf, token) is not None


def _get_assets_hooks_dir():
    """Return the directory of the packaged hook assets (``assets/bids/annex_hooks``).

    :returns: Directory holding the default hook, the scenario templates and
        the hook scripts.
    :rtype: importlib.abc.Traversable
    """
    return files("reprostim") / "assets" / "bids" / "annex_hooks"


def _patch_block(buf: TextBuffer, token: str, template: str) -> Tuple[int, int]:
    """Put the block of a template into the text buffer, replace existing
    if it is already there or append new one.

    :param buf: Text buffer, e.g. of a git hook, changed in place.
    :param token: Token of the block, e.g. ``REPROSTIM-VIDEOS-CURATION``. It
        must be the token of the BEGIN/END lines of the template.
    :param template: File name of the template in the hook assets folder,
        e.g. ``pre-commit-annex.videos-curation.template``.
    :return: 1-based ``(begin, end)`` of the lines the template now occupies.
    :raises FileNotFoundError: When there is no such template.
    """
    text = (_get_assets_hooks_dir() / template).read_text()
    block = _find_block(buf, token)
    if block is None:
        return buf.append(text)
    return buf.replace(block[0], block[1], text)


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


def load_hook(dataset_home: str, hook: str) -> Optional[TextBuffer]:
    """Load a git hook file of the dataset repository into a text buffer.

    :param dataset_home: Dataset (git repo) home directory.
    :param hook: Hook file name, e.g. ``pre-commit-annex``.
    :return: Text buffer of the hook, or ``None`` when the path cannot be
        resolved (a missing directory, a non-repository or a missing ``git``)
        or the hook cannot be read (e.g. it does not exist). Never raises.
    """
    path = get_git_hooks_path(dataset_home, hook)
    if path is None:
        return None
    try:
        with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
            return TextBuffer(f.read())
    except OSError as e:
        logger.debug(f"cannot read {path}: {e}")
        return None


def save_hook(dataset_home: str, hook: str, buf: TextBuffer) -> str:
    """Store the text of the buffer as a git hook file of the dataset repository.

    :param dataset_home: Dataset (git repo) home directory.
    :param hook: Hook file name, e.g. ``pre-commit-annex``.
    :param buf: Text buffer whose current text is stored, it is not changed.
    :return: Path of the hook file.
    :raises ValueError: When the hook path cannot be resolved (a missing
        directory, a non-repository or a missing ``git``).
    :raises OSError: When the file cannot be written.
    """
    path = get_git_hooks_path(dataset_home, hook)
    if path is None:
        raise ValueError(f"cannot resolve the {hook!r} hook path in {dataset_home!r}")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    created = not os.path.exists(path)
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
        f.write(buf.text)
    if created:
        os.chmod(path, 0o755)
    return path


def get_installed_scenarios(
    dataset_home: str = None, text_buf: Optional[TextBuffer] = None
) -> Set[Scenario]:
    """Return the git annex hook scenarios installed in the dataset.

    :param dataset_home: Dataset (git repo) home directory.
    :param text_buf: Optional text buffer of the hook, if already loaded.
    :return: Set of installed scenarios, empty when none.
    """
    res = set()
    tb: Optional[TextBuffer] = text_buf
    if tb is None:
        tb = load_hook(dataset_home, HOOK_PRE_COMMIT_ANNEX)
    if tb is None:
        return res

    # check for the "no-action" scenario
    if _has_block(tb, TOKEN_NO_ACTION):
        res.add(Scenario.NO_ACTION)

    # check for the "videos-curation" scenario
    if _has_block(tb, TOKEN_VIDEOS_CURATION):
        res.add(Scenario.VIDEOS_CURATION)

    return res


def validate_installed_hooks(ctx: AhContext) -> List[str]:
    """Validate the installed ``pre-commit-annex`` hook for the scenarios of
    the context, before anything is written. Checks, for every scenario of
    ``ctx.scenarios``, that the hook has no half block: a ``# BEGIN <token>``
    line with no ``# END <token>`` after it.

    :param ctx: Context, ``dataset_home`` and ``scenarios`` are used.
    :return: Problems found, one message per problem, empty when the hook is
        valid or there is no hook yet.
    """
    tb = load_hook(ctx.dataset_home, HOOK_PRE_COMMIT_ANNEX)
    if tb is None:
        return []

    hook_path = get_git_hooks_path(ctx.dataset_home, HOOK_PRE_COMMIT_ANNEX)

    errors: List[str] = []
    for scenario in dict.fromkeys(ctx.scenarios):
        token = _SCENARIO_METADATA[scenario]["token"]
        if tb.find_marker(f"BEGIN {token}") > 0 and not _has_block(tb, token):
            errors.append(
                f"{hook_path} has '# BEGIN {token}' without a following "
                f"'# END {token}', fix or remove it by hand"
            )
    return errors


def install_scenario(ctx: AhContext, scenario: Scenario) -> None:
    """Copy a hook script of the assets into the hooks directory when it is
    missing or differs from the packaged one.

    :param ctx: Context, ``dataset_home``, ``dry_run`` and ``out_func`` are used.
    :param scenario: Scenario to install.
    """

    sm = _SCENARIO_METADATA[scenario]
    hook_name = HOOK_PRE_COMMIT_ANNEX

    # a missing hook starts from the packaged default hook
    tb: Optional[TextBuffer] = load_hook(ctx.dataset_home, hook_name)
    if tb is None:
        tb = TextBuffer((_get_assets_hooks_dir() / hook_name).read_text())

    scenarios = get_installed_scenarios(ctx.dataset_home, text_buf=tb)
    logger.debug(f"scenarios already installed: {scenarios}")

    if scenario in scenarios and not ctx.force:
        logger.debug(f"scenario {scenario!r} already installed, skip")
        return

    # copy first necessary scripts next to the hook, if any
    # skip in dryrun mode
    if not ctx.dry_run:
        script = sm["script"]
        if script is not None:
            _copy_script(ctx.dataset_home, script)

    # patch the hook with the scenario template
    p_start, p_end = _patch_block(tb, sm["token"], sm["template"])
    logger.debug(
        f"scenario {scenario!r} patched into {hook_name} lines {p_start}-{p_end}"
    )

    if not ctx.dry_run:
        save_hook(ctx.dataset_home, hook_name, tb)


def do_main(
    dataset_home: str,
    scenarios: List[Scenario],
    dry_run: bool = False,
    force: bool = False,
    verbose: bool = False,
    out_func: Callable[[str], None] = print,
) -> int:
    """Install the git hooks of the given scenarios into the dataset repository.

    The ``pre-commit-annex`` hook is created from the packaged default when it
    is missing. Each scenario is a marked block of the hook, appended or, when
    it is already there, replaced with the packaged template, so the foreign
    content of the hook is kept. The script of a scenario is copied next to the
    hook. Nothing is written until all the scenarios pass the checks.

    :param dataset_home: Dataset (git repo) home directory.
    :param scenarios: Scenarios to install, see ``Scenario``.
    :param dry_run: Report what would be installed, write nothing.
    :param force: Let ``no-action`` go into a hook that has the
        ``videos-curation`` block.
    :param verbose: Enable verbose output.
    :param out_func: Function used to print user-facing messages.
    :return: Process exit code, ``0`` on success (including "already
        installed"), ``1`` on an error.
    """
    ctx: AhContext = AhContext(
        dataset_home=dataset_home,
        scenarios=scenarios,
        dry_run=dry_run,
        force=force,
        verbose=verbose,
        out_func=out_func,
    )

    if not is_annex_dataset(ctx.dataset_home):
        ctx.out_func(
            f"ERROR: {ctx.dataset_home!r} is not a git-annex dataset "
            "(a git repository with git-annex initialized)"
        )
        return 1

    # Check existing pre-commit-annex file for an invalid hooks installed
    # ATM refuse to install anything if some hook is invalid (maybe relaxed later)
    errors = validate_installed_hooks(ctx)
    if errors:
        for e in errors:
            logger.error(f"{e}")
            ctx.out_func(f"ERROR: {e}")
        return 1

    # install scenarios
    for s in scenarios:
        install_scenario(ctx, s)

    return 0
