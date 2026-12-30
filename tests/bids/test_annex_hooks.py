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
    AhContext,
    Scenario,
    TextBuffer,
    _find_block,
    _get_assets_hooks_dir,
    _has_block,
    _patch_block,
    do_main,
    get_git_hooks_path,
    get_installed_scenarios,
    install_scenario,
    is_annex_dataset,
    load_hook,
    save_hook,
    validate_installed_hooks,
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
    """TextBuffer holds two fields, a constructor, ``text`` and a few methods."""
    assert [f.name for f in dataclasses.fields(TextBuffer)] == ["lines", "original"]
    for name in ("load", "save", "find", "parse", "path", "separator"):
        assert not hasattr(TextBuffer, name)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "a",
        "a\n",
        "a\nb",
        "a\r\nb\nc",
        "a\x0cb\n\u2028\n",
        "\n\n",
    ],
)
def test_text_buffer_text_is_the_constructor_text(text):
    tb = TextBuffer(text)
    assert tb.text == text
    assert tb.text == tb.original
    assert isinstance(tb.text, str)


def test_text_buffer_text_of_an_empty_buffer():
    assert TextBuffer().text == ""
    assert TextBuffer(None).text == ""


def test_text_buffer_text_follows_the_lines():
    tb = TextBuffer("a\n")
    tb.lines.append("b\n")
    assert tb.text == "a\nb\n"
    assert tb.original == "a\n"  # original does not follow
    tb.lines.clear()
    assert tb.text == ""


def test_text_buffer_text_follows_replace_and_append():
    tb = TextBuffer("a\nb\nc")
    tb.replace(2, 2, "X\nY")
    assert tb.text == "a\nX\nY\nc"
    tb.append("Z")
    assert tb.text == "a\nX\nY\nc\nZ\n"


def test_text_buffer_text_is_read_only():
    tb = TextBuffer("a\n")
    with pytest.raises(AttributeError):
        tb.text = "other\n"
    assert tb.text == "a\n"
    assert tb.lines == ["a\n"]


def test_text_buffer_text_is_not_a_field():
    """It is computed, so equality, repr and the field list do not include it."""
    assert "text" not in [f.name for f in dataclasses.fields(TextBuffer)]
    assert "text=" not in repr(TextBuffer("a\n"))
    assert TextBuffer("a\n") == TextBuffer("a\n")


def test_text_buffer_text_does_not_change_the_buffer():
    tb = TextBuffer("a\nb")
    _ = tb.text
    assert tb.lines == ["a\n", "b"]
    assert tb.original == "a\nb"


def test_text_buffer_text_tells_a_change_from_the_original():
    tb = TextBuffer("a\n")
    assert tb.text == tb.original
    tb.append("b\n")
    assert tb.text != tb.original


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


# ---------------------------------------------------------------------------
# _find_block, _has_block
# ---------------------------------------------------------------------------

VC = TOKEN_VIDEOS_CURATION
NA = TOKEN_NO_ACTION


def test_find_block_returns_one_based_begin_and_end():
    tb = TextBuffer("echo\n" + BEGIN_LINE + "body\n" + END_LINE + "echo\n")
    assert _find_block(tb, VC) == (2, 4)
    assert _has_block(tb, VC) is True


def test_find_block_adjacent_markers():
    tb = TextBuffer(BEGIN_LINE + END_LINE)
    assert _find_block(tb, VC) == (1, 2)


def test_find_block_without_body_lines_and_without_trailing_newline():
    assert _find_block(TextBuffer(f"# BEGIN {VC}\n# END {VC}"), VC) == (1, 2)


def test_find_block_empty_buffer():
    assert _find_block(TextBuffer(), VC) is None
    assert _has_block(TextBuffer(), VC) is False


@pytest.mark.parametrize(
    "text",
    [
        BEGIN_LINE,  # BEGIN without END
        END_LINE,  # END without BEGIN
        BEGIN_LINE + "echo\n",
        "echo\n" + END_LINE,
        END_LINE + BEGIN_LINE,  # END before BEGIN
        END_LINE + "echo\n" + BEGIN_LINE + "echo\n",
        "echo\n",
    ],
)
def test_find_block_incomplete_or_misordered_is_none(text):
    tb = TextBuffer(text)
    assert _find_block(tb, VC) is None
    assert _has_block(tb, VC) is False


def test_find_block_end_before_begin_is_skipped():
    # the first END is before the BEGIN, the block ends at the END after it
    tb = TextBuffer(END_LINE + BEGIN_LINE + "body\n" + END_LINE)
    assert _find_block(tb, VC) == (2, 4)


def test_find_block_first_block_only():
    tb = TextBuffer(BEGIN_LINE + END_LINE + "echo\n" + BEGIN_LINE + END_LINE)
    assert _find_block(tb, VC) == (1, 2)
    # a stray BEGIN after a complete block does not matter
    tb = TextBuffer(BEGIN_LINE + END_LINE + BEGIN_LINE)
    assert _find_block(tb, VC) == (1, 2)


def test_find_block_first_begin_decides():
    # the first BEGIN has an END after it, so the block ends there
    tb = TextBuffer(BEGIN_LINE + "a\n" + BEGIN_LINE + "b\n" + END_LINE)
    assert _find_block(tb, VC) == (1, 5)


def test_find_block_is_per_token():
    tb = TextBuffer(BEGIN_LINE + END_LINE + NO_ACTION_BEGIN + NO_ACTION_END)
    assert _find_block(tb, VC) == (1, 2)
    assert _find_block(tb, NA) == (3, 4)
    only_na = TextBuffer(NO_ACTION_BEGIN + NO_ACTION_END)
    assert _has_block(only_na, VC) is False
    assert _has_block(only_na, NA) is True


def test_find_block_markers_of_different_tokens_do_not_pair():
    tb = TextBuffer(BEGIN_LINE + NO_ACTION_END)
    assert _find_block(tb, VC) is None
    assert _find_block(tb, NA) is None
    tb = TextBuffer(NO_ACTION_BEGIN + END_LINE)
    assert _find_block(tb, VC) is None
    assert _find_block(tb, NA) is None


def test_find_block_blocks_can_be_nested_in_foreign_content():
    tb = TextBuffer(
        "#!/bin/sh\necho before\n"
        + BEGIN_LINE
        + "echo mid\n"
        + END_LINE
        + NO_ACTION_BEGIN
        + NO_ACTION_END
        + "echo after\n"
    )
    assert _find_block(tb, VC) == (3, 5)
    assert _find_block(tb, NA) == (6, 7)


@pytest.mark.parametrize(
    "begin,end",
    [
        (f"# BEGIN {VC}", f"# END {VC}"),
        (f"#BEGIN {VC}", f"#END {VC}"),
        (f"  # BEGIN {VC} (do not touch)", f"\t# END {VC}"),
    ],
)
def test_find_block_marker_spelling(begin, end):
    assert _find_block(TextBuffer(f"{begin}\nx\n{end}\n"), VC) == (1, 3)


@pytest.mark.parametrize("ending", ["\n", "\r\n"])
def test_find_block_line_endings(ending):
    text = ending.join([f"# BEGIN {VC}", "x", f"# END {VC}", ""])
    assert _find_block(TextBuffer(text), VC) == (1, 3)


@pytest.mark.parametrize(
    "begin,end",
    [
        (f"# BEGIN {VC}-X", f"# END {VC}-X"),  # a longer token
        (f"# BEGIN {VC}", f"# END {VC}2"),
        (f"echo '# BEGIN {VC}'", f"echo '# END {VC}'"),  # not comments
        (f"# begin {VC}", f"# end {VC}"),  # case sensitive
    ],
)
def test_find_block_not_fooled_by_lookalikes(begin, end):
    assert _find_block(TextBuffer(f"{begin}\nx\n{end}\n"), VC) is None


def test_find_block_start_line():
    # two blocks: lines 1-3 and 5-7
    tb = TextBuffer(
        BEGIN_LINE + "a\n" + END_LINE + "echo\n" + BEGIN_LINE + "b\n" + END_LINE
    )
    assert _find_block(tb, VC) == (1, 3)
    assert _find_block(tb, VC, 1) == (1, 3)
    assert _find_block(tb, VC, 2) == (5, 7)  # inside the first block: the next one
    assert _find_block(tb, VC, 3) == (5, 7)  # at its END line
    assert _find_block(tb, VC, 4) == (5, 7)
    assert _find_block(tb, VC, 5) == (5, 7)  # inclusive: at the BEGIN line
    assert _find_block(tb, VC, 6) is None  # inside the last block
    assert _find_block(tb, VC, 7) is None
    assert _find_block(tb, VC, 8) is None
    assert _find_block(tb, VC, 99) is None


@pytest.mark.parametrize("start", [0, -1, -99])
def test_find_block_start_line_below_one_means_from_the_start(start):
    tb = TextBuffer(BEGIN_LINE + END_LINE)
    assert _find_block(tb, VC, start) == (1, 2)


