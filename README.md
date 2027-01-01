# mygit

A lazygit-like terminal UI for git, built with [Textual](https://textual.textualize.io/).

![mygit main window: Files, Branches, Commits and Diff panels](assets/screenshot.png)

## Run

```sh
uv run mygit [path-to-repo]     # defaults to the current directory
```

### Run `mygit` from any folder

To get a `mygit` command that works from any directory and always runs the
latest code in your clone (edits take effect on the next run, no reinstall),
install it as an editable uv tool:

```sh
git clone <this-repo-url> mygit
cd mygit
uv tool install --editable .
export PATH="$HOME/.local/bin:$PATH"   # uv installs the `mygit` binary here
```

Now `mygit` from any folder runs the code in `~/mygit` (or wherever you
cloned it).

Run the tests with `uv run pytest`.

## Layout

```
┌ Files ────────┬ ┌ Diff ────────────────┐
│  Branches     │ │                      │
│  Commits      │ ├ Log ─────────────────┤
└───────────────┴─┴──────────────────────┘
```

## Keybindings

| Key | Where | Action |
| --- | --- | --- |
| `1` `2` `3` `4` | global | focus Files / Branches / Commits / Diff (shown in panel titles) |
| `j` / `k` / arrows | lists | move selection down / up (in Diff: scroll) |
| `PgUp` / `PgDn`, `Ctrl+B` / `Ctrl+F` | any panel | page up / down in the focused panel (lists, Diff, Graph, fullscreen diff) |
| `tab` | global | cycle panels |
| `r` / `R` | global | refresh (also on window focus, if the terminal reports it) |
| `?` | global | help |
| `q` | global | quit |
| `space` | Files | stage / unstage file (stages conflicts as resolved); selection then advances to the next file below needing the same operation, so repeated `space` sweeps the list |
| `a` / `u` | Files | stage all / unstage all |
| `c` | Files | commit; if nothing is staged, offer to stage all when dirty or report a clean working tree |
| `enter` | Files | diff file vs HEAD |
| `enter` / double-click | Branches | switch to branch (a single click only selects it, like the arrow keys) |
| `n` | Branches | create branch (start point prefilled with selected branch; switches to it unless `switch_on_create=false`) |
| `m` | Branches | merge selected branch into current branch |
| `M` | Branches | merge selected branch into the default branch (switches to default first, then offers to delete the merged branch) |
| arrows / `j` `k` / `enter` | Branches | move the selected branch (Diff panel follows: selected vs default branch, blank if default) |
| `d` | Branches | delete selected branch (`git branch -d`; fails if unmerged) |
| `D` | Branches | force delete selected branch (`git branch -D`, asks `y/N` first) |
| `g` | Branches | diff current branch vs default branch |
| `S` | Branches | set selected branch as the user-level default branch |
| `A` | Branches | abort an in-progress merge |
| `p` / `P` | Branches | pull / push the **active** branch from/to the default remote (confirmation dialog if another branch is selected; failures shown in a dialog) |
| `d` | Commits / Files | diff selected commit/file vs HEAD |
| `3` pressed again while in Commits | Commits | toggle between the commit list and a `git log --graph` style Graph view |
| — | Commits / Graph | both follow the branch selected in the Branches panel (title shows `@ branch` when not the current branch, plus `(vs <upstream>)` when highlighting compares against the upstream; HEAD before any branch selection) |
| arrows / `j` `k` / `enter` | Commits | move the selected commit (Diff panel follows with the commit's diff) |
| `y` | Commits | yank (copy) the selected commit id to the clipboard |
| `j` / `k` / arrows | Diff | scroll (PgUp/PgDn/Ctrl+B/Ctrl+F page) |

The Commits panel doubles as a `git log --graph` style view — press `3` again while it is focused:

![mygit Graph view: commit history of main with merge structure](assets/screenshot-graph.png)

## Branch status (read-only CLI)

`mygit --branch-status [path]` prints a compact git branch status for the
repository at `path` (default: current directory) and exits without launching
the TUI. It is strictly read-only — no fetch, pull, push, or any network
access — and resolves the repository even when invoked from a subdirectory.
When `path` is not inside a git repository, it prints nothing and exits 0.

The first line is a compact summary suitable for inline display; remaining
lines are detail:

- **Upstream configured:** `<branch> ↑N` where N is the count of unpushed
  commits (omitted when 0), followed by `Unpushed vs <upstream> (N):` and one
  `<short-sha> <subject>` line per commit (capped at 20, with a
  `… and M more` note when truncated). When up to date: just `<branch>` and
  `Up to date with <upstream>.`
- **No upstream:** falls back to the default branch — `<branch> +N vs
  <default_branch>` with `Ahead of <default_branch> by N commits (no upstream
  configured):` and the same commit list. When the default branch ref does
  not resolve anywhere, just `<branch>` is printed.
- **Detached HEAD:** `detached@<short>` with a note about the detached state.

```sh
uv run mygit --branch-status           # status of the current directory's repo
uv run mygit --branch-status /path/to/repo
```

## Default branch

Like GitHub's default branch, mygit keeps a **user-level** default branch,
stored in `~/.config/mygit/config.json` (override the file with the
`MYGIT_CONFIG` env var or the directory with `MYGIT_CONFIG_DIR`).
It defaults to `main`, is marked `[default]` in the Branches panel, shown in
the header, and used by the `g` diff action.

Set it from the UI with `D` on a branch, or from the shell:

```sh
uv run mygit --set-default-branch main
```

## Commit highlights

In the Commits list, commits that are not on the comparison base are
highlighted with `unique_commit_color`. The base is the shown branch's
**upstream** (its configured remote-tracking branch, e.g. `origin/feature`)
when that ref exists locally — so the highlight shows **unpushed commits** —
and the default branch otherwise. Viewing the default branch itself
highlights nothing, unless it has an upstream, in which case its unpushed
commits are highlighted. When the upstream is the base, the panel title shows
it as `(vs <ref>)`; the default-branch fallback keeps the classic title.
Note the `↑n`/`↓n` markers in the Branches panel still compare against the
same-named branch on the default remote (see *Remotes* below), so the two
can occasionally disagree.

## Diff colors

Diffs are colored with the active Textual theme's colors, so they match the
rest of the UI. Two rendering pipelines are available, selectable at the
**user level** (deliberately not settable per project, since colors are a
per-machine preference):

```sh
uv run mygit --set-diff-colors git      # or: theme
```

This writes `"diff_colors": "git"` to `~/.config/mygit/config.json`:

- `theme` (default): the diff text is highlighted with a syntax theme built
  from the Textual theme's colors (additions in `$success`, deletions in
  `$error`, file/hunk headers in `$primary`/`$accent`).
- `git`: git itself emits the ANSI colors (`-c color.ui=always`), with its
  `color.diff.*` slots overridden to the same theme colors via `-c`.

Other UI colors (log messages, file-status icons, the unique-commit highlight)
also use semantic tokens resolved against the Textual theme; the
`unique_commit_color` setting accepts a semantic token (`success`, `error`,
`warning`, `accent`, `primary`) or any Rich color name/hex value.

Switching the theme at runtime (command palette, Ctrl+P → Theme) re-renders
everything whose colors were resolved from the old theme — diffs, file icons,
commit highlights, the log panel, and any open modal diff or help screen —
while preserving list selections and scroll positions.

## Theme

The startup theme can be persisted at either config level (project wins over
user, like other keys):

```sh
uv run mygit --set-theme nord        # user level: ~/.config/mygit/config.json
```

```toml
# mygit.toml (project level)
theme = "nord"
```

Or from within the app: change the theme live (Ctrl+P → Theme), then quit —
mygit prompts whether to save the new theme to the user config, to the
project `mygit.toml` (created if missing, updated in place otherwise), or not
at all. Quitting without an in-session theme change exits silently, and
switching back to the startup theme before quitting prompts nothing.

If the current project has its own `theme` in `mygit.toml`, that override
would mask a user-level save in this repo — so the prompt's user-level option
says so explicitly, and choosing it removes the project's `theme` line (other
keys in `mygit.toml` are preserved; the file is deleted if nothing remains).
Other projects with their own `theme` key still override the user-level
setting in their folders.

