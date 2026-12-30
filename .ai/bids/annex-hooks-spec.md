# `setup-annex-hooks` Specification

## Overview

`setup-annex-hooks` is a CLI command that installs git hooks into a git-annex / DataLad
repository so that newly added ReproStim videos and `_scans.tsv` files are automatically marked
with git-annex metadata `distribution-restrictions=sensitive-uncurated`.

Motivation: only unrestricted data is shared on the public `datasets.datalad.org`; everything else
stays on the private hub. A remote's `git annex wanted` expression such as
`(not metadata=distribution-restrictions=*)` keeps restricted files off the public remote. Newly
injected videos are uncurated and potentially sensitive, so they must be restricted **by default**.
A human or AI reviewer later "releases" a file by removing the `distribution-restrictions` field.

Corresponds to GitHub issue: https://github.com/ReproNim/reprostim/issues/287

**Status: implemented in a simplified form** — the `reprostim-videos-curation` script, the
detection API, the `TextBuffer` helpers and the installer `do_main` (`reprostim setup-annex-hooks`)
work and are tested. Several rules of the first installer design (checks before writing, the
`no-action` exclusivity, user-facing messages) are **not implemented** now: see
[The installer](#the-installer-do_main), "Not implemented (decision pending)".
See [annex-hooks-tasks.md](annex-hooks-tasks.md) for the checklist.
Everything not stated in the issue is a **proposal**, listed in
[Open Questions / TODOs](#open-questions--todos).

> **Design constraint (from the issue).** [`bids-inject`](inject-spec.md) stays agnostic of
> git / git-annex / DataLad: it never sets metadata itself. Marking is done by the hook, so it also
> works for files added by `datalad run`, `datalad save`, or `git annex add` + `git commit`.
> The only git-related behavior `bids-inject` gets is a read-only check that the hook is installed
> (see [bids-inject integration](#bids-inject-integration)).

---

## Code layout

| Path | Content |
|---|---|
| `src/reprostim/bids/annex_hooks.py` | Logic, no click dependency: `Scenario` enum, install (with a scenario registry, to be added), `is_annex_dataset`, `get_git_hooks_path`, `get_installed_scenarios` |
| `src/reprostim/cli/cmd_setup_annex_hooks.py` | click command `setup-annex-hooks`, thin wrapper over `do_main` |
| `src/reprostim/assets/bids/annex_hooks/` | Packaged hook assets (two scripts and one template), see [Hook assets](#hook-assets) |
| `tests/bids/test_annex_hooks.py` | Unit and integration tests (real temporary git-annex repos) |
| `tests/cli/test_cmd_setup_annex_hooks.py` | CLI layer tests (`do_main` mocked) |

The module lives in the `bids` package because the first scenario is BIDS-specific
(`_scans.tsv`, videos injected by `bids-inject`) and `bids-inject` calls `is_annex_dataset` and `get_installed_scenarios`.
The command name is not prefixed with `bids-`: it configures a repository, not BIDS content.
The assets are read through one helper (like `_get_assets_bids_dir()` in `bids/inject.py`),
so the folder can be moved if non-BIDS scenarios appear.

---

## Hook assets

Hook logic is not embedded in Python strings. It lives in packaged files in
`src/reprostim/assets/bids/annex_hooks/`, read with `importlib.resources`. Two of them are **real,
runnable scripts** that are copied as they are; the others are **templates**, the source text that
is *patched into* an existing `pre-commit-annex` (one per scenario):

| Asset | Kind | Installed as | Role |
|---|---|---|---|
| `pre-commit-annex` | script | `<hooks dir>/pre-commit-annex` | **Default** hook, copied only when the target dataset has none: shebang plus a header comment, no logic |
| `pre-commit-annex.videos-curation.template` | template | block patched into `<hooks dir>/pre-commit-annex` | `BEGIN/END REPROSTIM-VIDEOS-CURATION` block that only **calls** the script below |
| `pre-commit-annex.no-action.template` | template | block patched into `<hooks dir>/pre-commit-annex` | `BEGIN/END REPROSTIM-NO-ACTION` block with comment lines only, no command (scenario `no-action`, no script) |
| `reprostim-videos-curation` | script | `<hooks dir>/reprostim-videos-curation` | **Standalone implementation** of the `videos-curation` scenario |

Folder name: `annex_hooks` mirrors the module `bids/annex_hooks.py` and follows the underscore
style of the other asset names (`scans_base.json`); the folder is only a lookup key for
`importlib.resources`, not a user-facing name, and it is not a Python package. It stays under
`assets/bids/` while the only scenario is BIDS-specific. `hooks`, `annex-hooks` and a top-level
`assets/annex_hooks` were considered; moving the folder is cheap because only the asset loader
refers to it.

Terminology: a **template** is the `*.template` file; a **block** is the region of an installed
hook delimited by the `BEGIN`/`END` lines, produced by patching a template into the hook. The
installer API uses `patch_*` names for that operation (for example patching a scenario template
into a hook), `render_*` would be the step that substitutes values if templates ever get
placeholders.

Why `.template`: only this file is not a script. It is the patch source and may later get
placeholders (rendered before patching), so the name says its role. `.patch` was rejected
(editors, GitHub and `git apply` treat it as a unified diff), and so were `.fragment`, `.block`,
`.part`, `.snippet`, `.macro`, `.inc` and no suffix (describe the shape, not the role, or are
ambiguous). **Today the template is inserted verbatim, with no substitution.** If placeholders are
added, pick a shell-safe syntax such as `@NAME@` (not `${NAME}`), and compare the *rendered* text
when checking whether an installed block is up to date.

Naming: `<hook name>.<scenario>.template` for templates (one per scenario and hook), and
`reprostim-<scenario>` for standalone scripts. Scripts are installed without an extension, under
the same name as the asset.

Rules:

- The default `pre-commit-annex` is generic, it is not scenario-specific. It has a shebang and a
  comment that the file is partly managed by `reprostim setup-annex-hooks` and that other
  content may live outside the BEGIN/END blocks.
- A template is patched in with the same "append block" step whether the hook file was just
  created from the default or already existed. There is no separate code path for a fresh file.
- The two scripts have shebangs, so CI shellcheck lints them (its selector matches any tracked
  file with a shebang at the start of a line). They must be shellcheck-clean. The template has
  no shebang, so CI does not lint it: a test runs `shellcheck -s sh` on it when `shellcheck` is
  available.
- Current state: the default hook and the template have their final content (their invocation
  detail depends on [Open Question #1](#open-questions--todos)); `reprostim-videos-curation` is
  implemented (version `1`, see [Script logic](#script-logic-posix-sh-reprostim-videos-curation)).
- The standalone script has a comment line, `# reprostim-hook-version: <N>`, for information only:
  nothing reads it, the installer compares the whole script text.
- Packaging: confirm with a wheel build that the files are included (`pyproject.toml` lists only
  png and yaml patterns explicitly). `importlib.resources` does not preserve file modes, so the
  installer sets `0755` explicitly on the scripts.

---

## CLI

```
reprostim setup-annex-hooks [OPTIONS]
```

| Option | Description |
|---|---|
| `-d / --dataset PATH` | Dataset (git repo) home directory, default `.` |
| `-s / --scenarios NAME` | Scenario to install, repeatable: `videos-curation` (default) or `no-action`. See [Scenario `no-action`](#scenario-no-action) |
| `-n / --dry-run` | Write nothing (no hook, no script, no directory); the plan is logged at debug level |
| `-f / --force` | Patch the scenario block even if the scenario is already installed, so an outdated block is replaced with the packaged template |
| `-v / --verbose` | Verbose logging (the installer prints no extra output for it yet) |

Scenarios are the `Scenario` `str` enum of `annex_hooks.py`; the installer keeps a registry
`Scenario -> (token, template, script)` (see [The installer](#the-installer-do_main)). The click option lists the values
literally (`click.Choice([...])`, as the other commands do) and the command converts them to
`Scenario` inside the function; a test asserts the two stay in sync. Only `videos-curation`
exists now; unknown names are a usage error listing the available ones. More scenarios (QA parsing output
subdatasets, an incoming dataset of original videos, both uncurated and sensitive by default)
are expected later and must be a one-entry addition.

Exit codes follow [cli/exit-codes-spec.md](../cli/exit-codes-spec.md): `0` on success (including
"already installed"), `1` when `--dataset` is not a git repository or is not git-annex initialized,
or when the hook has a half block (an `ERROR` line is printed for both). A hook or script that cannot be written (for example a directory in
the way) is **not** turned into an exit code now: the `OSError` propagates.

---

## Scenario `videos-curation`

- **Token:** `REPROSTIM-VIDEOS-CURATION` (the marker `bids-inject` checks for). Note: issue #287
  writes it as `REPROSTIM-VIDEO-CURATION` (singular); the plural form was chosen to match the
  scenario name `videos-curation`, and the issue text is superseded on this point.
- **Effect:** for every file **newly added** in the commit, set
  `distribution-restrictions=sensitive-uncurated`.
- **Hook file:** `<git hooks dir>/pre-commit-annex` containing the patched-in template block, which calls
  `<git hooks dir>/reprostim-videos-curation` (see [Open Question #1](#open-questions--todos)
  on how `pre-commit-annex` gets invoked).

### Template (calls the script)

```text
# BEGIN REPROSTIM-VIDEOS-CURATION (do not touch, automatically managed by reprostim setup-annex-hooks)
"$(git rev-parse --git-path hooks)/reprostim-videos-curation" || echo "reprostim-videos-curation failed or not found, ignored" >&2
# END REPROSTIM-VIDEOS-CURATION
```

The template is kept to a single command on purpose: a missing, non-executable or failing script
only prints a message (the shell adds its own error for a missing or non-executable file) and the
`||` branch keeps the exit status `0`, so the commit is never blocked, also when the foreign
hook uses `set -e`.

The hooks directory is resolved with `git rev-parse --git-path hooks`, not from `$0`, because the
hook may be sourced by git-annex's own `pre-commit` hook. The `BEGIN`/`END` lines of the block are
what `get_installed_scenarios` (and so the `bids-inject` check) looks for in `pre-commit-annex`.

### Script logic (POSIX `sh`, `reprostim-videos-curation`)

For each path from `git diff --cached --name-only --diff-filter=A -z` (NUL-separated names are
turned into lines, so a name containing a newline is not supported; BIDS names never do):

1. **Name match** on the file name part, any directory (see
   [Open Question #4](#open-questions--todos)):
   - media: `*_audio.*`, `*_video.*`, `*_audiovideo.*`, also with a ReproIn suffix
     (`*_audiovideo__dup-01.mkv`), any extension except `.json` (BIDS sidecars are not media);
   - events: `*_events.tsv`, `*_events__*.tsv` (QR events of `bids-qr-inject`);
   - scans: `*_scans.tsv`.
2. **Annexed:** the staged entry is a symlink whose target contains `annex/objects/` (locked
   file) or a pointer file smaller than 1 KiB starting with `/annex/objects/` (unlocked file).
   Plain git-tracked files are skipped.
3. **Not already marked:** `git annex metadata -g distribution-restrictions -- <path>` is empty.
   Any existing value, including one a reviewer chose deliberately, is never overwritten.
4. Run `git annex metadata -s distribution-restrictions=sensitive-uncurated -- <path>`.

Not touched: modified, renamed, copied or deleted files. Files that already exist stay as they
are, and a reviewer who removed the field is not overruled by a later commit that modifies the file.
A failure to set metadata on one file is reported on stderr but must not block the commit
(exit `0` from the hook).

The script is self-contained: no `reprostim`, Python or DataLad needed on the machine that commits.

### Hook file format and install rules

Each scenario lives in a delimited block (`# BEGIN <TOKEN>` … `# END <TOKEN>`) so
several scenarios and foreign hook content can coexist in `pre-commit-annex`. A hook file created
from scratch is the packaged default template (it starts with the `/bin/sh` shebang line, not
repeated here: CI shellcheck selects any tracked file with a shebang at the start of a line, which
would pull this `.md` into the check).

Install steps per scenario (`do_main` + `install_scenario`, see
[The installer](#the-installer-do_main)):

1. **Validation** (`do_main` only, before anything is written): a `# BEGIN <token>` line of the
   scenario with no `# END <token>` after it (a half block) is refused with an `ERROR:` line and
   exit code `1`; `--force` and `--dry-run` do not override it. `install_scenario` does **not**
   validate when it is called on its own.
2. **Hook file:** the hook is loaded; when it is missing the buffer starts from the packaged
   default hook. When the scenario's block is already there and `--force` is not given, the
   scenario is skipped: **neither the block nor the script is touched**.
3. **Script** (only `videos-curation`, not in a dry run): `<hooks dir>/reprostim-videos-curation`
   is written, mode `0755`, when it is missing or its text differs from the packaged one, **before**
   the hook is written so that the hook never calls a missing script. An identical script is left
   alone. It is reached only when the scenario is not installed or with `--force`.
4. **Patch and write:** the template is patched in: appended when there is no block, the block
   replaced when there is one (only with `--force`), foreign content is kept. The hook is then
   written with `save_hook` (a new hook gets `0755`, an existing one keeps its mode).
5. The hooks directory comes from `git rev-parse --git-path hooks`, which handles worktrees,
   submodules (`.git` as a file) and `core.hooksPath`. Writes are plain open/write, **not atomic**.

Hooks are not versioned with the dataset, so the command must be re-run on each clone.

A user may also satisfy the `bids-inject` check by hand with a no-action hook containing the two
marker comment lines `# BEGIN REPROSTIM-VIDEOS-CURATION` and `# END REPROSTIM-VIDEOS-CURATION`, which
is the issue's documented escape hatch (the issue says "a token"; both marker lines are required
here so that a stray mention of the token is not taken for an installation).

---

## Scenario `no-action`

An **explicit opt-out**: a hook block that does nothing, installed by `setup-annex-hooks -s
no-action`. It records the decision "files of this dataset are deliberately **not** marked
`distribution-restrictions=sensitive-uncurated`" and silences the warning of `bids-inject`,
`bids-qr-inject` and similar tools. Today the same effect is possible by writing the marker lines
by hand; this scenario makes it a command, with a visible comment in the hook.

- **Name:** `no-action` (enum member `Scenario.NO_ACTION`). It follows the issue's own wording
  ("a no-action hook") and says what the hook does. Names considered: `no-curation` (tied to one
  scenario, easy to misread), `opt-out` (does not say out of what), `none` / `skip` / `noop`
  (vague, or read as a missing value or a flag), `silent` / `disabled` (describe the warning, not
  the decision).
- **Token:** `REPROSTIM-NO-ACTION` (`TOKEN_NO_ACTION`), **its own token**, not the one of
  `videos-curation`. Reusing the `videos-curation` markers would make `get_installed_scenarios`
  report `VIDEOS_CURATION` for a hook that marks nothing.
- **Asset:** only a template, `pre-commit-annex.no-action.template` (comment lines between the
  `BEGIN`/`END` markers, no command). There is **no script**, so the scenario registry must allow
  a scenario without one. The comment says files are deliberately NOT marked.
- **Detection:** `get_installed_scenarios` returns `Scenario.NO_ACTION` when both
  `# BEGIN REPROSTIM-NO-ACTION` and `# END REPROSTIM-NO-ACTION` lines form a block (same `_has_block` rule).
- **`bids-inject` check:** quiet when `get_installed_scenarios(d)` contains `VIDEOS_CURATION` **or**
  `NO_ACTION`. One generic `no-action` silences the warning for every scenario; per-scenario
  opt-outs can come later if that is too coarse.
- **Exclusive with `videos-curation`** (proposal, **not implemented now**): the installer does not
  check the other scenario. `no-action` goes into a hook that has the `videos-curation` block, and
  `videos-curation` goes into one that has the `no-action` block, so both blocks can exist; then
  `videos-curation` is still active (its block runs the script) and the warning is silent. The
  proposal was: refuse `no-action` over `videos-curation` without `--force`, replace the
  `no-action` block when installing `videos-curation`, and reject both in one run.
- **Visibility** (**not implemented now**): installing it prints nothing; the proposal was a line
  saying that new files will NOT be marked. The comment in the template says so.
- **Not a flag:** a per-run switch (`bids-inject --annex-hooks ignore`, a config key) would
  silence the warning without touching `.git/hooks`; that is
  [Open Question #3](#open-questions--todos). The hook is per clone and not versioned, a flag is
  per run or per user, so they are complementary.

**Status:** implemented and tested: the enum member, the token, the template, the CLI choice, the
detection in `get_installed_scenarios`, the quiet `bids-inject` check (`_check_annex_hooks`) and
the install. Not implemented: the exclusivity rule and the visibility line above.

---

## Text buffer structure

`TextBuffer` in `annex_hooks.py` is a **data structure with a constructor, a search method and two edit methods (`replace`, `append`)**: text held in
memory as lines, with the original text to detect changes. It is a standard-library
`@dataclass(init=False)` (generated `==` and `repr`, a hand-written `__init__`). It has **no file
path**, so a test or a dry-run builds one from a string and never touches the disk; the path is an
argument of the functions that load and save it. Functions that load, search, patch and save a text
buffer (the `pre-commit-annex` hook is the first user) will take it as their first argument; they
are **not written yet** and their design is still open.

`TextBuffer(text: Optional[str] = None)` — the constructor takes the initial text (`None` or `""`
gives an empty buffer), splits it into `lines` and stores the text in `original`. The text is split
on `\n` **only**, not on form feed or Unicode line separators, so the lines match what a shell and
git see as lines.

| Field | Meaning |
|---|---|
| `lines: List[str]` | Current content split into lines **with their line endings kept**; the only stored copy of the current text (no stored `text` field, it would drift from `lines`, see the `text` property below) |
| `original: str` | The text as given to the constructor, to tell whether it changed and for a dry-run diff; it does not follow later changes of `lines` |

### `text`

`TextBuffer.text` is a **read-only property**: the current text, `"".join(lines)`. It is computed
on every access, so it can never drift from `lines` (and it is not a dataclass field: `==`, `repr`
and the field list do not include it). Assigning to it raises `AttributeError`. `TextBuffer(t).text
== t` for any `t`, so it is the constructor's inverse; after edits, `buf.text != buf.original`
tells whether the text changed. It is linear in the size of the text, which is nothing for a hook.

### `find_marker`

`TextBuffer.find_marker(marker, start_line=1, comment="#") -> int` finds the first line that
holds the marker in a comment and returns its **1-based** line number, or **`-1`** when there is
none (`-1` is truthy: callers compare with `> 0`, never test for truth).

- **Match rule:** the line is `[ \t]*<comment>[ \t]*<marker>` where the comment prefix and the
  marker are matched literally (not regular expressions, case sensitive, single spaces as given),
  and the marker must be **followed by whitespace or the end of the line** (the line ending
  counts), so `…-CURATION-X`, `…-CURATION2` and `…-CURATION.` do not match `…-CURATION`. Anything
  may follow that whitespace (the `BEGIN` line carries a "do not touch" note). `\n` and `\r\n`
  endings behave the same. A marker that is not at the start of the line (`echo '# BEGIN …'`,
  `echo # BEGIN …`) does not match.
- **`start_line`:** 1-based and **inclusive**; a value below 1 means from the first line; a value
  past the last line gives `-1`. Only the first match is returned; the next one is found by
  passing `found + 1`, and the `END` of a block is found the same way, with `begin + 1`.
- **`comment`:** the comment prefix, `#` (shell) by default, so the method is not tied to shell.
- **Implementation:** plain string operations on the stored lines, no regular expression: a
  `marker in line` pre-check skips most lines, then `lstrip`, `startswith(comment)`, `lstrip`,
  `startswith(marker)` and a check of the one character after the marker. That is the point of
  keeping the text as lines.
- It only reads the buffer. Everything that knows scenarios or tokens (finding a block, patching,
  what counts as installed) stays in module functions that take the buffer.
- It replaced the old text-based `_has_line(text, marker)` (removed); `get_installed_scenarios`
  detects blocks with it through `_has_block`.

### `replace`

`TextBuffer.replace(begin, end, text) -> Tuple[int, int]` replaces the **existing** lines
`begin..end` with `text` and returns the **new** `(begin, end)` of the replaced lines. All line
numbers are **1-based** and **inclusive**; `text` may have any number of lines. It only replaces:
adding lines at the end is `append`, and there is no insert in the middle. It is named `replace`
and not `patch` so that `patch_*` stays free for the scenario-level function that patches a
template into a hook.

- **Text ending:** a text that does not end with `\n` gets one appended, so the next line is never
  glued to it; a text that already ends with `\n` is kept as it is (no extra empty line); other
  line endings inside the text (`\r\n`) are kept. The text is split on `\n` only.
- **Empty text** removes the lines and returns the empty range `(begin, begin - 1)`. A text that
  is just `\n` is one empty line.
- **Return value:** `(begin, begin + new_line_count - 1)`; `begin` never changes, so the result
  can be passed to the next `replace` to replace the same lines again, and a replacement of a block found
  by `_find_block` gives the new block position.
- **Invalid range** (not `1 <= begin <= end <= len(lines)`, so an empty buffer, an empty range
  `end < begin`, and the append position `begin == len + 1` are all invalid) raises `ValueError`
  and changes nothing. `original` is never changed; `lines` is changed in place.
- It is the primitive that the scenario patch will use: replace the lines of the first block, or
  append the template when there is no block.

### `append`

`TextBuffer.append(text) -> Tuple[int, int]` appends `text` after the last line and returns the
1-based `(begin, end)` of the appended lines. It has its own implementation (`extend` of the new
lines, no range arithmetic) with the same text-ending rule as `replace`:

- a text that does not end with `\n` gets one (a text that does is kept as it is);
- when the last line has **no ending**, it gets one first, so the text starts on a new line;
- an **empty text changes nothing** (no ending is added to the last line) and returns the
  empty range `(len + 1, len)`;
- two appends give consecutive ranges, and the returned range can be passed to `replace` to
  replace the appended lines.

### Blocks: `_find_block` and `_has_block`

Two module-private functions take a `TextBuffer` and a **token** (not a `Scenario`: the mapping
from scenario to token is a separate, later concern):

- `_find_block(buf, token, start_line=1) -> Optional[Tuple[int, int]]` returns the 1-based `(begin, end)` line
  numbers of the **first** block, or `None`. `begin = buf.find_marker("BEGIN <token>")` and
  `end = buf.find_marker("END <token>", begin + 1)`, so **`begin < end` holds by construction**:
  an `END` before the `BEGIN` is skipped, a `BEGIN` without a later `END` (or an `END` without a
  `BEGIN`) is not a block, and further blocks of the token are ignored (no duplicate logic). The
  patch step needs the line numbers to replace the block, which is why this is the primitive.
  `start_line` (1-based, inclusive, below 1 means from the first line) is where the search for the
  `BEGIN` starts; the `END` is always searched after the `BEGIN`. So a caller finds the next block
  with `start_line = end + 1`, and a `start_line` inside a block (after its `BEGIN`) skips that
  block.
- `_has_block(buf, token) -> bool` is `_find_block(buf, token) is not None`.

Markers are matched by `find_marker`, so the rules above apply (comment line, token followed by
whitespace or the line end, `\n` and `\r\n` alike). A block of another token never pairs with
these markers.

`get_installed_scenarios` uses `_has_block`: the hook text is put into a `TextBuffer`, and a
scenario is installed when `_has_block(buf, token)` is true for its token.

### Patching a block: `_patch_block`

`_patch_block(buf, token, template) -> Tuple[int, int]` puts the block of a scenario template
into the buffer and returns the 1-based `(begin, end)` of the lines the template now occupies.
`template` is the **file name** of a template in the hook assets folder (for example
`pre-commit-annex.videos-curation.template`), read through `files("reprostim") / "assets" / "bids"
/ "annex_hooks"` (`_get_assets_hooks_dir()`, like `_get_assets_bids_dir()` in `bids/inject.py`).

- **Block found** (`_find_block(buf, token)`): its lines are replaced with the template
  (`TextBuffer.replace`). Only the first block is replaced, there is no duplicate logic.
- **No block:** the template is appended after the last line (`TextBuffer.append`; a last line
  without an ending gets one first).
- **Idempotent:** a second call with the same template returns the same range and leaves the
  text as it is, so the installer can call it again to update an outdated block.
- `token` must be the token of the template's own `BEGIN`/`END` lines; it is not checked.
- A `BEGIN` without a later `END` (a half block) is **not** a block (`_find_block` says `None`),
  so `_patch_block` appends a new block after it. The half block is left as it is, there is no
  error and no repair; the installer refuses it before patching, see
  [`validate_installed_hooks`](#validating-the-hook-validate_installed_hooks).
- An unknown template name raises `FileNotFoundError` and changes nothing. `original` is not
  changed.
- It is the building block of the installer: copy the default `pre-commit-annex` into a buffer
  when the file is missing, call it once per requested scenario, write the file when the text
  differs from `original`.

### Loading a hook: `load_hook`

`load_hook(dataset_home, hook) -> Optional[TextBuffer]` reads a hook file of the dataset
repository into a `TextBuffer`; `hook` is the hook file name (`pre-commit-annex`). It is the "find and read the
hook" part of `get_installed_scenarios`, in one place.

- The path is `get_git_hooks_path(dataset_home, hook)`, so subdirectories, linked worktrees and
  `core.hooksPath` work as described in [Hooks path](#hooks-path).
- **Never raises:** the result is **`None`** when the path cannot be resolved (a missing
  directory, a non-repository, no `git`) or the file cannot be read (it does not exist, it is a
  directory, a permission error; the reason is logged at debug level).
- **`None` is not an empty buffer:** an existing but **empty** hook file gives an empty
  `TextBuffer`, so a caller tells "no hook" (`None`: the installer starts from the default
  `pre-commit-annex`) from "a hook with no content". Since `TextBuffer` has no `exists` field,
  this is how a missing file is told apart. Callers must check for `None`.
- The file is read **losslessly**: `encoding="utf-8", errors="surrogateescape", newline=""`.
  Invalid UTF-8 bytes are kept (as surrogate escapes in the text, not as `U+FFFD`) and `\r\n`
  endings are not translated, so `save_hook` writes back exactly the bytes that were read.
- `get_installed_scenarios` calls `load_hook(dataset_home, "pre-commit-annex")`, returns an empty
  set for `None`, and otherwise checks the blocks with `_has_block`.

### Saving a hook: `save_hook`

`save_hook(dataset_home, hook, buf) -> str` stores the current text of a `TextBuffer` as a hook
file of the dataset repository and returns the hook path. It is the counterpart of `load_hook`.

- The path is `get_git_hooks_path(dataset_home, hook)` (subdirectories, linked worktrees and
  `core.hooksPath` work as for loading). When it cannot be resolved (a missing directory, a
  non-repository, no `git`) it raises **`ValueError`** and creates nothing: unlike loading,
  saving must not fail silently.
- **Missing hook:** it is created, with the hooks directory if that is missing too, and the mode
  is set to **`0755`** whatever the umask, so git runs it.
- **Existing hook:** its content is **replaced** with `buf.text` (the file is truncated, so a
  shorter text leaves nothing behind) and its **mode is not changed**; a hook that is not
  executable stays so.
- The text is written **as is**: UTF-8 with `errors="surrogateescape"` and no newline
  translation, so `\r\n` stays `\r\n` and a surrogate-escaped byte is written back as that byte.
- The buffer is **not changed**; in particular `original` is not set to the saved text.
- An `OSError` while writing (for example the hook path is a directory) propagates. The write is
  a plain open/write, not atomic: there is no temporary file.
- An empty buffer creates an empty file; the installer never saves one (it always has the
  default hook text plus a block).

**`load_hook` followed by `save_hook` is lossless:** `load_hook` reads with
`errors="surrogateescape"` and `newline=""` and `save_hook` writes the same way, so an unchanged
buffer gives back the same bytes (also with `\r\n` or mixed endings, invalid UTF-8, a BOM, no
final newline, an empty file), and an install changes only its own block and, when the last line
had no ending, that one ending. A first version read with `errors="replace"`, which turned
`\r\n` into `\n` and bad bytes into `U+FFFD`; that was fixed.

There is no `separator` field: each line keeps its own ending (`\n`, `\r\n` or none on a last
line), so joining the lines gives back the exact original text, mixed endings included, and
nothing has to be detected or normalized. Code that matches or inserts lines must allow for the
ending.

There is no `exists` field: a missing file and an empty one are both handled by starting from the
default `pre-commit-annex` (an empty file has no shebang), whether a file exists is asked from the
disk when needed (`os.path.exists`, `os.stat`), and a saved hook is never empty. For the same
reason there is no `path` field: messages that need the path (for example "incomplete block in
<path>") add it themselves.

Why a `dataclass` and not a pydantic model (like `ScanRecord`): nothing is validated or
serialized here, the structure is built only by our own functions, and a `dataclass` is plain
standard library with `==` and a readable `repr` for free.

Names considered: `HookFile` and `TextFile` tie the structure to a file, `TextDoc` clashes with
the documentation meaning of "doc", `TextBlock` clashes with the BEGIN/END "block", `TextLines`
says only how the text is stored; `TextBuffer` says it is editable text in memory with a record of
its original state.

---

## Detection API and `bids-inject` integration

Three small functions in `annex_hooks.py`, all **never raise** for a missing directory, a
non-repository or a missing `git`, and both only read: they never import git-annex or DataLad.

| Function | Returns | Meaning |
|---|---|---|
| `is_annex_dataset(dataset_home)` | `bool` | The dataset is a git repository with git-annex initialized |
| `get_git_hooks_path(git_home, hook_name=None)` | `Optional[str]` | Absolute path of the git hooks directory, or of the hook file `hook_name` inside it; `None` when it cannot be resolved (not a repository, missing directory, no `git`) |
| `get_installed_scenarios(dataset_home=None, text_buf=None)` | `Set[Scenario]` | Scenarios whose `BEGIN`/`END` marker lines are found in `<hooks dir>/pre-commit-annex`, empty when there is no hook file; an already loaded `text_buf` is used instead of reading the hook (`dataset_home` is then ignored) |

Naming: `get_*` is the lookup prefix used across the codebase (`check_*` suggests a boolean or a
status code); "installed" is the term of the command and of the scenarios it installs; the
result holds `Scenario` members, not strings.

### Hooks path

`get_git_hooks_path` is the one place that knows where hooks live; the installer, the detection
and the tests use it. It runs `git rev-parse --git-path hooks` in the dataset directory and joins
the result with the dataset directory (git prints it relative to its working directory), so it
returns an absolute path. `hook_name` is optional: not specified (or empty) gives the directory,
otherwise the directory joined with the name. Git resolves a subdirectory of the repository, a
linked worktree (shared hooks), a submodule (`.git` is a file) and `core.hooksPath`; the hook file
does not have to exist and nothing is created. Name: `path`, not `dir`, because it can return a file.

Detection rule of `is_annex_dataset`: a single call, `git config --local --get-regexp '^annex\.uuid'`
in the dataset directory, and the dataset is an annex dataset when its output contains
`annex.uuid` (`git annex init` writes that key). It runs only `git`, never `git-annex`. Outside a
git repository `--local` makes git fail with empty output, so no separate repository check is
needed. A subdirectory of an annex repository and a linked worktree count (the config is shared);
a plain git repository, a non-repository, a missing path, a file and a missing `git` give `False`
without an exception. The name `annex` (not `annexed`) follows git-annex vocabulary, where
"annexed" describes file content.

Detection rule of `get_installed_scenarios`:

- The hook path is `get_git_hooks_path(dataset_home, "pre-commit-annex")` (its parameter is called
  `git_home`, the root of any git repository, not necessarily a dataset), `None` gives an empty
  set. See [Hooks path](#hooks-path).
- A scenario is installed when the file has **both** a `# BEGIN <TOKEN>` and a `# END <TOKEN>`
  comment line (`REPROSTIM-VIDEOS-CURATION` for `videos-curation`), with the `END` **after** the
  `BEGIN` (`_find_block`). Markers are matched by `TextBuffer.find_marker`: the line is a comment,
  leading whitespace and spaces after `#` are allowed, the token must be followed by whitespace or
  the line end (so a longer token such as `…-CURATION-X`, or `…-CURATION.`, does not match), and a
  line that only mentions the token, has just one of the two markers, or has the `END` before
  the `BEGIN`, does not count. `\n` and `\r\n` endings and a missing final newline behave the same.
  A hand-made hook with just the two comment lines counts as installed.
- It does **not** check that the script exists or is up to date. The installer treats a scenario
  with a block as installed and skips the block (a differing block is replaced only with `--force`);
  the script is compared by text on every install, before that decision.
- If [Open Question #1](#open-questions--todos) shows that the hook is invoked from another file
  (for example `pre-commit`), the lookup must read the file the installer writes.

An empty set alone cannot tell "not an annex dataset, say nothing" from "annex dataset, hook
missing, warn", hence the separate `is_annex_dataset`.

`bids-inject` and `bids-qr-inject` share `bids/inject.py:do_main`, which calls the private
`_check_annex_hooks(ctx)` (today it checks only the `videos-curation` hook) right before `_do_inject_all` (**implemented**). It does:

```python
if ctx.dry_run: return
if not is_annex_dataset(d): return
if Scenario.VIDEOS_CURATION in get_installed_scenarios(d): return
warn(...)
```

- **Both commands warn**, because both write files the hook marks: media and `_scans.tsv` rows
  (`bids-inject`), `_events.tsv` and `_scans.tsv` columns (`bids-qr-inject`).
- **Silent** with `--dry-run` (nothing is written), for a git repository without git-annex, and
  outside a git repository. `--metadata-only` still warns (only `--dry-run` silences it).
- **Once per run**, through `logger.warning` and `ctx.out_func` as `WARNING: <message>`.
- **Message** (kept short on purpose): `dataset '<dir>' is a git-annex repository without the
  'videos-curation' hook: Run 'reprostim setup-annex-hooks -d <dir>' to create a hook`. It does
  not explain the consequence (files are not marked `sensitive-uncurated`) and does not mention
  the no-action hook alternative with the `# BEGIN/END REPROSTIM-VIDEOS-CURATION` lines, which
  still silences the warning (see [Hook file format](#hook-file-format-and-install-rules)).
- The check never changes the exit code (warning only, see
  [Open Question #3](#open-questions--todos)). `inject.py` imports only `Scenario`,
  `is_annex_dataset` and `get_installed_scenarios`, never git-annex or DataLad.
- The command named in the message, `setup-annex-hooks`, is implemented (see
  [The installer](#the-installer-do_main)); creating a no-action hook by hand also silences it.

---

## Testing

Tests create real temporary repos (`git init`, `git annex init`) and are skipped when `git` or
`git-annex` is not installed.

- Assets: all three packaged assets exist and are readable via `importlib.resources`; the two
  scripts pass `shellcheck` and the template passes `shellcheck -s sh` when it is available; the
  template contains the token and matching BEGIN/END lines.
- Template: composed with the default hook, exits `0` with the script present, missing, not
  executable and failing, also in a foreign hook with `set -e`.
- Install: fresh file (default + template), append to a foreign hook (bytes, CRLF and mode kept),
  idempotent re-run (bytes and mtime), an installed block kept without `--force` and replaced with
  it, a differing and an identical script, `--dry-run`, duplicates, `no-action` has no script,
  `install_scenario` with an `AhContext`, `AhContext` fields and validation, a write error raising
  `OSError`, subdirectory, `core.hooksPath`, non-repo, repo without annex; a real `git commit`
  marks a new video. Half block: `do_main` refuses it with nothing written (also with `--force`,
  in a dry run, and when a later scenario of the list is the bad one), a lone `END` or another
  scenario's `BEGIN` is not refused. `validate_installed_hooks` (every case writes the hook into a
  real repository, there is no buffer parameter): valid hooks, half block, full hook path in the
  message, only the scenarios of the context, every problem reported, repeated scenario, the hook
  read again on every call, no repository gives `[]`, nothing written. Script: an outdated or
  missing script is **kept** when the block is already there and refreshed or restored with
  `--force`; a differing script is replaced when the block is missing; the script is written
  before the hook; left alone in a dry run.
- CLI: choices equal `[s.value for s in Scenario]`.
- Hook behavior: new `.mkv` and `_scans.tsv` get the field; a plain-git file, a non-matching
  annexed file, a modified file and a file with an existing value do not; mixed commit with all
  of these; commit via `git annex add` + `git commit` and via `datalad save` when available.
- `is_annex_dataset`: git repo with annex, git repo without annex, plain directory, missing
  directory, no `git` on PATH.
- `get_git_hooks_path`: directory and hook file path (absolute, file not required to exist), empty
  `hook_name`, subdirectory, `core.hooksPath`, linked worktree, non-repository, missing directory,
  no `git` on PATH.
- `get_installed_scenarios`: empty (no hook file, other hook content, only BEGIN or only END,
  token outside the marker lines, a longer or different token, markers inside `echo`), packaged
  default hook plus template, hand-made hook with only the marker lines, foreign hook around the
  block, subdirectory, `core.hooksPath`, linked worktree, non-repository, missing directory, no
  `git` on PATH, hook path being a directory.
- `bids-inject` / `bids-qr-inject` (`tests/bids/test_inject_annex_hook_warning.py`, git only: a
  repo with a local `annex.uuid` counts as annex): one warning naming the `videos-curation` hook,
  the dataset and the `setup-annex-hooks -d <dataset>` command when there is no hook or a hook
  without both markers; none when the markers are present, with `--dry-run`, for a git repo
  without annex and outside a git repo; the exit code is unchanged.

---

## The installer: `do_main`

`do_main(dataset_home, scenarios, dry_run, force, verbose, out_func) -> int` is what
`reprostim setup-annex-hooks` runs. It returns `0` on success (also when everything is already
installed) and `1` when the dataset is not a git-annex dataset; the command passes the result to
`ctx.exit` as the other commands do.

**Context.** `AhContext` is a pydantic model (like `BiContext` of `bids-inject`) with the common
parameters of the run: `dataset_home` (default `.`), `scenarios` (a list of `Scenario`; values such
as `"videos-curation"` are converted, an unknown one is a validation error), `dry_run`, `force`,
`verbose` (all `False` by default) and `out_func` (any callable, `print` by default).
`do_main` keeps the same keyword parameters, which the command passes, builds an `AhContext` from
them and hands it to `install_scenario(ctx, scenario)`.

**Scenario registry.** `_SCENARIO_METADATA` maps a `Scenario` to a dict with the `token`, the
`template` file and the `script` file (or `None`): `videos-curation` has the token
`REPROSTIM-VIDEOS-CURATION`, its template and the script `reprostim-videos-curation`; `no-action`
has `REPROSTIM-NO-ACTION`, its template and no script. A new scenario is one more entry.
`get_installed_scenarios` still tests the two tokens with plain `if`s; moving it onto the registry
is a small cleanup that is left for later.

**Steps**
1. `is_annex_dataset` is false (not a repository, or no git-annex) → `ERROR: ... is not a
   git-annex dataset ...` through `out_func`, return `1`, nothing written.
2. **Validate the hook for all scenarios first.** `do_main` calls
   `validate_installed_hooks(ctx)` (see [below](#validating-the-hook-validate_installed_hooks)).
   When it returns problems, `do_main` logs each one with `logger.error` and prints it as an
   `ERROR: ...` line through `out_func`, and returns `1`. Nothing has been written at that point,
   not even for the scenarios before the bad one in the list. `--force` and `--dry-run` do not
   change it.
3. `install_scenario(ctx, scenario)` runs for each scenario of the list, in order:
   1. `load_hook(dataset_home, "pre-commit-annex")`; when the hook is missing (`None`) the buffer
      starts from the packaged default hook. There is **no validation here**: called on its own on
      a hook with a half block, it appends a second block (`validate_installed_hooks` is called
      only by `do_main`).
   2. `get_installed_scenarios(dataset_home, text_buf=buffer)`: when the scenario is already
      there and `--force` is not given, the scenario is **skipped** (logged at debug level): the
      block is not compared with the template, so an outdated block stays, and **the script is
      not looked at**, so an outdated or missing script stays too.
   3. Unless `--dry-run`: the **script** is copied (see below), **before** the hook is written.
   4. `_patch_block` puts the template into the buffer: appended when there is no block, replaced
      when there is one (reached only with `--force`). The rest of the hook is not touched.
   5. Unless `--dry-run`: `save_hook` writes the hook (a new hook gets `0755`, an existing one
      keeps its mode).
4. `do_main` returns `0`.

### Validating the hook: `validate_installed_hooks`

`validate_installed_hooks(ctx) -> List[str]` checks the installed `pre-commit-annex` hook for the
scenarios of `ctx.scenarios` **before anything is written** and returns the problems, one message
per problem, an **empty list** when the hook is valid.

- It reads the hook itself with `load_hook(ctx.dataset_home, "pre-commit-annex")` on every call;
  there is no buffer parameter. A hook that cannot be loaded (missing, or no repository) has
  nothing to validate and gives `[]`.
- It only reads: it never writes.
- A repeated scenario is checked once. The messages come in the order of the scenarios.
- **Half block check (the only check now).** A `# BEGIN <token>` line of the scenario with no
  `# END <token>` after it: `<hook path> has '# BEGIN <token>' without a following '# END
  <token>', fix or remove it by hand`. The hook path is the full path from `get_git_hooks_path`
  (there is no fallback to the plain name). Reason: patching would append a new block,
  `_find_block` would pair the orphan `BEGIN` with the new `END`, and a later `--force` would
  replace that span and delete the foreign lines between them. A lone `END`, a block that is
  complete, and a `BEGIN` of another scenario that is not in the context are not half blocks.
- It is the place for more checks (both scenarios in one run, `no-action` over `videos-curation`)
  if they are brought back, see "Not implemented" below.

**Script.** `_copy_script(dataset_home, script)` copies `reprostim-videos-curation` to the hooks
directory when it is missing or its text differs from the packaged one; an identical script is not
touched. It runs when `install_scenario` gets past the "already installed" skip (the block is
missing, or `--force`), before the hook is written, so an outdated or missing script is **not**
repaired by a plain re-run. A write sets mode `0755` and creates the hooks directory if needed.
The script is a managed file: a local edit is overwritten when it is copied. The `# reprostim-hook-version: N` line in it is a
comment for people and is never read.

**Options.** `--dry-run` runs the same steps but writes nothing, not even the hooks directory.
`--force` makes an installed scenario be patched again, so an outdated block is replaced with the
packaged template and the script is copied again if it differs. `--verbose` has no effect on the output yet. The hooks directory comes from
`get_git_hooks_path` (worktrees, submodules, `core.hooksPath`).

**Output.** The installer prints nothing on success or in a dry run: its progress goes to the
logger at debug level. `out_func` is used only for `ERROR` lines: the non-annex error of step 1 and
the validation problems of step 2. A validation problem is also logged with `logger.error`, so on
the console the CLI shows it twice: once as a log line with a timestamp and `[ERROR]`, once as
`ERROR: ...`.

**Errors.** An `OSError` while writing (for example a directory where the hook should be)
propagates from `do_main`; there is no `ERROR:` line and no exit code for it.

**Not implemented (decision pending).** The first installer design had these, they are not in the
current code:
- the other checks before a write: `videos-curation` and `no-action` in one run rejected, and
  `no-action` into a hook with the `videos-curation` block refused unless `--force` (only the half
  block check exists);
- `videos-curation` over a `no-action` block replacing it;
- messages through `out_func` (`installed`, `updated`, `already installed`, `would be ...`, the
  `no-action` NOTE that new files will NOT be marked, `--verbose` details);
- an `ERROR:` line and exit code `1` for a write error (only the half block and the non-annex
  errors have one);
- replacing an outdated block without `--force`;
- repairing an outdated or missing script when the block is already there (needs `--force` now);
- validation inside `install_scenario` (it is done by `do_main` only);
- deduplicating the scenario list (a repeated scenario is skipped on its second pass only because
  the first pass has written the block; in a dry run it is handled twice).

**`pre-commit-annex` is run by git-annex.** An end-to-end test installs the hook into a real
git-annex repository, runs `git annex add` and `git commit` and checks that the new video is
marked and a non-matching file is not. So the installer writes only `pre-commit-annex`, not
`pre-commit` (Open Question #1 for plain `git commit` is answered; `datalad save` / `datalad run`
are still to be checked).

---

## Open Questions / TODOs

1. **Hook name and invocation.** *Answered for `git commit`:* git-annex's own `pre-commit` hook
   runs `pre-commit-annex`, an end-to-end test with a real annex repository shows the installed
   hook marks the new video, so the installer writes only `pre-commit-annex`. Still to confirm
   under `datalad save` / `datalad run`.
2. **Metadata timing.** *Partly answered:* `git annex metadata` works inside a `pre-commit` hook
   for staged, not yet committed files (locked and unlocked), verified with git-annex
   10.20261113 and a real `git commit`. Still to confirm under `datalad save` / `datalad run`.
3. **Check strictness.** `bids-inject` warns only. The `no-action` scenario is the per-clone way to
   silence it; decide whether to also add a per-run option or config key, or an opt-in strict
   failure.
4. **Matched files.** Default video extension `.mkv` only (what ReproStim produces), or also
   `.mp4`, `.mov`, `.avi`; whether it should be configurable. Whether `*_events.tsv` (QR events
   written by `bids-qr-inject`) is marked together with videos and `_scans.tsv`, as the module
   docstring says (the issue lists only videos and `_scans.tsv`).
5. **Existing hook content.** The spec proposes merging via a delimited block. The alternative
   is to refuse unless `--force`.
6. **Subdatasets.** Hooks are per repository. Proposed: document that the command must be run in
   each subdataset, no recursion.
7. **Locked vs unlocked, adjusted branches.** Verify the "annexed" detection for unlocked files
   and adjusted-branch repos.