def test_find_block_start_line_only_limits_the_begin():
    # the END is always searched after the BEGIN, wherever start_line is
    tb = TextBuffer("echo\n" + END_LINE + BEGIN_LINE + "x\n" + END_LINE)
    assert _find_block(tb, VC, 3) == (3, 5)
    assert _find_block(tb, VC, 2) == (3, 5)  # the END at line 2 is skipped
    # a BEGIN found from start_line without an END after it is not a block
    assert _find_block(TextBuffer(END_LINE + BEGIN_LINE), VC, 1) is None


def test_find_block_start_line_walks_all_blocks():
    """The loop a caller would write to visit every block."""
    tb = TextBuffer((BEGIN_LINE + "x\n" + END_LINE + "echo\n") * 3)
    found = []
    start = 1
    while True:
        block = _find_block(tb, VC, start)
        if block is None:
            break
        found.append(block)
        start = block[1] + 1
    assert found == [(1, 3), (5, 7), (9, 11)]


def test_find_block_start_line_is_per_token():
    tb = TextBuffer(BEGIN_LINE + END_LINE + NO_ACTION_BEGIN + NO_ACTION_END)
    assert _find_block(tb, NA, 1) == (3, 4)
    assert _find_block(tb, NA, 3) == (3, 4)
    assert _find_block(tb, NA, 4) is None
    assert _find_block(tb, VC, 2) is None


def test_find_block_uses_the_current_lines():
    tb = TextBuffer(BEGIN_LINE)
    assert _has_block(tb, VC) is False
    tb.lines.append(END_LINE)  # a change of lines, not of original
    assert _find_block(tb, VC) == (1, 2)


def test_find_block_does_not_change_the_buffer():
    tb = TextBuffer(BEGIN_LINE + END_LINE)
    _find_block(tb, VC)
    assert tb == TextBuffer(BEGIN_LINE + END_LINE)


@pytest.mark.parametrize(
    "name,token",
    [
        ("pre-commit-annex.videos-curation.template", VC),
        ("pre-commit-annex.no-action.template", NA),
    ],
)
def test_find_block_on_the_packaged_templates(name, token):
    tb = TextBuffer((ASSETS_DIR / name).read_text())
    assert _find_block(tb, token) == (1, len(tb.lines))
    other = NA if token == VC else VC
    assert _has_block(tb, other) is False


def test_find_block_on_default_hook_plus_templates():
    default = (ASSETS_DIR / "pre-commit-annex").read_text()
    vc = (ASSETS_DIR / "pre-commit-annex.videos-curation.template").read_text()
    na = (ASSETS_DIR / "pre-commit-annex.no-action.template").read_text()
    tb = TextBuffer(default + vc + na)
    n_default = len(TextBuffer(default).lines)
    n_vc = len(TextBuffer(vc).lines)
    n_na = len(TextBuffer(na).lines)
    assert _find_block(tb, VC) == (n_default + 1, n_default + n_vc)
    assert _find_block(tb, NA) == (n_default + n_vc + 1, n_default + n_vc + n_na)
    assert _has_block(TextBuffer(default), VC) is False


# ---------------------------------------------------------------------------
# get_installed_scenarios: blocks (_has_block on a TextBuffer)
# ---------------------------------------------------------------------------


@needs_git
def test_installed_requires_end_after_begin(git_repo):
    _write_hook(git_repo, END_LINE + BEGIN_LINE)  # END before BEGIN: not a block
    assert get_installed_scenarios(git_repo) == set()


@needs_git
def test_installed_end_before_begin_then_a_proper_block(git_repo):
    _write_hook(git_repo, END_LINE + BEGIN_LINE + "echo\n" + END_LINE)
    assert get_installed_scenarios(git_repo) == {Scenario.VIDEOS_CURATION}


@needs_git
def test_installed_begin_without_end_of_the_same_token(git_repo):
    # the END belongs to another token, so neither scenario has a block
    _write_hook(git_repo, BEGIN_LINE + NO_ACTION_END)
    assert get_installed_scenarios(git_repo) == set()


@needs_git
@pytest.mark.parametrize("ending", ["\n", "\r\n"])
def test_installed_line_endings(git_repo, ending):
    text = ending.join(
        ["#!/bin/sh", f"# BEGIN {TOKEN_NO_ACTION}", f"# END {TOKEN_NO_ACTION}", ""]
    )
    _write_hook(git_repo, text)
    assert get_installed_scenarios(git_repo) == {Scenario.NO_ACTION}


@needs_git
def test_installed_marker_must_be_followed_by_whitespace_or_line_end(git_repo):
    _write_hook(
        git_repo,
        f"# BEGIN {TOKEN_VIDEOS_CURATION}.\n# END {TOKEN_VIDEOS_CURATION}.\n",
    )
    assert get_installed_scenarios(git_repo) == set()
    _write_hook(
        git_repo,
        f"# BEGIN {TOKEN_VIDEOS_CURATION} note\n# END {TOKEN_VIDEOS_CURATION} note\n",
    )
    assert get_installed_scenarios(git_repo) == {Scenario.VIDEOS_CURATION}


@needs_git
def test_installed_hook_without_trailing_newline(git_repo):
    _write_hook(
        git_repo, f"# BEGIN {TOKEN_NO_ACTION}\n# END {TOKEN_NO_ACTION}"
    )  # the last line has no ending
    assert get_installed_scenarios(git_repo) == {Scenario.NO_ACTION}


# ---------------------------------------------------------------------------
# TextBuffer.replace
# ---------------------------------------------------------------------------


def _text(tb):
    return tb.text


def test_replace_replaces_lines_with_multiline_text():
    tb = TextBuffer("a\nb\nc\nd\n")
    assert tb.replace(2, 3, "X\nY\nZ\n") == (2, 4)  # 2 lines became 3
    assert _text(tb) == "a\nX\nY\nZ\nd\n"


def test_replace_same_size_smaller_and_larger():
    tb = TextBuffer("a\nb\nc\n")
    assert tb.replace(2, 2, "B\n") == (2, 2)
    assert tb.replace(1, 3, "only\n") == (1, 1)  # shrinks
    assert _text(tb) == "only\n"
    assert tb.replace(1, 1, "1\n2\n3\n4\n") == (1, 4)  # grows
    assert _text(tb) == "1\n2\n3\n4\n"


def test_replace_first_and_last_line():
    tb = TextBuffer("a\nb\nc\n")
    assert tb.replace(1, 1, "A\n") == (1, 1)
    assert tb.replace(3, 3, "C\n") == (3, 3)
    assert _text(tb) == "A\nb\nC\n"


def test_replace_whole_buffer():
    tb = TextBuffer("a\nb\n")
    assert tb.replace(1, 2, "x\ny\nz\n") == (1, 3)
    assert _text(tb) == "x\ny\nz\n"


def test_replace_appends_a_newline_to_the_text():
    tb = TextBuffer("a\nb\nc\n")
    assert tb.replace(2, 2, "B") == (2, 2)
    assert _text(tb) == "a\nB\nc\n"  # the next line is not glued
    assert tb.replace(2, 2, "x\ny") == (2, 3)  # only the last line needs it
    assert _text(tb) == "a\nx\ny\nc\n"


def test_replace_keeps_a_text_that_already_ends_with_newline():
    tb = TextBuffer("a\nb\n")
    tb.replace(2, 2, "B\n")
    assert _text(tb) == "a\nB\n"  # no empty line is added


def test_replace_text_with_only_a_newline_is_one_empty_line():
    tb = TextBuffer("a\nb\n")
    assert tb.replace(2, 2, "\n") == (2, 2)
    assert _text(tb) == "a\n\n"


def test_replace_keeps_other_line_endings_of_the_text():
    tb = TextBuffer("a\nb\n")
    assert tb.replace(1, 1, "x\r\ny\r\n") == (1, 2)
    assert _text(tb) == "x\r\ny\r\nb\n"
    tb.replace(3, 3, "z\r")  # a bare \r at the end still gets a \n
    assert _text(tb) == "x\r\ny\r\nz\r\n"


def test_replace_text_is_split_on_newline_only():
    tb = TextBuffer("a\n")
    assert tb.replace(1, 1, "x\x0cy\u2028z\n") == (1, 1)
    assert tb.lines == ["x\x0cy\u2028z\n"]


def test_replace_empty_text_removes_the_lines():
    tb = TextBuffer("a\nb\nc\n")
    assert tb.replace(2, 2, "") == (2, 1)  # an empty range
    assert _text(tb) == "a\nc\n"
    assert tb.replace(1, 2, "") == (1, 0)
    assert _text(tb) == ""


def test_replace_replaces_a_last_line_without_ending():
    tb = TextBuffer("a\nb")
    assert tb.replace(2, 2, "B") == (2, 2)
    assert _text(tb) == "a\nB\n"
    tb = TextBuffer("a\nb")
    assert tb.replace(1, 2, "") == (1, 0)
    assert _text(tb) == ""