Unknown theme names are ignored with a warning in the log panel. Without any
configured theme, Textual's default applies (`textual-dark`, or the
`TEXTUAL_THEME` environment variable if set).

## Window title

mygit sets the terminal window/tab title via the OSC 0 escape sequence
(respected by kitty, alacritty, wezterm, iTerm2, and most other modern
terminals). The title is a **user-level** preference (`title` in
`~/.config/mygit/config.json`, default `"mygit"`); `{folder}` in the string
is replaced with the repository folder name (basename of the repository root):

```sh
uv run mygit --set-title 'mygit: {folder}'
```

## File status icons

The Files panel prefixes each file with a single status glyph instead of the
raw two-letter porcelain code, colored by state:

| Status | `nerd` (default) | `ascii` | Color |
| --- | --- | --- | --- |
| modified, staged | ● | `M` | green |
| modified, unstaged | ○ | `m` | yellow |
| added | ✚ | `A` | green |
| untracked | ? | `?` | blue |
| deleted | ✖ | `D` / `d` | green / red |
| renamed | ⇄ | `R` | green |
| conflict | nf-fa-warning glyph | `!` | bold red |

`nerd` uses Nerd Font glyphs and requires a Nerd Font in the terminal. The
mode is a **user-level** preference (`file_icons` in
`~/.config/mygit/config.json`, default `"nerd"`):

