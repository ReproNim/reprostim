# SPDX-FileCopyrightText: 2020-2026 ReproNim ReproStim Team <reprostim@repronim.org>
#
# SPDX-License-Identifier: MIT

"""Tests for ``reprostim.bids.annex_hooks`` (stub: only the public API
surface is covered until the logic is implemented, issue #287)."""

import dataclasses
import os
import shutil
import subprocess
from importlib.resources import files

import pytest

from reprostim.bids.annex_hooks import (
    TOKEN_NO_ACTION,
    TOKEN_VIDEOS_CURATION,
    Scenario,
    TextBuffer,
    _has_line,
    do_main,
    get_git_hooks_path,
    get_installed_scenarios,
    is_annex_dataset,
)


def test_scenario_values():
    assert Scenario.VIDEOS_CURATION.value == "videos-curation"
    # str enum: usable as a plain string
    assert Scenario("videos-curation") is Scenario.VIDEOS_CURATION
    assert Scenario.VIDEOS_CURATION == "videos-curation"
    assert Scenario.NO_ACTION.value == "no-action"
    assert Scenario("no-action") is Scenario.NO_ACTION
    # order matters: it is the order of the CLI choices
    assert [s.value for s in Scenario] == ["videos-curation", "no-action"]


def test_scenario_unknown_value():
    with pytest.raises(ValueError):
        Scenario("unknown")


def test_token_video_curation():
    """The token is the marker `bids-inject` looks for, must not change."""
    assert TOKEN_VIDEOS_CURATION == "REPROSTIM-VIDEOS-CURATION"


def test_token_no_action():
    assert TOKEN_NO_ACTION == "REPROSTIM-NO-ACTION"
    assert TOKEN_NO_ACTION != TOKEN_VIDEOS_CURATION


def test_do_main_not_implemented(tmp_path):
    with pytest.raises(NotImplementedError):
        do_main(str(tmp_path), [Scenario.VIDEOS_CURATION])


# ---------------------------------------------------------------------------
# reprostim-videos-curation script, run in real temporary git-annex repos.
# git-annex is slow to start, so the repo is initialized once and copied, and
# each test covers several files.
# ---------------------------------------------------------------------------

FIELD = "distribution-restrictions"
VALUE = "sensitive-uncurated"

SCRIPT = str(
    files("reprostim") / "assets" / "bids" / "annex_hooks" / "reprostim-videos-curation"
)

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git is required")
needs_annex = pytest.mark.skipif(
    shutil.which("git") is None or shutil.which("git-annex") is None,
    reason="git and git-annex are required",
)

# new annexed files that must be marked
MARKED = [
    "sub-01/ses-01/sub-01_ses-01_recording-reprostim_audiovideo.mkv",
    "sub-01/sub-01_recording-reprostim_video__dup-01.mkv",
    "sub-01/sub-01_recording-reprostim_audio.mkv",
    "sub-01/sub-01_recording-reprostim_events.tsv",
    "sub-01/sub-01_recording-reprostim_events__dup-01.tsv",
    "sub-01/sub-01_ses-01_scans.tsv",
]

# new annexed files that must be left alone
IGNORED = [
    "sub-01/sub-01_recording-reprostim_audiovideo.json",  # sidecar
    "sub-01/sub-01_recording-reprostim_video.json",
    "sub-01/sub-01_task-x_bold.nii.gz",
    "sub-01/sub-01_events.json",
    "sub-01/sub-01_scans.json",
    "notes.mkv",
    "participants.tsv",
]


def _git(repo, *args):
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    )


def _run_script(repo, env=None):
    return subprocess.run(
        ["sh", SCRIPT], cwd=repo, capture_output=True, text=True, env=env
    )


def _meta(repo, path):
    return _git(repo, "annex", "metadata", "-g", FIELD, "--", path).stdout.strip()