def test_replace_does_not_change_original():
    tb = TextBuffer("a\nb\n")
    tb.replace(1, 1, "X\n")
    assert tb.original == "a\nb\n"
    assert _text(tb) != tb.original


@pytest.mark.parametrize(
    "begin,end",
    [
        (0, 0),
        (-1, 1),
        (0, 3),
        (1, 4),
        (2, 99),
        (2, 1),  # an empty range: insert is not supported
        (3, 2),
        (4, 3),  # the append position: use append()
        (4, 4),
        (5, 4),
    ],
)
def test_replace_invalid_range_raises_and_changes_nothing(begin, end):
    tb = TextBuffer("a\nb\nc\n")
    with pytest.raises(ValueError):
        tb.replace(begin, end, "X\n")
    assert _text(tb) == "a\nb\nc\n"
    assert tb.original == "a\nb\nc\n"


def test_replace_invalid_range_on_an_empty_buffer():
    tb = TextBuffer()
    for begin, end in [(0, 0), (1, 0), (1, 1), (2, 1)]:
        with pytest.raises(ValueError):
            tb.replace(begin, end, "X\n")
    assert tb.lines == []


def test_replace_returned_range_can_be_patched_again():
    """The returned range is the new lines, so a second replace can replace them."""
    tb = TextBuffer("a\nb\nc\n")
    begin, end = tb.replace(2, 2, "x\ny\nz\n")
    assert (begin, end) == (2, 4)
    begin, end = tb.replace(begin, end, "only\n")
    assert (begin, end) == (2, 2)
    assert _text(tb) == "a\nonly\nc\n"


def test_replace_the_block_found_by_find_block():
    tb = TextBuffer("#!/bin/sh\n" + BEGIN_LINE + "old\n" + END_LINE + "echo after\n")
    begin, end = _find_block(tb, TOKEN_VIDEOS_CURATION)
    new_begin, new_end = tb.replace(begin, end, "# BEGIN X\nnew\n# END X\n")
    assert (new_begin, new_end) == (2, 4)
    assert _text(tb) == "#!/bin/sh\n# BEGIN X\nnew\n# END X\necho after\n"
    assert _find_block(tb, TOKEN_VIDEOS_CURATION) is None
    assert _find_block(tb, "X") == (2, 4)


def test_replace_with_the_same_text_is_a_no_op():
    text = "a\n" + BEGIN_LINE + END_LINE + "b\n"
    tb = TextBuffer(text)
    begin, end = _find_block(tb, TOKEN_VIDEOS_CURATION)
    assert tb.replace(begin, end, BEGIN_LINE + END_LINE) == (begin, end)
    assert _text(tb) == text


# ---------------------------------------------------------------------------
# TextBuffer.append
# ---------------------------------------------------------------------------


def test_append_to_an_empty_buffer():
    tb = TextBuffer()
    assert tb.append("x\ny\n") == (1, 2)
    assert _text(tb) == "x\ny\n"


def test_append_after_the_last_line():
    tb = TextBuffer("a\nb\n")
    assert tb.append("X\n") == (3, 3)
    assert _text(tb) == "a\nb\nX\n"


def test_append_multiline_text():
    tb = TextBuffer("a\n")
    assert tb.append("x\ny\nz\n") == (2, 4)
    assert _text(tb) == "a\nx\ny\nz\n"


def test_append_adds_a_newline_to_the_text():
    tb = TextBuffer("a\n")
    assert tb.append("x\ny") == (2, 3)
    assert _text(tb) == "a\nx\ny\n"
    assert tb.append("z") == (4, 4)
    assert _text(tb) == "a\nx\ny\nz\n"  # the next append starts on a new line


def test_append_adds_an_ending_to_a_last_line_without_one():
    tb = TextBuffer("a\nb")
    assert tb.append("X") == (3, 3)
    assert _text(tb) == "a\nb\nX\n"  # b got its ending, so X is not glued to it
    assert tb.lines == ["a\n", "b\n", "X\n"]


def test_append_keeps_a_text_that_ends_with_newline():
    tb = TextBuffer("a\n")
    tb.append("X\n")
    assert _text(tb) == "a\nX\n"  # no empty line is added


def test_append_text_with_only_a_newline_is_one_empty_line():
    tb = TextBuffer("a\n")
    assert tb.append("\n") == (2, 2)
    assert _text(tb) == "a\n\n"


def test_append_empty_text_changes_nothing():
    tb = TextBuffer("a\nb")
    assert tb.append("") == (3, 2)  # an empty range
    assert _text(tb) == "a\nb"
    empty = TextBuffer()
    assert empty.append("") == (1, 0)
    assert empty.lines == []


def test_append_keeps_other_line_endings_of_the_text():
    tb = TextBuffer("a\r\n")
    assert tb.append("x\r\ny\r\n") == (2, 3)
    assert _text(tb) == "a\r\nx\r\ny\r\n"
    tb.append("z\r")  # a bare \r at the end still gets a \n
    assert _text(tb) == "a\r\nx\r\ny\r\nz\r\n"


def test_append_twice_gives_consecutive_ranges():
    tb = TextBuffer("a\n")
    assert tb.append("b\nc\n") == (2, 3)
    assert tb.append("d\n") == (4, 4)
    assert _text(tb) == "a\nb\nc\nd\n"


def test_append_does_not_change_original():
    tb = TextBuffer("a\n")
    tb.append("b\n")
    assert tb.original == "a\n"
    assert _text(tb) != tb.original


def test_append_returned_range_can_be_replaced_again():
    tb = TextBuffer("a\n")
    begin, end = tb.append("x\ny\n")
    assert tb.replace(begin, end, "only\n") == (2, 2)
    assert _text(tb) == "a\nonly\n"


def test_append_a_packaged_template_makes_a_block():
    default = (ASSETS_DIR / "pre-commit-annex").read_text()
    vc = (ASSETS_DIR / "pre-commit-annex.videos-curation.template").read_text()
    na = (ASSETS_DIR / "pre-commit-annex.no-action.template").read_text()
    tb = TextBuffer(default)
    n = len(tb.lines)
    first = tb.append(vc)
    second = tb.append(na)
    assert first == (n + 1, n + len(TextBuffer(vc).lines))
    assert second[0] == first[1] + 1
    assert _text(tb) == default + vc + na
    assert _find_block(tb, TOKEN_VIDEOS_CURATION) == first
    assert _find_block(tb, TOKEN_NO_ACTION) == second


def test_append_a_template_to_a_hook_without_a_final_newline():
    template = (ASSETS_DIR / "pre-commit-annex.no-action.template").read_text()
    tb = TextBuffer("#!/bin/sh\necho foreign")
    begin, end = tb.append(template)
    assert (begin, end) == (3, 2 + len(TextBuffer(template).lines))
    assert _text(tb) == "#!/bin/sh\necho foreign\n" + template
    assert _find_block(tb, TOKEN_NO_ACTION) == (begin, end)


# ---------------------------------------------------------------------------
# _patch_block
# ---------------------------------------------------------------------------

T_VC = "pre-commit-annex.videos-curation.template"
T_NA = "pre-commit-annex.no-action.template"


def _tpl(name):
    return (ASSETS_DIR / name).read_text()


def _n(text):
    return len(TextBuffer(text).lines)


def test_assets_hooks_dir_has_the_templates():
    d = _get_assets_hooks_dir()
    for name in (T_VC, T_NA, "pre-commit-annex", "reprostim-videos-curation"):
        assert (d / name).is_file()


def test_patch_block_appends_when_there_is_no_block():
    tb = TextBuffer("#!/bin/sh\necho foreign\n")
    assert _patch_block(tb, TOKEN_VIDEOS_CURATION, T_VC) == (3, 2 + _n(_tpl(T_VC)))
    assert _text(tb) == "#!/bin/sh\necho foreign\n" + _tpl(T_VC)


def test_patch_block_to_an_empty_buffer():
    tb = TextBuffer()
    assert _patch_block(tb, TOKEN_NO_ACTION, T_NA) == (1, _n(_tpl(T_NA)))
    assert _text(tb) == _tpl(T_NA)


def test_patch_block_appends_after_a_last_line_without_ending():
    tb = TextBuffer("#!/bin/sh\necho foreign")
    begin, end = _patch_block(tb, TOKEN_NO_ACTION, T_NA)
    assert begin == 3
    assert _text(tb) == "#!/bin/sh\necho foreign\n" + _tpl(T_NA)
    assert _find_block(tb, TOKEN_NO_ACTION) == (begin, end)


def test_patch_block_replaces_an_existing_block():
    old = (
        f"# BEGIN {TOKEN_VIDEOS_CURATION} (old)\n"
        "echo old\n"
        "echo older\n"
        f"# END {TOKEN_VIDEOS_CURATION}\n"
    )
    tb = TextBuffer("#!/bin/sh\necho before\n" + old + "echo after\n")
    begin, end = _patch_block(tb, TOKEN_VIDEOS_CURATION, T_VC)
    assert (begin, end) == (3, 2 + _n(_tpl(T_VC)))
    assert _text(tb) == "#!/bin/sh\necho before\n" + _tpl(T_VC) + "echo after\n"
    assert _find_block(tb, TOKEN_VIDEOS_CURATION) == (begin, end)