```sh
uv run mygit --set-file-icons ascii     # or: nerd, off
```

Files are sorted by path only, not by status, so staging or unstaging a file
never moves its row — only its glyph and color change. Staging keeps the
selection on the same file and then advances to the next file below that needs
the same operation, making repeated `space` presses sweep through the list.

## Merge behavior

Like lazygit's no-fast-forward setting, mygit can always create a real **merge
commit** (a commit with two parents) instead of fast-forwarding:

```sh
uv run mygit --set-merge-no-ff true     # writes "merge_no_ff": true to the user config
```

This can also be set per project via `merge_no_ff = true` in `mygit.toml`.

## Creating branches

`n` in the Branches panel prefills the start point with the currently selected
branch. By default mygit then switches to the new branch (the `git switch -c`
pattern). To create without switching:

```sh
uv run mygit --set-switch-on-create false   # user-level config only
```

## Remotes: fetch, ahead/behind, push/pull

The **default remote** (`default_remote`, default `"origin"`) is used for
fetch/push/pull and the `↑n`/`↓n` ahead/behind markers shown next to branches
that exist on that remote. Precedence: project `mygit.toml` > user config >
`"origin"`. Set user-level with:

```sh
uv run mygit --set-default-remote upstream
```

mygit fetches the default remote **on startup**, **every `fetch_interval`
seconds** (default 180, VSCode's `git.autofetchPeriod` default; `0` disables;
set via `mygit --set-fetch-interval N` or `fetch_interval` in config), and on
**manual refresh (`r` / `R`)** — only if the remote exists in the repo. On terminals
with focus reporting, periodic fetches are paused while the app is unfocused
and resume (with one catch-up fetch) when it regains focus; regaining focus
also **refreshes the UI** (Files, Branches, Commits, Diff) to pick up changes
made outside mygit. It does not
fetch after branch switches, merges, etc. `p` pulls and
`P` pushes the **active** branch; if a different branch is selected, a
confirmation dialog explains this first. Push/pull failures (e.g. merge
conflicts, rejected pushes) are shown in a dialog — resolve them with git
outside mygit, then `r` to refresh.

## Project configuration

A project can override the user-level config with a `mygit.toml` file in the
repository root (detected via `git rev-parse --show-toplevel`, so it works from
subdirectories too):

```toml
# which panel is focused on startup and bound to the "1" key
# (one of: files, branches, commits, diff — default "files")
first_panel = "branches"

# can also override the default branch per project
default_branch = "develop"

# and the startup theme (overrides the user-level theme for this project)
theme = "nord"
```

With `first_panel = "branches"`, the panel order becomes Branches, Files,
Commits, Diff: Branches is shown first in the UI, is focused on startup, the
titles show `[1] Branches`, `[2] Files`, ... and the `1`–`4` keys follow that
order for this project only. Additionally, when Branches is first and the
current branch is not the default branch, the Diff panel starts on the
current-vs-default branch diff (the same view as `g`) instead of the latest
commit diff; focusing the Commits panel switches back to commit diffs.

## Merging and conflicts

`m` on a branch runs `git merge --no-edit`. On conflict, conflicted files show
as `UU` in the Files panel; stage them with `space`, commit with `c`, or abort
the merge with `A` in the Branches panel.

## Project layout

```
src/mygit/
├── cli.py      # entry point (uv run mygit)
├── app.py      # Textual UI
├── git.py      # git CLI backend
└── config.py   # user-level config (default branch)
tests/          # pytest suite (backend + headless UI via Textual Pilot)
```