def _write(repo, path):
    full = os.path.join(repo, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w") as f:
        f.write(f"content of {path} {os.urandom(4).hex()}\n")


def _annex_add(repo, *paths):
    for p in paths:
        _write(repo, p)
    _git(repo, "annex", "add", "--", *paths)


@pytest.fixture(scope="session")
def repo_template(tmp_path_factory):
    r = str(tmp_path_factory.mktemp("annex-template") / "ds")
    os.makedirs(r)
    _git(r, "init", "-q")
    _git(r, "config", "user.name", "Test")
    _git(r, "config", "user.email", "test@example.com")
    _git(r, "annex", "init", "-q", "test")
    return r


@pytest.fixture
def repo(repo_template, tmp_path):
    r = str(tmp_path / "ds")
    shutil.copytree(repo_template, r, symlinks=True)
    return r


@needs_annex
def test_script_marks_only_new_target_files(repo):
    _annex_add(repo, *MARKED, *IGNORED)
    # matching name, but plain git (not annexed)
    plain = "sub-02/sub-02_scans.tsv"
    _write(repo, plain)
    _git(repo, "-c", "annex.largefiles=nothing", "add", "--", plain)

    res = _run_script(repo)
    assert res.returncode == 0, res.stderr
    assert res.stderr == ""
    for p in MARKED:
        assert _meta(repo, p) == VALUE, p
        assert p in res.stdout
    for p in IGNORED:
        assert _meta(repo, p) == "", p
        assert p not in res.stdout
    assert plain not in res.stdout


@needs_annex
def test_script_keeps_existing_value_and_ignores_modified(repo):
    kept = "sub-01/sub-01_recording-reprostim_video.mkv"
    modified = "sub-01/sub-01_recording-reprostim_audio.mkv"

    # committed earlier without metadata, then modified: not a new file
    _annex_add(repo, modified)
    _git(repo, "commit", "-q", "-m", "add", "--no-verify")
    os.remove(os.path.join(repo, modified))
    _annex_add(repo, modified)

    # new file with a value set before, e.g. by a reviewer
    _annex_add(repo, kept)
    _git(repo, "annex", "metadata", "-s", f"{FIELD}=released", "--", kept)

    res = _run_script(repo)
    assert res.returncode == 0, res.stderr
    assert _meta(repo, kept) == "released"
    assert _meta(repo, modified) == ""


@needs_annex
def test_script_marks_unlocked_file(repo):
    path = "sub-01/sub-01_recording-reprostim_video.mkv"
    _annex_add(repo, path)
    _git(repo, "annex", "unlock", "--", path)
    assert not os.path.islink(os.path.join(repo, path))
    res = _run_script(repo)
    assert res.returncode == 0, res.stderr
    assert _meta(repo, path) == VALUE


@needs_annex
def test_script_works_as_pre_commit_hook(repo):
    """Metadata is set from inside the pre-commit hook of a real commit."""
    hook = os.path.join(repo, ".git", "hooks", "pre-commit")
    with open(hook, "a") as f:
        f.write(f'\nsh "{SCRIPT}"\n')
    path = "sub-01/sub-01_recording-reprostim_audiovideo.mkv"
    _annex_add(repo, path)
    res = _git(repo, "commit", "-q", "-m", "add video")
    # git shows hook output on stderr
    assert VALUE in res.stderr
    assert _meta(repo, path) == VALUE


@needs_annex
def test_script_without_git_annex_never_fails(repo):
    """No git-annex on PATH: a warning, exit code 0, nothing marked."""
    if shutil.which("git-annex", path="/usr/bin:/bin"):
        pytest.skip("git-annex is in the system PATH")
    path = "sub-01/sub-01_recording-reprostim_video.mkv"
    _annex_add(repo, path)
    res = _run_script(repo, env=dict(os.environ, PATH="/usr/bin:/bin"))
    assert res.returncode == 0
    assert "git-annex not found" in res.stderr
    assert _meta(repo, path) == ""


def test_script_outside_repo_never_fails(tmp_path):
    res = _run_script(str(tmp_path))
    assert res.returncode == 0


# ---------------------------------------------------------------------------
# is_annex_dataset
# ---------------------------------------------------------------------------


@needs_annex
def test_is_annex_dataset_annex_repo(repo):
    assert is_annex_dataset(repo) is True


@needs_annex
def test_is_annex_dataset_subdirectory_of_annex_repo(repo):
    sub = os.path.join(repo, "sub-01", "func")
    os.makedirs(sub)
    assert is_annex_dataset(sub) is True


@needs_annex
def test_is_annex_dataset_linked_worktree(repo, tmp_path):
    _git(repo, "commit", "-q", "--allow-empty", "--no-verify", "-m", "init")
    wt = str(tmp_path / "wt")
    _git(repo, "worktree", "add", "-q", wt)
    assert is_annex_dataset(wt) is True


@needs_git
def test_is_annex_dataset_git_repo_without_annex(tmp_path):
    r = str(tmp_path / "plain")
    os.makedirs(r)
    _git(r, "init", "-q")
    assert is_annex_dataset(r) is False


@needs_git
def test_is_annex_dataset_not_a_repo(tmp_path):
    assert is_annex_dataset(str(tmp_path)) is False


def test_is_annex_dataset_missing_directory(tmp_path):
    assert is_annex_dataset(str(tmp_path / "missing")) is False


def test_is_annex_dataset_not_a_directory(tmp_path):
    f = tmp_path / "file.txt"
    f.write_text("x")
    assert is_annex_dataset(str(f)) is False


@needs_annex
def test_is_annex_dataset_without_git_on_path(repo, monkeypatch, tmp_path):
    """No `git` executable: False, no exception."""
    monkeypatch.setenv("PATH", str(tmp_path))
    assert is_annex_dataset(repo) is False


# ---------------------------------------------------------------------------
# get_installed_scenarios (git only, no git-annex needed)
# ---------------------------------------------------------------------------

ASSETS_DIR = files("reprostim") / "assets" / "bids" / "annex_hooks"
BEGIN_LINE = f"# BEGIN {TOKEN_VIDEOS_CURATION} (managed)\n"
END_LINE = f"# END {TOKEN_VIDEOS_CURATION}\n"


@pytest.fixture
def git_repo(tmp_path):
    r = str(tmp_path / "plain")
    os.makedirs(r)
    _git(r, "init", "-q")
    return r


def _write_hook(repo, text):
    hook = os.path.join(repo, ".git", "hooks", "pre-commit-annex")
    with open(hook, "w") as f:
        f.write(text)
    return hook


@needs_git
def test_installed_no_hook_file(git_repo):
    assert get_installed_scenarios(git_repo) == set()


@needs_git
def test_installed_packaged_assets(git_repo):
    """The default hook with the template patched in is detected."""
    text = (ASSETS_DIR / "pre-commit-annex").read_text()
    text += (ASSETS_DIR / "pre-commit-annex.videos-curation.template").read_text()
    _write_hook(git_repo, text)
    assert get_installed_scenarios(git_repo) == {Scenario.VIDEOS_CURATION}


@needs_git
def test_installed_hand_made_marker_lines(git_repo):
    """A no-action hook with just the BEGIN/END comment lines counts."""
    _write_hook(git_repo, "#!/bin/sh\n" + BEGIN_LINE + END_LINE)
    assert get_installed_scenarios(git_repo) == {Scenario.VIDEOS_CURATION}


@needs_git
def test_installed_foreign_hook_around_block(git_repo):
    _write_hook(
        git_repo, "#!/bin/sh\necho before\n" + BEGIN_LINE + END_LINE + "echo after\n"
    )
    assert get_installed_scenarios(git_repo) == {Scenario.VIDEOS_CURATION}


@needs_git
@pytest.mark.parametrize(
    "text",
    [
        "",
        "#!/bin/sh\necho foreign hook\n",
        "#!/bin/sh\n" + BEGIN_LINE,  # no END
        "#!/bin/sh\n" + END_LINE,  # no BEGIN
        f"#!/bin/sh\necho {TOKEN_VIDEOS_CURATION}\n",  # token outside markers
        f"#!/bin/sh\n# {TOKEN_VIDEOS_CURATION}\n",  # no BEGIN/END words
        (
            f"#!/bin/sh\n# BEGIN {TOKEN_VIDEOS_CURATION}-X\n"
            f"# END {TOKEN_VIDEOS_CURATION}-X\n"
        ),
        "#!/bin/sh\n# BEGIN REPROSTIM-OTHER\n# END REPROSTIM-OTHER\n",
        (
            f"#!/bin/sh\necho '# BEGIN {TOKEN_VIDEOS_CURATION}'\n"
            f"echo '# END {TOKEN_VIDEOS_CURATION}'\n"
        ),
    ],
)
def test_not_installed(git_repo, text):
    _write_hook(git_repo, text)
    assert get_installed_scenarios(git_repo) == set()


@needs_git
def test_installed_hook_is_a_directory(git_repo):
    os.makedirs(os.path.join(git_repo, ".git", "hooks", "pre-commit-annex"))
    assert get_installed_scenarios(git_repo) == set()


@needs_git
def test_installed_from_subdirectory(git_repo):
    _write_hook(git_repo, BEGIN_LINE + END_LINE)
    sub = os.path.join(git_repo, "sub-01", "func")
    os.makedirs(sub)
    assert get_installed_scenarios(sub) == {Scenario.VIDEOS_CURATION}


@needs_git
def test_installed_core_hooks_path(git_repo, tmp_path):
    custom = tmp_path / "custom-hooks"
    custom.mkdir()
    (custom / "pre-commit-annex").write_text(BEGIN_LINE + END_LINE)
    _git(git_repo, "config", "core.hooksPath", str(custom))
    assert get_installed_scenarios(git_repo) == {Scenario.VIDEOS_CURATION}


@needs_git
def test_installed_linked_worktree(git_repo, tmp_path):
    """Hooks are shared by linked worktrees."""
    _git(git_repo, "commit", "-q", "--allow-empty", "-m", "init", "--no-verify")
    _write_hook(git_repo, BEGIN_LINE + END_LINE)
    wt = str(tmp_path / "wt")
    _git(git_repo, "worktree", "add", "-q", wt)
    assert get_installed_scenarios(wt) == {Scenario.VIDEOS_CURATION}


@needs_git
def test_installed_not_a_repo(tmp_path):
    assert get_installed_scenarios(str(tmp_path)) == set()


def test_installed_missing_directory(tmp_path):
    assert get_installed_scenarios(str(tmp_path / "missing")) == set()


def test_installed_without_git_on_path(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    assert get_installed_scenarios(str(tmp_path)) == set()


# ---------------------------------------------------------------------------
# get_git_hooks_path
# ---------------------------------------------------------------------------


def _same(a, b):
    return os.path.realpath(a) == os.path.realpath(b)


@needs_git
def test_hooks_path_dir(git_repo):
    path = get_git_hooks_path(git_repo)
    assert os.path.isabs(path)
    assert _same(path, os.path.join(git_repo, ".git", "hooks"))


@needs_git
def test_hooks_path_with_hook_name(git_repo):
    path = get_git_hooks_path(git_repo, "pre-commit-annex")
    assert os.path.isabs(path)
    assert _same(path, os.path.join(git_repo, ".git", "hooks", "pre-commit-annex"))
    # the hook file does not have to exist
    assert not os.path.exists(path)


@needs_git
@pytest.mark.parametrize("hook_name", [None, ""])
def test_hooks_path_no_hook_name_gives_dir(git_repo, hook_name):
    assert get_git_hooks_path(git_repo, hook_name) == get_git_hooks_path(git_repo)


@needs_git
def test_hooks_path_from_subdirectory(git_repo):
    sub = os.path.join(git_repo, "sub-01", "func")
    os.makedirs(sub)
    assert _same(
        get_git_hooks_path(sub, "pre-commit-annex"),
        os.path.join(git_repo, ".git", "hooks", "pre-commit-annex"),
    )


@needs_git
def test_hooks_path_core_hooks_path(git_repo, tmp_path):
    custom = tmp_path / "custom-hooks"
    custom.mkdir()
    _git(git_repo, "config", "core.hooksPath", str(custom))
    assert _same(get_git_hooks_path(git_repo), str(custom))
    assert _same(get_git_hooks_path(git_repo, "x"), str(custom / "x"))


@needs_git
def test_hooks_path_linked_worktree(git_repo, tmp_path):
    """Linked worktrees share the hooks of the main repository."""
    _git(git_repo, "commit", "-q", "--allow-empty", "-m", "init", "--no-verify")
    wt = str(tmp_path / "wt")
    _git(git_repo, "worktree", "add", "-q", wt)
    assert _same(get_git_hooks_path(wt), os.path.join(git_repo, ".git", "hooks"))


@needs_git
def test_hooks_path_not_a_repo(tmp_path):
    assert get_git_hooks_path(str(tmp_path)) is None
    assert get_git_hooks_path(str(tmp_path), "pre-commit-annex") is None


def test_hooks_path_missing_directory(tmp_path):
    assert get_git_hooks_path(str(tmp_path / "missing")) is None


def test_hooks_path_without_git_on_path(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    assert get_git_hooks_path(str(tmp_path)) is None


# ---------------------------------------------------------------------------
# _has_line
# ---------------------------------------------------------------------------

MARKER = f"BEGIN {TOKEN_VIDEOS_CURATION}"


@pytest.mark.parametrize(
    "text",
    [
        f"# {MARKER}",
        f"# {MARKER}\n",
        f"#{MARKER}",  # no space after #
        f"#   {MARKER}",
        f"   # {MARKER}",  # indented
        f"\t# {MARKER}",
        f"# {MARKER} (managed by reprostim)",  # text after the marker
        f"echo before\n# {MARKER}\necho after\n",
    ],
)
def test_has_line_found(text):
    assert _has_line(text, MARKER) is True


@pytest.mark.parametrize(
    "text",
    [
        "",
        "# BEGIN OTHER",
        f"# END {TOKEN_VIDEOS_CURATION}",  # other marker word
        f"# {MARKER}-X",  # longer token
        f"# {MARKER}_X",
        f"# {MARKER}2",
        f"echo '# {MARKER}'",  # not a comment line
        f"echo # {MARKER}",  # trailing comment, not a line of its own
        f"# prefix {MARKER}",  # marker not right after #
        f"# BEGIN  {TOKEN_VIDEOS_CURATION}",  # two spaces, marker is matched as is
        f"# {MARKER.lower()}",  # case sensitive
        f"{MARKER}",  # no #
    ],
)
def test_has_line_not_found(text):
    assert _has_line(text, MARKER) is False


def test_has_line_marker_is_literal():
    """The marker is not a regex: special characters are matched as they are."""
    assert _has_line("# BEGIN a.b+c", "BEGIN a.b+c") is True
    assert _has_line("# BEGIN aXb+c", "BEGIN a.b+c") is False


# ---------------------------------------------------------------------------
# get_installed_scenarios: the "no-action" scenario
# ---------------------------------------------------------------------------

NO_ACTION_BEGIN = f"# BEGIN {TOKEN_NO_ACTION}\n"
NO_ACTION_END = f"# END {TOKEN_NO_ACTION}\n"


@needs_git
def test_installed_no_action_marker_lines(git_repo):
    _write_hook(git_repo, "#!/bin/sh\n" + NO_ACTION_BEGIN + NO_ACTION_END)
    assert get_installed_scenarios(git_repo) == {Scenario.NO_ACTION}


@needs_git
def test_installed_no_action_packaged_assets(git_repo):
    """The default hook with the no-action template patched in is detected."""
    text = (ASSETS_DIR / "pre-commit-annex").read_text()
    text += (ASSETS_DIR / "pre-commit-annex.no-action.template").read_text()
    _write_hook(git_repo, text)
    assert get_installed_scenarios(git_repo) == {Scenario.NO_ACTION}


@needs_git
def test_installed_both_scenarios(git_repo):
    _write_hook(git_repo, BEGIN_LINE + END_LINE + NO_ACTION_BEGIN + NO_ACTION_END)
    assert get_installed_scenarios(git_repo) == {
        Scenario.VIDEOS_CURATION,
        Scenario.NO_ACTION,
    }


@needs_git
def test_installed_scenarios_do_not_imply_each_other(git_repo):
    """Each scenario is detected by its own token only."""
    _write_hook(git_repo, BEGIN_LINE + END_LINE)
    assert Scenario.NO_ACTION not in get_installed_scenarios(git_repo)
    _write_hook(git_repo, NO_ACTION_BEGIN + NO_ACTION_END)
    assert Scenario.VIDEOS_CURATION not in get_installed_scenarios(git_repo)


@needs_git
@pytest.mark.parametrize(
    "text",
    [
        NO_ACTION_BEGIN,  # no END
        NO_ACTION_END,  # no BEGIN
        f"# {TOKEN_NO_ACTION}\n",  # no BEGIN/END words
        f"echo {TOKEN_NO_ACTION}\n",  # token outside the marker lines
        f"# BEGIN {TOKEN_NO_ACTION}-X\n# END {TOKEN_NO_ACTION}-X\n",  # longer token
        BEGIN_LINE + NO_ACTION_END,  # BEGIN of one scenario, END of the other
    ],
)
def test_not_installed_no_action(git_repo, text):
    _write_hook(git_repo, text)
    assert Scenario.NO_ACTION not in get_installed_scenarios(git_repo)


# ---------------------------------------------------------------------------
# TextBuffer structure
# ---------------------------------------------------------------------------


def test_text_buffer_default_is_empty():
    for tb in (TextBuffer(), TextBuffer(None), TextBuffer("")):
        assert tb.lines == []
        assert tb.original == ""


@pytest.mark.parametrize(
    "text,lines",
    [
        ("\n", ["\n"]),
        ("a", ["a"]),
        ("a\n", ["a\n"]),
        ("a\nb", ["a\n", "b"]),
        ("a\n\nb\n", ["a\n", "\n", "b\n"]),
        ("a\r\nb\r\n", ["a\r\n", "b\r\n"]),  # \r\n stays in the line
        ("a\r\nb\nc", ["a\r\n", "b\n", "c"]),  # mixed endings
        ("a\x0cb\nc\n", ["a\x0cb\n", "c\n"]),  # only \n ends a line
        ("a\u2028b\n", ["a\u2028b\n"]),
        ("\n\n", ["\n", "\n"]),
    ],
)
def test_text_buffer_splits_lines_keeping_endings(text, lines):
    tb = TextBuffer(text)
    assert tb.lines == lines
    assert "".join(tb.lines) == text  # lossless round trip
    assert tb.original == text


def test_text_buffer_text_may_be_given_by_keyword():
    assert TextBuffer(text="a\nb").lines == ["a\n", "b"]


def test_text_buffer_lines_are_not_shared_between_instances():
    a = TextBuffer()
    b = TextBuffer()
    a.lines.append("x\n")
    assert b.lines == []


def test_text_buffer_changing_lines_keeps_original():
    tb = TextBuffer("a\n")
    tb.lines.append("b\n")
    assert tb.original == "a\n"
    assert "".join(tb.lines) != tb.original


def test_text_buffer_is_data_only():
    """TextBuffer holds two fields, a constructor and ``find_marker`` only."""
    assert [f.name for f in dataclasses.fields(TextBuffer)] == ["lines", "original"]
    for name in ("load", "save", "patch", "find", "text", "parse", "path", "separator"):
        assert not hasattr(TextBuffer, name)


def test_text_buffer_equality_and_repr():
    a = TextBuffer("a\n")
    assert a == TextBuffer("a\n")
    assert a != TextBuffer("b\n")
    assert "lines=['a\\n']" in repr(a)


# ---------------------------------------------------------------------------
# TextBuffer.find_marker
# ---------------------------------------------------------------------------

M = "BEGIN REPROSTIM-VIDEOS-CURATION"


def test_find_marker_is_one_based():
    assert TextBuffer(f"# {M}\n").find_marker(M) == 1
    assert TextBuffer(f"echo a\n# {M}\necho b\n").find_marker(M) == 2
    assert TextBuffer(f"a\nb\nc\n# {M}").find_marker(M) == 4


def test_find_marker_not_found_is_minus_one():
    assert TextBuffer().find_marker(M) == -1
    assert TextBuffer("echo a\n").find_marker(M) == -1
    # -1 is truthy: callers must compare, not test for truth
    assert bool(TextBuffer().find_marker(M)) is True


def test_find_marker_does_not_change_the_buffer():
    tb = TextBuffer(f"a\n# {M}\n")
    tb.find_marker(M)
    assert tb == TextBuffer(f"a\n# {M}\n")


@pytest.mark.parametrize(
    "line",
    [
        f"# {M}",
        f"#{M}",  # no space after the comment prefix
        f"#   {M}",
        f"   # {M}",  # indented
        f"\t# {M}",
        f"# {M} (do not touch, managed by reprostim)",  # text after the marker
        f"# {M}\t(do not touch)",  # a tab after the marker
        f"# {M}   ",  # only spaces after the marker
    ],
)
def test_find_marker_matches(line):
    assert TextBuffer(line + "\n").find_marker(M) == 1
    assert TextBuffer(line).find_marker(M) == 1  # no line ending


@pytest.mark.parametrize(
    "line",
    [
        f"# {M}-X",  # a longer token
        f"# {M}_X",
        f"# {M}2",
        f"# {M}: note",  # only whitespace may follow the marker
        f"# {M}.",
        f"# {M})",
        f"# {M}#",
        "# BEGIN REPROSTIM-NO-ACTION",  # another token
        "# END REPROSTIM-VIDEOS-CURATION",  # another marker
        f"# {M.lower()}",  # case sensitive
        f"#  {M.replace(' ', '  ')}",  # the marker's own spacing is literal
        f"echo '# {M}'",  # not at the start of the line
        f"echo # {M}",
        f"{M}",  # no comment prefix
        f"// {M}",  # another comment prefix
        f"## {M}",  # a second #
        f"# x {M}",
        "",
    ],
)
def test_find_marker_does_not_match(line):
    assert TextBuffer(line + "\n").find_marker(M) == -1


def test_find_marker_is_literal_not_a_regex():
    assert TextBuffer("# BEGIN a.b+c\n").find_marker("BEGIN a.b+c") == 1
    assert TextBuffer("# BEGIN aXb+c\n").find_marker("BEGIN a.b+c") == -1
    assert TextBuffer("# BEGIN a\n").find_marker("BEGIN a|b") == -1
    assert TextBuffer("# x\n").find_marker(".*") == -1


def test_find_marker_empty_marker_never_matches():
    tb = TextBuffer("# x\n#\n\n")
    assert tb.find_marker("") == -1
    assert tb.find_marker("", 2) == -1
    assert TextBuffer().find_marker("") == -1


def test_find_marker_first_of_duplicates():
    tb = TextBuffer(f"a\n# {M}\nb\n# {M}\n")
    assert tb.find_marker(M) == 2


def test_find_marker_start_line():
    tb = TextBuffer(f"# {M}\necho\n# {M}\n")  # lines 1 and 3
    assert tb.find_marker(M, 1) == 1
    assert tb.find_marker(M, 2) == 3
    assert tb.find_marker(M, 3) == 3  # inclusive
    assert tb.find_marker(M, 4) == -1
    assert tb.find_marker(M, 99) == -1


@pytest.mark.parametrize("start", [0, -1, -99])
def test_find_marker_start_line_below_one_means_from_the_start(start):
    assert TextBuffer(f"# {M}\n").find_marker(M, start) == 1


def test_find_marker_end_after_begin():
    """The block lookup: the END is searched after the BEGIN."""
    tb = TextBuffer("# END X\necho\n# BEGIN X\nbody\n# END X\n")
    begin = tb.find_marker("BEGIN X")
    assert begin == 3
    assert tb.find_marker("END X", begin + 1) == 5
    assert tb.find_marker("END X") == 1  # without start_line the first END
    assert TextBuffer("# BEGIN X\n").find_marker("END X", 2) == -1


@pytest.mark.parametrize("ending", ["\n", "\r\n"])
def test_find_marker_ignores_the_line_ending(ending):
    tb = TextBuffer(f"a{ending}# {M}{ending}b{ending}")
    assert tb.find_marker(M) == 2


def test_find_marker_custom_comment_prefix():
    tb = TextBuffer(f"// {M}\n# {M}\n; {M}\n")
    assert tb.find_marker(M, comment="//") == 1
    assert tb.find_marker(M, comment="#") == 2
    assert tb.find_marker(M, comment=";") == 3
    assert tb.find_marker(M) == 2  # the default is #
    assert tb.find_marker(M, comment="--") == -1


def test_find_marker_comment_prefix_is_literal():
    assert TextBuffer(".. X\n").find_marker("X", comment="..") == 1
    assert TextBuffer("xx X\n").find_marker("X", comment="..") == -1  # . is not any
    assert TextBuffer("a X\n").find_marker("X", comment="a") == 1
    assert TextBuffer("(a) X\n").find_marker("X", comment="(a)") == 1


def test_find_marker_uses_the_current_lines():
    tb = TextBuffer("echo\n")
    assert tb.find_marker(M) == -1
    tb.lines.append(f"# {M}\n")  # a change of lines, not of original
    assert tb.find_marker(M) == 2


def test_find_marker_works_on_the_packaged_templates():
    text = (ASSETS_DIR / "pre-commit-annex.videos-curation.template").read_text()
    tb = TextBuffer(text)
    assert tb.find_marker("BEGIN REPROSTIM-VIDEOS-CURATION") == 1
    assert tb.find_marker("END REPROSTIM-VIDEOS-CURATION") == len(tb.lines)
    assert tb.find_marker("BEGIN REPROSTIM-NO-ACTION") == -1