def test_patch_block_returns_the_range_the_template_occupies():
    # the old block is longer than the template: the range shrinks
    old = BEGIN_LINE + "a\nb\nc\nd\ne\n" + END_LINE
    tb = TextBuffer("top\n" + old + "bottom\n")
    begin, end = _patch_block(tb, TOKEN_VIDEOS_CURATION, T_VC)
    assert begin == 2
    assert end - begin + 1 == _n(_tpl(T_VC))
    assert tb.lines[-1] == "bottom\n"
    first = begin - 1
    assert tb.lines[first:end] == TextBuffer(_tpl(T_VC)).lines


def test_patch_block_is_idempotent():
    tb = TextBuffer("#!/bin/sh\n")
    first = _patch_block(tb, TOKEN_VIDEOS_CURATION, T_VC)
    once = _text(tb)
    assert _patch_block(tb, TOKEN_VIDEOS_CURATION, T_VC) == first
    assert _text(tb) == once  # the same range, the same text, no second block


def test_patch_block_keeps_content_around_the_block():
    default = _tpl("pre-commit-annex")
    tb = TextBuffer(default + "echo mid\n")
    _patch_block(tb, TOKEN_VIDEOS_CURATION, T_VC)
    tb.append("echo end\n")
    _patch_block(tb, TOKEN_VIDEOS_CURATION, T_VC)  # replace in the middle
    assert _text(tb) == default + "echo mid\n" + _tpl(T_VC) + "echo end\n"


def test_patch_block_two_scenarios_side_by_side():
    tb = TextBuffer(_tpl("pre-commit-annex"))
    vc = _patch_block(tb, TOKEN_VIDEOS_CURATION, T_VC)
    na = _patch_block(tb, TOKEN_NO_ACTION, T_NA)
    assert na[0] == vc[1] + 1
    # patching one again does not move or change the other
    assert _patch_block(tb, TOKEN_VIDEOS_CURATION, T_VC) == vc
    assert _find_block(tb, TOKEN_NO_ACTION) == na
    assert _text(tb) == _tpl("pre-commit-annex") + _tpl(T_VC) + _tpl(T_NA)


def test_patch_block_only_the_first_block_is_replaced():
    block = BEGIN_LINE + "echo old\n" + END_LINE
    tb = TextBuffer(block + "echo between\n" + block)
    begin, end = _patch_block(tb, TOKEN_VIDEOS_CURATION, T_VC)
    assert begin == 1
    assert _text(tb) == _tpl(T_VC) + "echo between\n" + block


def test_patch_block_another_token_does_not_count_as_the_block():
    tb = TextBuffer(NO_ACTION_BEGIN + NO_ACTION_END)
    begin, end = _patch_block(tb, TOKEN_VIDEOS_CURATION, T_VC)
    assert begin == 3  # appended, the no-action block is not touched
    assert _text(tb) == NO_ACTION_BEGIN + NO_ACTION_END + _tpl(T_VC)


def test_patch_block_with_only_a_begin_appends_a_new_block():
    """A BEGIN without an END is not a block, so the template is appended."""
    tb = TextBuffer(BEGIN_LINE + "echo\n")
    begin, end = _patch_block(tb, TOKEN_VIDEOS_CURATION, T_VC)
    assert begin == 3
    assert _text(tb) == BEGIN_LINE + "echo\n" + _tpl(T_VC)


def test_patch_block_does_not_change_original():
    tb = TextBuffer("#!/bin/sh\n")
    _patch_block(tb, TOKEN_NO_ACTION, T_NA)
    assert tb.original == "#!/bin/sh\n"


def test_patch_block_unknown_template_raises_and_changes_nothing():
    tb = TextBuffer("#!/bin/sh\n")
    with pytest.raises(FileNotFoundError):
        _patch_block(tb, TOKEN_VIDEOS_CURATION, "no-such.template")
    assert _text(tb) == "#!/bin/sh\n"


def test_patch_block_default_hook_plus_both_templates():
    tb = TextBuffer()
    tb.append(_tpl("pre-commit-annex"))
    vc = _patch_block(tb, TOKEN_VIDEOS_CURATION, T_VC)
    na = _patch_block(tb, TOKEN_NO_ACTION, T_NA)
    assert _has_block(tb, TOKEN_VIDEOS_CURATION)
    assert _has_block(tb, TOKEN_NO_ACTION)
    assert vc == _find_block(tb, TOKEN_VIDEOS_CURATION)
    assert na == _find_block(tb, TOKEN_NO_ACTION)


# ---------------------------------------------------------------------------
# load_hook (git only, no git-annex needed)
# ---------------------------------------------------------------------------


@needs_git
def test_load_hook_reads_the_hook_into_a_buffer(git_repo):
    _write_hook(git_repo, "#!/bin/sh\necho x\n")
    tb = load_hook(git_repo, "pre-commit-annex")
    assert tb == TextBuffer("#!/bin/sh\necho x\n")
    assert tb.lines == ["#!/bin/sh\n", "echo x\n"]
    assert tb.original == "#!/bin/sh\necho x\n"
    assert tb.text == tb.original


@needs_git
def test_load_hook_missing_hook_is_none(git_repo):
    assert load_hook(git_repo, "pre-commit-annex") is None


@needs_git
def test_load_hook_empty_file_is_an_empty_buffer_not_none(git_repo):
    """An existing empty hook is told apart from a missing one."""
    _write_hook(git_repo, "")
    tb = load_hook(git_repo, "pre-commit-annex")
    assert tb is not None
    assert tb == TextBuffer()


@needs_git
def test_load_hook_other_hook_name(git_repo):
    hooks = get_git_hooks_path(git_repo)
    with open(os.path.join(hooks, "pre-commit"), "w") as f:
        f.write("echo pre-commit\n")
    _write_hook(git_repo, "echo annex\n")
    assert load_hook(git_repo, "pre-commit").text == "echo pre-commit\n"
    assert load_hook(git_repo, "pre-commit-annex").text == "echo annex\n"
    assert load_hook(git_repo, "post-commit") is None


@needs_git
def test_load_hook_hook_is_a_directory_is_none(git_repo):
    os.makedirs(os.path.join(git_repo, ".git", "hooks", "pre-commit-annex"))
    assert load_hook(git_repo, "pre-commit-annex") is None


@needs_git
def test_load_hook_invalid_utf8_does_not_raise(git_repo):
    hook = _write_hook(git_repo, "")
    with open(hook, "wb") as f:
        f.write(b"#!/bin/sh\necho \xff\xfe\n")
    tb = load_hook(git_repo, "pre-commit-annex")
    assert len(tb.lines) == 2
    assert tb.lines[0] == "#!/bin/sh\n"


@needs_git
def test_load_hook_from_a_subdirectory(git_repo):
    _write_hook(git_repo, "echo x\n")
    sub_dir = os.path.join(git_repo, "sub", "dir")
    os.makedirs(sub_dir)
    assert load_hook(sub_dir, "pre-commit-annex").text == "echo x\n"


@needs_git
def test_load_hook_honors_core_hooks_path(git_repo, tmp_path):
    custom = tmp_path / "custom-hooks"
    custom.mkdir()
    (custom / "pre-commit-annex").write_text("echo custom\n")
    _write_hook(git_repo, "echo default\n")
    _git(git_repo, "config", "core.hooksPath", str(custom))
    assert load_hook(git_repo, "pre-commit-annex").text == "echo custom\n"


def test_load_hook_not_a_repository_is_none(tmp_path):
    assert load_hook(str(tmp_path), "pre-commit-annex") is None


def test_load_hook_missing_directory_is_none(tmp_path):
    assert load_hook(str(tmp_path / "missing"), "pre-commit-annex") is None


@needs_git
def test_load_hook_without_git_on_path(git_repo, tmp_path, monkeypatch):
    _write_hook(git_repo, "echo x\n")
    monkeypatch.setenv("PATH", str(tmp_path))
    assert load_hook(git_repo, "pre-commit-annex") is None


@needs_git
def test_load_hook_finds_the_packaged_blocks(git_repo):
    _write_hook(git_repo, _tpl("pre-commit-annex") + _tpl(T_VC) + _tpl(T_NA))
    tb = load_hook(git_repo, "pre-commit-annex")
    assert _has_block(tb, TOKEN_VIDEOS_CURATION)
    assert _has_block(tb, TOKEN_NO_ACTION)


@needs_git
def test_load_hook_none_means_nothing_installed(git_repo):
    """get_installed_scenarios turns None into an empty set."""
    assert load_hook(git_repo, "pre-commit-annex") is None
    assert get_installed_scenarios(git_repo) == set()
    _write_hook(git_repo, "")  # an empty hook: a buffer, still nothing installed
    assert load_hook(git_repo, "pre-commit-annex") is not None
    assert get_installed_scenarios(git_repo) == set()


# ---------------------------------------------------------------------------
# save_hook (git only, no git-annex needed)
# ---------------------------------------------------------------------------


def _hook_path(repo, name="pre-commit-annex"):
    return os.path.join(repo, ".git", "hooks", name)


def _read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


@needs_git
def test_save_hook_creates_a_missing_hook(git_repo):
    path = save_hook(git_repo, "pre-commit-annex", TextBuffer("#!/bin/sh\necho x\n"))
    assert _same(path, _hook_path(git_repo))
    assert _read_bytes(path) == b"#!/bin/sh\necho x\n"


@needs_git
def test_save_hook_new_hook_is_executable(git_repo):
    path = save_hook(git_repo, "pre-commit-annex", TextBuffer("#!/bin/sh\n"))
    assert os.stat(path).st_mode & 0o777 == 0o755
    assert os.access(path, os.X_OK)


@needs_git
def test_save_hook_new_hook_is_executable_whatever_the_umask(git_repo):
    old = os.umask(0o077)
    try:
        path = save_hook(git_repo, "pre-commit-annex", TextBuffer("#!/bin/sh\n"))
    finally:
        os.umask(old)
    assert os.stat(path).st_mode & 0o777 == 0o755


@needs_git
def test_save_hook_creates_the_hooks_directory(git_repo):
    shutil.rmtree(os.path.join(git_repo, ".git", "hooks"))
    path = save_hook(git_repo, "pre-commit-annex", TextBuffer("#!/bin/sh\n"))
    assert os.path.isfile(path)
    assert os.stat(path).st_mode & 0o777 == 0o755


@needs_git
def test_save_hook_replaces_the_content_of_an_existing_hook(git_repo):
    _write_hook(git_repo, "#!/bin/sh\necho old\necho older\necho oldest\n")
    save_hook(git_repo, "pre-commit-annex", TextBuffer("#!/bin/sh\necho new\n"))
    assert _read_bytes(_hook_path(git_repo)) == b"#!/bin/sh\necho new\n"  # truncated


@needs_git
@pytest.mark.parametrize("mode", [0o755, 0o700, 0o644])
def test_save_hook_keeps_the_mode_of_an_existing_hook(git_repo, mode):
    path = _write_hook(git_repo, "echo old\n")
    os.chmod(path, mode)
    save_hook(git_repo, "pre-commit-annex", TextBuffer("echo new\n"))
    assert os.stat(path).st_mode & 0o777 == mode  # a non-executable hook stays so


@needs_git
def test_save_hook_writes_the_text_as_is(git_repo):
    text = "#!/bin/sh\r\necho x\r\nmixed\nlast"
    path = save_hook(git_repo, "pre-commit-annex", TextBuffer(text))
    assert _read_bytes(path) == text.encode()  # no newline translation


@needs_git
def test_save_hook_writes_unicode_as_utf8(git_repo):
    path = save_hook(git_repo, "pre-commit-annex", TextBuffer("# na\u00efve \u4e2d\n"))
    assert _read_bytes(path) == "# na\u00efve \u4e2d\n".encode("utf-8")


@needs_git
def test_save_hook_restores_bytes_that_were_escaped_when_reading(git_repo):
    """Text read with surrogateescape (invalid UTF-8) is written back as bytes."""
    path = save_hook(git_repo, "pre-commit-annex", TextBuffer("echo \udcff\udcfe\n"))
    assert _read_bytes(path) == b"echo \xff\xfe\n"


@needs_git
def test_save_hook_empty_buffer_writes_an_empty_file(git_repo):
    path = save_hook(git_repo, "pre-commit-annex", TextBuffer())
    assert os.path.isfile(path)
    assert _read_bytes(path) == b""


@needs_git
def test_save_hook_does_not_change_the_buffer(git_repo):
    tb = TextBuffer("a\nb")
    tb.append("c\n")
    save_hook(git_repo, "pre-commit-annex", tb)
    assert tb.lines == ["a\n", "b\n", "c\n"]
    assert tb.original == "a\nb"


@needs_git
def test_save_hook_returns_the_path(git_repo):
    path = save_hook(git_repo, "pre-commit-annex", TextBuffer("x\n"))
    assert path == get_git_hooks_path(git_repo, "pre-commit-annex")


@needs_git
def test_save_hook_other_hook_name(git_repo):
    save_hook(git_repo, "pre-commit", TextBuffer("echo a\n"))
    save_hook(git_repo, "pre-commit-annex", TextBuffer("echo b\n"))
    assert _read_bytes(_hook_path(git_repo, "pre-commit")) == b"echo a\n"
    assert _read_bytes(_hook_path(git_repo)) == b"echo b\n"


@needs_git
def test_save_hook_from_a_subdirectory(git_repo):
    sub_dir = os.path.join(git_repo, "sub", "dir")
    os.makedirs(sub_dir)
    path = save_hook(sub_dir, "pre-commit-annex", TextBuffer("echo x\n"))
    assert _same(path, _hook_path(git_repo))
    assert _read_bytes(_hook_path(git_repo)) == b"echo x\n"


@needs_git
def test_save_hook_honors_core_hooks_path(git_repo, tmp_path):
    custom = tmp_path / "custom-hooks"  # does not exist yet
    _git(git_repo, "config", "core.hooksPath", str(custom))
    path = save_hook(git_repo, "pre-commit-annex", TextBuffer("echo x\n"))
    assert _same(path, str(custom / "pre-commit-annex"))
    assert (custom / "pre-commit-annex").read_text() == "echo x\n"
    assert not os.path.exists(_hook_path(git_repo))


def test_save_hook_not_a_repository_raises_and_creates_nothing(tmp_path):
    with pytest.raises(ValueError):
        save_hook(str(tmp_path), "pre-commit-annex", TextBuffer("x\n"))
    assert os.listdir(tmp_path) == []


def test_save_hook_missing_directory_raises(tmp_path):
    with pytest.raises(ValueError):
        save_hook(str(tmp_path / "missing"), "pre-commit-annex", TextBuffer("x\n"))
    assert not (tmp_path / "missing").exists()


@needs_git
def test_save_hook_without_git_on_path_raises(git_repo, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(ValueError):
        save_hook(git_repo, "pre-commit-annex", TextBuffer("x\n"))
    assert not os.path.exists(_hook_path(git_repo))


@needs_git
def test_save_hook_to_a_directory_raises(git_repo):
    os.makedirs(_hook_path(git_repo))
    with pytest.raises(OSError):
        save_hook(git_repo, "pre-commit-annex", TextBuffer("x\n"))


@needs_git
def test_save_hook_then_load_hook_round_trip(git_repo):
    text = "#!/bin/sh\necho x\n# last"
    save_hook(git_repo, "pre-commit-annex", TextBuffer(text))
    tb = load_hook(git_repo, "pre-commit-annex")
    assert tb is not None
    assert tb.text == text
    assert tb == TextBuffer(text)


@needs_git
def test_install_flow_new_hook_from_the_default(git_repo):
    """What the installer does: no hook, default text, one block per scenario, save."""
    tb = load_hook(git_repo, "pre-commit-annex")
    assert tb is None
    tb = TextBuffer(_tpl("pre-commit-annex"))
    _patch_block(tb, TOKEN_VIDEOS_CURATION, T_VC)
    _patch_block(tb, TOKEN_NO_ACTION, T_NA)
    path = save_hook(git_repo, "pre-commit-annex", tb)
    assert os.stat(path).st_mode & 0o777 == 0o755
    assert get_installed_scenarios(git_repo) == {
        Scenario.VIDEOS_CURATION,
        Scenario.NO_ACTION,
    }
    assert open(path).read() == _tpl("pre-commit-annex") + _tpl(T_VC) + _tpl(T_NA)


@needs_git
def test_install_flow_updates_an_outdated_block_in_a_foreign_hook(git_repo):
    old = (
        f"# BEGIN {TOKEN_VIDEOS_CURATION} (old)\n"
        "echo old\n"
        f"# END {TOKEN_VIDEOS_CURATION}\n"
    )
    path = _write_hook(git_repo, "#!/bin/sh\necho foreign\n" + old + "echo tail\n")
    os.chmod(path, 0o755)
    tb = load_hook(git_repo, "pre-commit-annex")
    _patch_block(tb, TOKEN_VIDEOS_CURATION, T_VC)
    save_hook(git_repo, "pre-commit-annex", tb)
    assert open(path).read() == "#!/bin/sh\necho foreign\n" + _tpl(T_VC) + "echo tail\n"
    # the same install again leaves the file as it is
    tb = load_hook(git_repo, "pre-commit-annex")
    _patch_block(tb, TOKEN_VIDEOS_CURATION, T_VC)
    before = _read_bytes(path)
    save_hook(git_repo, "pre-commit-annex", tb)
    assert _read_bytes(path) == before


@needs_git
def test_load_hook_does_not_translate_line_endings(git_repo):
    path = _hook_path(git_repo)
    with open(path, "wb") as f:
        f.write(b"#!/bin/sh\r\necho x\r\nmixed\nlast")
    tb = load_hook(git_repo, "pre-commit-annex")
    assert tb.lines == ["#!/bin/sh\r\n", "echo x\r\n", "mixed\n", "last"]
    assert tb.original == "#!/bin/sh\r\necho x\r\nmixed\nlast"


@needs_git
def test_load_hook_keeps_invalid_bytes_escaped(git_repo):
    with open(_hook_path(git_repo), "wb") as f:
        f.write(b"echo \xff\xfe\n")
    tb = load_hook(git_repo, "pre-commit-annex")
    assert tb.text == "echo \udcff\udcfe\n"  # not U+FFFD


@needs_git
@pytest.mark.parametrize(
    "raw",
    [
        b"#!/bin/sh\necho x\n",
        b"#!/bin/sh\r\necho x\r\n",  # CRLF
        b"#!/bin/sh\necho x",  # no final newline
        b"a\r\nb\nc\r\n",  # mixed endings
        b"echo \xff\xfe na\xc3\xafve\n",  # invalid UTF-8 and valid UTF-8
        b"\xef\xbb\xbf#!/bin/sh\n",  # a BOM stays
        b"x\x0cy\xe2\x80\xa8z\n",  # form feed and U+2028 inside a line
        b"\n\n\n",
        b"",
        b"#!/bin/sh\r\necho \xff\xfe na\xc3\xafve\r\nlast",
    ],
)
def test_load_hook_then_save_hook_keeps_every_byte(git_repo, raw):
    path = _hook_path(git_repo)
    with open(path, "wb") as f:
        f.write(raw)
    tb = load_hook(git_repo, "pre-commit-annex")
    assert tb is not None
    save_hook(git_repo, "pre-commit-annex", tb)
    assert _read_bytes(path) == raw


@needs_git
def test_load_patch_save_keeps_foreign_bytes_and_endings(git_repo):
    """An install changes only its block: CRLF lines and bad bytes around it stay."""
    head = b"#!/bin/sh\r\necho \xff\xfe na\xc3\xafve\r\n"
    tail = b"echo tail\r\nlast"
    path = _hook_path(git_repo)
    with open(path, "wb") as f:
        f.write(head + tail)
    tb = load_hook(git_repo, "pre-commit-annex")
    _patch_block(tb, TOKEN_NO_ACTION, T_NA)
    save_hook(git_repo, "pre-commit-annex", tb)
    raw = _read_bytes(path)
    assert raw.startswith(head + tail + b"\n")  # the last line got its ending
    assert raw.endswith(_tpl(T_NA).encode())
    assert get_installed_scenarios(git_repo) == {Scenario.NO_ACTION}


@needs_git
def test_detection_works_on_a_hook_with_invalid_bytes(git_repo):
    with open(_hook_path(git_repo), "wb") as f:
        f.write(b"#!/bin/sh\necho \xff\xfe\n" + _tpl(T_VC).encode())
    assert get_installed_scenarios(git_repo) == {Scenario.VIDEOS_CURATION}


# ---------------------------------------------------------------------------
# do_main: the installer (git only, a local annex.uuid is enough for the check)
# ---------------------------------------------------------------------------

SCRIPT_NAME = "reprostim-videos-curation"


@pytest.fixture
def annex_repo(git_repo):
    _git(git_repo, "config", "annex.uuid", "00000000-0000-0000-0000-000000000000")
    return git_repo


def _install(repo, scenarios=(Scenario.VIDEOS_CURATION,), **kw):
    out = []
    res = do_main(repo, list(scenarios), out_func=out.append, **kw)
    return res, "\n".join(out)


def _mode(path):
    return os.stat(path).st_mode & 0o777


@needs_git
def test_do_main_videos_curation_into_a_new_hook(annex_repo):
    res, out = _install(annex_repo)
    assert res == 0, out
    hook, script = _hook_path(annex_repo), _hook_path(annex_repo, SCRIPT_NAME)
    assert open(hook).read() == _tpl("pre-commit-annex") + _tpl(T_VC)
    assert _mode(hook) == 0o755
    assert open(script).read() == _tpl(SCRIPT_NAME)
    assert _mode(script) == 0o755
    assert get_installed_scenarios(annex_repo) == {Scenario.VIDEOS_CURATION}


@needs_git
def test_do_main_no_action_into_a_new_hook_has_no_script(annex_repo):
    res, out = _install(annex_repo, [Scenario.NO_ACTION])
    assert res == 0, out
    assert open(_hook_path(annex_repo)).read() == _tpl("pre-commit-annex") + _tpl(T_NA)
    assert not os.path.exists(_hook_path(annex_repo, SCRIPT_NAME))
    assert get_installed_scenarios(annex_repo) == {Scenario.NO_ACTION}


@needs_git
def test_do_main_second_run_changes_nothing(annex_repo):
    assert _install(annex_repo)[0] == 0
    hook, script = _hook_path(annex_repo), _hook_path(annex_repo, SCRIPT_NAME)
    before = (_read_bytes(hook), _read_bytes(script))
    mtimes = (os.stat(hook).st_mtime_ns, os.stat(script).st_mtime_ns)
    assert _install(annex_repo)[0] == 0
    assert (_read_bytes(hook), _read_bytes(script)) == before
    assert (os.stat(hook).st_mtime_ns, os.stat(script).st_mtime_ns) == mtimes


@needs_git
def test_do_main_keeps_foreign_hook_content_bytes_and_mode(annex_repo):
    foreign = b"#!/bin/sh\r\necho \xff\xfe na\xc3\xafve\r\necho last"
    hook = _hook_path(annex_repo)
    with open(hook, "wb") as f:
        f.write(foreign)
    os.chmod(hook, 0o700)
    assert _install(annex_repo)[0] == 0
    raw = _read_bytes(hook)
    assert raw.startswith(foreign + b"\n")
    assert raw.endswith(_tpl(T_VC).encode())
    assert _mode(hook) == 0o700


@needs_git
def test_do_main_keeps_an_installed_block_without_force(annex_repo):
    """A block that is there is not touched, even if it differs from the template."""
    old = (
        f"# BEGIN {TOKEN_VIDEOS_CURATION} (old)\n"
        "echo old\n"
        f"# END {TOKEN_VIDEOS_CURATION}\n"
    )
    text = "#!/bin/sh\necho head\n" + old + "echo tail\n"
    _write_hook(annex_repo, text)
    assert _install(annex_repo)[0] == 0
    assert open(_hook_path(annex_repo)).read() == text


@needs_git
def test_do_main_force_replaces_only_the_block(annex_repo):
    old = (
        f"# BEGIN {TOKEN_VIDEOS_CURATION} (old)\n"
        "echo old\n"
        f"# END {TOKEN_VIDEOS_CURATION}\n"
    )
    _write_hook(annex_repo, "#!/bin/sh\necho head\n" + old + "echo tail\n")
    assert _install(annex_repo, force=True)[0] == 0
    assert open(_hook_path(annex_repo)).read() == (
        "#!/bin/sh\necho head\n" + _tpl(T_VC) + "echo tail\n"
    )


@needs_git
def test_do_main_installs_the_scenario_once_for_duplicates(annex_repo):
    assert _install(annex_repo, [Scenario.VIDEOS_CURATION] * 3)[0] == 0
    assert (
        open(_hook_path(annex_repo)).read().count(f"# BEGIN {TOKEN_VIDEOS_CURATION}")
        == 1
    )


@needs_git
def test_do_main_script_that_differs_is_replaced(annex_repo):
    """A managed file: any other content is replaced by the packaged one."""
    hook = _hook_path(annex_repo)
    script = _hook_path(annex_repo, SCRIPT_NAME)
    for old in ("echo old\n", _tpl(SCRIPT_NAME) + "echo edited\n", ""):
        with open(script, "w") as f:
            f.write(old)
        os.chmod(script, 0o755)
        if os.path.exists(hook):
            os.remove(hook)  # no block in the hook, so the script is looked at
        assert _install(annex_repo)[0] == 0
        assert open(script).read() == _tpl(SCRIPT_NAME)


@needs_git
def test_do_main_script_that_is_the_same_is_left_alone(annex_repo):
    script = _hook_path(annex_repo, SCRIPT_NAME)
    with open(script, "w") as f:
        f.write(_tpl(SCRIPT_NAME))
    os.chmod(script, 0o700)
    mtime = os.stat(script).st_mtime_ns
    assert _install(annex_repo)[0] == 0
    assert os.stat(script).st_mtime_ns == mtime
    assert _mode(script) == 0o700


@needs_git
def test_do_main_script_does_not_need_a_version_line(annex_repo):
    text = _tpl(SCRIPT_NAME)
    assert "reprostim-hook-version" in text  # the line is a comment, not read
    script = _hook_path(annex_repo, SCRIPT_NAME)
    with open(script, "w") as f:
        f.write(text.replace("reprostim-hook-version", "something-else"))
    assert _install(annex_repo)[0] == 0
    assert open(script).read() == text


@needs_git
def test_do_main_dry_run_writes_nothing(annex_repo):
    assert _install(annex_repo, dry_run=True)[0] == 0
    assert not os.path.exists(_hook_path(annex_repo))
    assert not os.path.exists(_hook_path(annex_repo, SCRIPT_NAME))


@needs_git
def test_do_main_dry_run_keeps_an_existing_hook(annex_repo):
    _write_hook(annex_repo, "#!/bin/sh\necho x\n")
    assert _install(annex_repo, dry_run=True)[0] == 0
    assert open(_hook_path(annex_repo)).read() == "#!/bin/sh\necho x\n"


@needs_git
def test_do_main_not_an_annex_dataset(git_repo):
    res, out = _install(git_repo)
    assert res == 1
    assert "not a git-annex dataset" in out
    assert not os.path.exists(_hook_path(git_repo))


def test_do_main_not_a_repository(tmp_path):
    res, out = _install(str(tmp_path))
    assert res == 1
    assert os.listdir(tmp_path) == []


@needs_git
def test_do_main_write_error_raises_oserror(annex_repo):
    os.makedirs(_hook_path(annex_repo))  # a directory where the hook should be
    with pytest.raises(OSError):
        _install(annex_repo)


@needs_git
def test_do_main_from_a_subdirectory(annex_repo):
    sub_dir = os.path.join(annex_repo, "sub", "dir")
    os.makedirs(sub_dir)
    assert _install(sub_dir)[0] == 0
    assert get_installed_scenarios(annex_repo) == {Scenario.VIDEOS_CURATION}


@needs_git
def test_do_main_creates_a_missing_core_hooks_path(annex_repo, tmp_path):
    custom = tmp_path / "custom-hooks"
    _git(annex_repo, "config", "core.hooksPath", str(custom))
    assert _install(annex_repo)[0] == 0
    assert (custom / "pre-commit-annex").is_file()
    assert (custom / SCRIPT_NAME).is_file()
    assert not os.path.exists(_hook_path(annex_repo))


@needs_git
def test_do_main_installed_hook_is_found_by_the_inject_check(annex_repo):
    assert _install(annex_repo)[0] == 0
    assert get_installed_scenarios(annex_repo) == {Scenario.VIDEOS_CURATION}
    assert _install(annex_repo, [Scenario.NO_ACTION], force=True)[0] == 0


@needs_annex
def test_do_main_installed_hook_marks_files_in_a_real_commit(repo):
    """End to end: the installed hook runs from `git commit` of a real annex repo."""
    assert _install(repo)[0] == 0
    path = "sub-01/sub-01_recording-reprostim_audiovideo.mkv"
    other = "sub-01/sub-01_task-x_bold.nii.gz"
    _annex_add(repo, path, other)
    _git(repo, "commit", "-q", "-m", "add video")
    assert _meta(repo, path) == VALUE
    assert _meta(repo, other) == ""


# ---------------------------------------------------------------------------
# AhContext
# ---------------------------------------------------------------------------


def test_ah_context_defaults():
    ctx = AhContext()
    assert ctx.dataset_home == "."
    assert ctx.scenarios == []
    assert ctx.dry_run is False
    assert ctx.force is False
    assert ctx.verbose is False
    assert ctx.out_func is print


def test_ah_context_keeps_the_given_values():
    out = []
    ctx = AhContext(
        dataset_home="/ds",
        scenarios=[Scenario.NO_ACTION],
        dry_run=True,
        force=True,
        verbose=True,
        out_func=out.append,
    )
    assert ctx.dataset_home == "/ds"
    assert ctx.scenarios == [Scenario.NO_ACTION]
    assert (ctx.dry_run, ctx.force, ctx.verbose) == (True, True, True)
    ctx.out_func("x")
    assert out == ["x"]


def test_ah_context_converts_scenario_values():
    ctx = AhContext(scenarios=["videos-curation", Scenario.NO_ACTION])
    assert ctx.scenarios == [Scenario.VIDEOS_CURATION, Scenario.NO_ACTION]
    assert all(isinstance(s, Scenario) for s in ctx.scenarios)


def test_ah_context_rejects_an_unknown_scenario():
    with pytest.raises(ValueError):
        AhContext(scenarios=["nope"])


def test_ah_context_rejects_an_out_func_that_is_not_callable():
    with pytest.raises(ValueError):
        AhContext(out_func="print")


def test_ah_context_instances_do_not_share_the_scenario_list():
    a, b = AhContext(), AhContext()
    a.scenarios.append(Scenario.NO_ACTION)
    assert b.scenarios == []


@needs_git
def test_install_scenario_uses_the_context(annex_repo):
    ctx = AhContext(dataset_home=annex_repo)
    install_scenario(ctx, Scenario.VIDEOS_CURATION)
    hook, script = _hook_path(annex_repo), _hook_path(annex_repo, SCRIPT_NAME)
    assert open(hook).read() == _tpl("pre-commit-annex") + _tpl(T_VC)
    assert open(script).read() == _tpl(SCRIPT_NAME)
    assert _mode(hook) == _mode(script) == 0o755
    before = (_read_bytes(hook), _read_bytes(script))
    mtimes = (os.stat(hook).st_mtime_ns, os.stat(script).st_mtime_ns)
    install_scenario(ctx, Scenario.VIDEOS_CURATION)  # already installed
    assert (_read_bytes(hook), _read_bytes(script)) == before
    assert (os.stat(hook).st_mtime_ns, os.stat(script).st_mtime_ns) == mtimes


@needs_git
def test_install_scenario_no_action_has_no_script(annex_repo):
    install_scenario(AhContext(dataset_home=annex_repo), Scenario.NO_ACTION)
    assert open(_hook_path(annex_repo)).read() == _tpl("pre-commit-annex") + _tpl(T_NA)
    assert not os.path.exists(_hook_path(annex_repo, SCRIPT_NAME))


@needs_git
def test_install_scenario_dry_run_writes_nothing(annex_repo):
    ctx = AhContext(dataset_home=annex_repo, dry_run=True)
    install_scenario(ctx, Scenario.VIDEOS_CURATION)
    assert not os.path.exists(_hook_path(annex_repo))
    assert not os.path.exists(_hook_path(annex_repo, SCRIPT_NAME))


# ---------------------------------------------------------------------------
# do_main: a half block is refused, the script is refreshed (git only)
# ---------------------------------------------------------------------------

FOREIGN_LINE = "echo IMPORTANT-FOREIGN-LINE\n"
HALF_VC = f"#!/bin/sh\n# BEGIN {TOKEN_VIDEOS_CURATION}\n{FOREIGN_LINE}"


def _snapshot(repo):
    """Bytes of every file in the hooks directory, to tell that nothing changed."""
    hooks = os.path.join(repo, ".git", "hooks")
    return {
        n: _read_bytes(os.path.join(hooks, n))
        for n in sorted(os.listdir(hooks))
        if os.path.isfile(os.path.join(hooks, n))
    }


@needs_git
def test_do_main_half_block_is_refused_and_nothing_is_written(annex_repo):
    _write_hook(annex_repo, HALF_VC)
    before = _snapshot(annex_repo)
    res, out = _install(annex_repo)
    assert res == 1
    assert out.startswith("ERROR: ")
    assert f"# BEGIN {TOKEN_VIDEOS_CURATION}" in out
    assert "pre-commit-annex" in out
    assert _snapshot(annex_repo) == before  # no new block, no script
    assert not os.path.exists(_hook_path(annex_repo, SCRIPT_NAME))


@needs_git
def test_do_main_half_block_with_force_keeps_the_foreign_lines(annex_repo):
    """--force must not replace the span from an orphan BEGIN to a new END."""
    _write_hook(annex_repo, HALF_VC)
    before = _snapshot(annex_repo)
    res, out = _install(annex_repo, force=True)
    assert res == 1
    assert _snapshot(annex_repo) == before
    assert FOREIGN_LINE in open(_hook_path(annex_repo)).read()


@needs_git
def test_do_main_half_block_end_only_is_not_a_half_block(annex_repo):
    """A lone END is no BEGIN: the install appends a block, nothing is refused."""
    _write_hook(annex_repo, f"#!/bin/sh\n# END {TOKEN_VIDEOS_CURATION}\n")
    assert _install(annex_repo)[0] == 0
    assert get_installed_scenarios(annex_repo) == {Scenario.VIDEOS_CURATION}


@needs_git
def test_do_main_half_block_of_another_scenario_does_not_matter(annex_repo):
    _write_hook(annex_repo, HALF_VC)
    assert _install(annex_repo, [Scenario.NO_ACTION])[0] == 0
    assert get_installed_scenarios(annex_repo) == {Scenario.NO_ACTION}
    assert FOREIGN_LINE in open(_hook_path(annex_repo)).read()


@needs_git
def test_do_main_half_block_of_a_later_scenario_stops_before_the_first_write(
    annex_repo,
):
    _write_hook(annex_repo, HALF_VC)
    before = _snapshot(annex_repo)
    res, out = _install(annex_repo, [Scenario.NO_ACTION, Scenario.VIDEOS_CURATION])
    assert res == 1
    assert _snapshot(annex_repo) == before  # the no-action block is not written
    assert get_installed_scenarios(annex_repo) == set()


@needs_git
def test_do_main_half_block_in_a_dry_run_is_also_refused(annex_repo):
    _write_hook(annex_repo, HALF_VC)
    res, out = _install(annex_repo, dry_run=True)
    assert res == 1
    assert "without a following" in out


def _validate(repo, text, scenarios=(Scenario.VIDEOS_CURATION,)):
    """Write the hook of the repository and validate it for the scenarios."""
    _write_hook(repo, text)
    return validate_installed_hooks(
        AhContext(dataset_home=repo, scenarios=list(scenarios))
    )


@needs_git
def test_validate_installed_hooks_valid_hooks(annex_repo):
    begin = f"# BEGIN {TOKEN_VIDEOS_CURATION}\n"
    end = f"# END {TOKEN_VIDEOS_CURATION}\n"
    assert _validate(annex_repo, "") == []  # empty
    assert _validate(annex_repo, "echo x\n") == []  # no markers
    assert _validate(annex_repo, begin + end) == []  # a block
    assert _validate(annex_repo, end) == []  # a lone END
    assert _validate(annex_repo, end + begin + "echo\n" + end) == []  # END first
    assert _validate(annex_repo, begin + end + begin + "echo\n") == []  # orphan last


@needs_git
def test_validate_installed_hooks_half_block(annex_repo):
    begin = f"# BEGIN {TOKEN_VIDEOS_CURATION}\n"
    end = f"# END {TOKEN_VIDEOS_CURATION}\n"
    for text in (begin, begin + "echo x\n", end + begin):
        errors = _validate(annex_repo, text)
        assert len(errors) == 1
        assert f"'# BEGIN {TOKEN_VIDEOS_CURATION}' without a following" in errors[0]
        assert f"'# END {TOKEN_VIDEOS_CURATION}'" in errors[0]
        assert errors[0].endswith("fix or remove it by hand")


@needs_git
def test_validate_installed_hooks_names_the_full_hook_path(annex_repo):
    _write_hook(annex_repo, HALF_VC)
    errors = validate_installed_hooks(
        AhContext(dataset_home=annex_repo, scenarios=[Scenario.VIDEOS_CURATION])
    )
    assert len(errors) == 1
    assert errors[0].startswith(get_git_hooks_path(annex_repo, "pre-commit-annex"))


@needs_git
def test_validate_installed_hooks_only_the_scenarios_of_the_context(annex_repo):
    half_na = f"# BEGIN {TOKEN_NO_ACTION}\n"
    assert _validate(annex_repo, half_na, [Scenario.VIDEOS_CURATION]) == []
    assert len(_validate(annex_repo, half_na, [Scenario.NO_ACTION])) == 1
    assert _validate(annex_repo, half_na, []) == []  # no scenarios, nothing to check


@needs_git
def test_validate_installed_hooks_reports_every_problem(annex_repo):
    text = f"# BEGIN {TOKEN_VIDEOS_CURATION}\n# BEGIN {TOKEN_NO_ACTION}\n"
    errors = _validate(annex_repo, text, [Scenario.VIDEOS_CURATION, Scenario.NO_ACTION])
    assert len(errors) == 2
    assert TOKEN_VIDEOS_CURATION in errors[0]
    assert TOKEN_NO_ACTION in errors[1]


@needs_git
def test_validate_installed_hooks_a_repeated_scenario_is_reported_once(annex_repo):
    text = f"# BEGIN {TOKEN_VIDEOS_CURATION}\n"
    assert len(_validate(annex_repo, text, [Scenario.VIDEOS_CURATION] * 3)) == 1


@needs_git
def test_validate_installed_hooks_reads_the_hook_of_the_dataset(annex_repo):
    ctx = AhContext(dataset_home=annex_repo, scenarios=[Scenario.VIDEOS_CURATION])
    assert validate_installed_hooks(ctx) == []  # no hook yet
    _write_hook(annex_repo, HALF_VC)
    assert len(validate_installed_hooks(ctx)) == 1
    _write_hook(annex_repo, "echo x\n")  # the hook is read again on every call
    assert validate_installed_hooks(ctx) == []


def test_validate_installed_hooks_without_a_repository_is_valid(tmp_path):
    """No hook can be loaded, so there is nothing to validate."""
    ctx = AhContext(dataset_home=str(tmp_path), scenarios=[Scenario.VIDEOS_CURATION])
    assert validate_installed_hooks(ctx) == []


@needs_git
def test_validate_installed_hooks_does_not_write(annex_repo):
    _write_hook(annex_repo, HALF_VC)
    before = _snapshot(annex_repo)
    ctx = AhContext(dataset_home=annex_repo, scenarios=[Scenario.VIDEOS_CURATION])
    validate_installed_hooks(ctx)
    assert _snapshot(annex_repo) == before


@needs_git
def test_do_main_reports_every_problem_and_writes_nothing(annex_repo):
    _write_hook(annex_repo, f"{HALF_VC}# BEGIN {TOKEN_NO_ACTION}\n")
    before = _snapshot(annex_repo)
    res, out = _install(annex_repo, [Scenario.NO_ACTION, Scenario.VIDEOS_CURATION])
    assert res == 1
    lines = out.splitlines()
    assert len(lines) == 2
    assert all(line.startswith("ERROR: ") for line in lines)
    assert _snapshot(annex_repo) == before


@needs_git
def test_do_main_outdated_script_is_kept_when_the_block_is_there(annex_repo):
    """The script is looked at only when the scenario is installed (or --force)."""
    assert _install(annex_repo)[0] == 0
    hook, script = _hook_path(annex_repo), _hook_path(annex_repo, SCRIPT_NAME)
    with open(script, "w") as f:
        f.write("echo old script\n")
    hook_before = _read_bytes(hook)
    assert _install(annex_repo)[0] == 0
    assert open(script).read() == "echo old script\n"
    assert _read_bytes(hook) == hook_before


@needs_git
def test_do_main_force_refreshes_an_outdated_script(annex_repo):
    assert _install(annex_repo)[0] == 0
    script = _hook_path(annex_repo, SCRIPT_NAME)
    with open(script, "w") as f:
        f.write("echo old script\n")
    assert _install(annex_repo, force=True)[0] == 0
    assert open(script).read() == _tpl(SCRIPT_NAME)
    assert _mode(script) == 0o755


@needs_git
def test_do_main_missing_script_is_not_restored_when_the_block_is_there(annex_repo):
    assert _install(annex_repo)[0] == 0
    script = _hook_path(annex_repo, SCRIPT_NAME)
    os.remove(script)
    assert _install(annex_repo)[0] == 0
    assert not os.path.exists(script)


@needs_git
def test_do_main_force_restores_a_missing_script(annex_repo):
    assert _install(annex_repo)[0] == 0
    script = _hook_path(annex_repo, SCRIPT_NAME)
    os.remove(script)
    assert _install(annex_repo, force=True)[0] == 0
    assert open(script).read() == _tpl(SCRIPT_NAME)
    assert _mode(script) == 0o755


@needs_git
def test_do_main_script_is_written_before_the_hook(annex_repo, monkeypatch):
    """The hook must never call a script that is not there yet."""
    order = []
    import reprostim.bids.annex_hooks as ah

    real_copy, real_save = ah._copy_script, ah.save_hook
    monkeypatch.setattr(
        ah, "_copy_script", lambda *a, **k: (order.append("script"), real_copy(*a, **k))
    )
    monkeypatch.setattr(
        ah, "save_hook", lambda *a, **k: (order.append("hook"), real_save(*a, **k))[1]
    )
    assert _install(annex_repo)[0] == 0
    assert order == ["script", "hook"]


@needs_git
def test_do_main_dry_run_leaves_an_outdated_script_alone(annex_repo):
    assert _install(annex_repo)[0] == 0
    script = _hook_path(annex_repo, SCRIPT_NAME)
    with open(script, "w") as f:
        f.write("echo old script\n")
    assert _install(annex_repo, dry_run=True)[0] == 0
    assert open(script).read() == "echo old script\n"


@needs_git
def test_do_main_no_action_installed_has_no_script_to_refresh(annex_repo):
    assert _install(annex_repo, [Scenario.NO_ACTION])[0] == 0
    assert _install(annex_repo, [Scenario.NO_ACTION])[0] == 0
    assert not os.path.exists(_hook_path(annex_repo, SCRIPT_NAME))
