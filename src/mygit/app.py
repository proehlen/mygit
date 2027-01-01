"""The mygit Textual application."""

from __future__ import annotations

from textual import events, on, work
from textual.timer import Timer
from textual.worker import Worker, WorkerState
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Center, Horizontal, ScrollableContainer, Vertical, VerticalScroll
from textual.css.query import NoMatches
from textual.screen import ModalScreen
from textual.theme import Theme
from textual.widget import Widget
from textual.widgets import Button, Footer, Header, Input, Label, ListItem, ListView, RichLog, Static
import os
import re

from pygments.token import Token
from rich.ansi import AnsiDecoder
from rich.style import Style
from rich.syntax import ANSISyntaxTheme, Syntax
from rich.table import Table
from rich.text import Text

from .config import (
    clear_project_theme,
    load_effective_config,
    load_project_config,
    project_config_path,
    set_default_branch,
    set_project_default_branch,
    set_project_theme,
    set_theme,
)
from .git import Branch, Commit, FileStatus, GitError, GitRepo

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")

# Semantic color tokens accepted in Rich style strings throughout the app,
# mapped to Textual theme variable names. _resolve_style() turns them into
# hex colors from the active theme; any other token (bold, dim, a literal
# Rich color like "green" or "#ff0000") passes through unchanged.
_THEME_STYLE_TOKENS = {
    "success": "success",
    "error": "error",
    "warning": "warning",
    "accent": "accent",
    "primary": "primary",
}

HELP_SECTIONS: list[tuple[str, list[tuple[str, str]]]] = [
    ("Global", [
        ("1..4", "focus panels in order (numbers in panel titles; the first three panels can be reordered per project with first_panel in mygit.toml)"),
        ("j / k", "move down / up in lists (arrow keys work too); scroll in Diff/Graph"),
        ("pgup/pgdn, ctrl+b/ctrl+f", "page up / down in the focused panel (lists, Diff, Graph, fullscreen diff)"),
        ("tab", "cycle panels"),
        ("r / R", "refresh (also on window focus, on terminals that report focus)"),
        ("?", "this help"),
        ("q", "quit"),
        ("ctrl+z", "suspend mygit to the background (fg to resume)"),
    ]),
    ("[1] Files panel", [
        ("arrows/j/k", "move the selected file (Diff panel follows: file vs HEAD)"),
        ("space", "stage / unstage selected file (stages conflicts as resolved); the selection then advances to the next file below that needs the same operation, so repeated space sweeps the list"),
        ("a / u", "stage all / unstage all"),
        ("c", "commit (offers to stage all if dirty; reports a clean working tree)"),
        ("enter", "diff file against HEAD"),
    ]),
    ("[2] Branches panel", [
        ("enter / double-click", "switch to selected branch (a single click only selects it)"),
        ("n", "create new branch (start point prefilled with the selected branch; switches to it unless switch_on_create=false)"),
        ("m", "merge selected branch into the current branch (--no-ff if merge_no_ff is set)"),
        ("M", "merge selected branch into the default branch (switches to default first, then offers to delete the merged branch)"),
        ("d", "delete selected branch (git branch -d; fails if unmerged)"),
        ("D", "force delete selected branch (git branch -D; asks y/N first)"),
        ("arrows/j/k", "move the selected branch (Diff panel follows: selected vs default branch)"),
        ("g", "diff current branch vs default branch (opens fullscreen, Diff panel stays unchanged)"),
        ("S", "set selected branch as the user-level default branch"),
        ("A", "abort an in-progress merge"),
        ("p", "pull the ACTIVE branch from the default remote (asks first if another branch is selected)"),
        ("P", "push the ACTIVE branch to the default remote (asks first if another branch is selected); errors shown in a dialog"),
    ]),
    ("[3] Commits panel", [
        ("3 again", "while in this section: toggle Commits list / Graph view (the section follows the branch selected in Branches, shown as '@ ref' in the title)"),
        ("highlight", "commits not on the shown branch's upstream (unpushed; title shows '(vs ...')), or not in the default branch when the branch has no upstream"),
        ("arrows/j/k/enter", "move the selected commit (Diff panel follows with the commit's diff)"),
        ("d", "diff selected commit vs current branch (opens fullscreen, Diff panel stays unchanged)"),
        ("y", "yank (copy) the selected commit id to the clipboard"),
    ]),
    ("[4] Diff panel", [
        ("arrows/j/k", "scroll"),
        ("{ / }", "jump to previous / next file in a multi-file diff"),
        ("mouse", "in a multi-file diff, click prev/next in the toolbar below the panel to jump between files (focuses the diff)"),
    ]),
    ("Note", [
        ("", "the diff panel always shows the selection of the last active panel among Files/Branches/Commits (activating a panel shows its current selection); blank when that panel has nothing to show (e.g. a clean working tree in Files)"),
        ("", "the diff view scrolls back to the top only when its content actually changes"),
    ]),
]


def build_help_table(key_style: str = "bold cyan") -> Table:
    table = Table(box=None, pad_edge=False, expand=False, show_header=True, header_style="bold")
    table.add_column("Key", style=key_style, no_wrap=True)
    table.add_column("Action")
    for i, (section, rows) in enumerate(HELP_SECTIONS):
        if i > 0:
            table.add_row("", "")  # blank line before each section label
        table.add_row(f"[bold]{section}[/bold]", "")
        for key, desc in rows:
            table.add_row(key, desc)
    return table


class _SelectionList(ListView):
    """Base for the three diff-selection panels.

    Activating the panel (focus) makes it the active diff-selection panel and
    re-runs the app's single diff routine, so the Diff panel always shows this
    panel's current selection.
    """

    panel_id: str = ""

    def _on_focus(self, event: events.Focus) -> None:
        app = self.app
        if isinstance(app, MygitApp):
            app._active_selection_panel = self.panel_id
            app.update_diff()


class FilesList(_SelectionList):
    panel_id = "files"


class CommitsList(_SelectionList):
    panel_id = "commits"


class BranchesList(_SelectionList):
    panel_id = "branches"


class BranchLabel(Label):
    """Branch row label; text selection disabled so the double-click that
    switches branches is never interpreted as a text selection."""

    ALLOW_SELECT = False


class BranchItem(ListItem):
    """A row in the Branches panel.

    A single click only moves the highlight (like the arrow keys); a
    double-click selects the row, which switches to that branch. Enter
    keeps working as before.
    """

    def on_click(self, event: events.Click) -> None:
        if event.chain >= 2:
            # double-click: let the default flow run (ListItem._on_click posts
            # _ChildClicked, ListView turns that into ListView.Selected, and
            # the app switches to the branch)
            return
        # Single click: suppress ListItem's default click handling, which
        # would select the row and switch branches. Handlers are dispatched
        # most-derived class first, so prevent_default() here keeps
        # ListItem._on_click from running for this event; move the highlight
        # instead, exactly like the arrow keys do.
        event.prevent_default()
        list_view = self.parent
        if isinstance(list_view, ListView):
            list_view.focus()
            list_view.index = list(list_view.children).index(self)


class Panel(Vertical):
    """A bordered container with a title, wrapping a single content widget."""

    def __init__(self, title: str, child: Widget, panel_id: str):
        super().__init__(child, id=panel_id, classes="panel")
        self.border_title = title


_DIFF_HEADER_RE = re.compile(r'^diff --git ("(?:[^"\\]|\\.)*"|\S+) ("(?:[^"\\]|\\.)*"|\S+)$')

# git C-style path quoting escapes (quote.c): simple escapes plus octal bytes
_GIT_PATH_ESCAPES = {
    "a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92,
}


def _unquote_git_path(path: str) -> str:
    """Decode a git C-style quoted path (core.quotePath) back to text."""
    if len(path) < 2 or not (path.startswith('"') and path.endswith('"')):
        return path
    body = path[1:-1]
    out = bytearray()
    i = 0
    while i < len(body):
        c = body[i]
        if c == "\\" and i + 1 < len(body):
            nxt = body[i + 1]
            if nxt in _GIT_PATH_ESCAPES:
                out.append(_GIT_PATH_ESCAPES[nxt])
                i += 2
                continue
            if nxt in "01234567":
                j = i + 1
                while j < min(i + 4, len(body)) and body[j] in "01234567":
                    j += 1
                out.append(int(body[i + 1 : j], 8) & 0xFF)
                i = j
                continue
        out.extend(c.encode("utf-8"))
        i += 1
    return out.decode("utf-8", errors="replace")


def _diff_header_path(text: str) -> str:
    """Extract the file path from a "diff --git a/x b/y" header line (the b/ side)."""
    match = _DIFF_HEADER_RE.match(text)
    if match:
        path = _unquote_git_path(match.group(2))
        return path[2:] if path.startswith("b/") else path
    # git only C-quotes paths with special characters; spaces stay unquoted.
    # For the common same-path case the header is exactly "a/<path> b/<path>",
    # so the path sits in the middle; otherwise (rename) take the b/ side.
    prefix = "diff --git a/"
    if text.startswith(prefix):
        rest = text[len(prefix):]
        if len(rest) >= 3 and (len(rest) - 3) % 2 == 0:
            half = (len(rest) - 3) // 2
            if rest[half : half + 3] == " b/" and rest[:half] == rest[half + 3 :]:
                return rest[:half]
        index = rest.rfind(" b/")
        if index != -1:
            return rest[index + 3 :]
    return text


class DiffLog(RichLog):
    """RichLog for the diff panel; reports scrolls and deferred renders so the
    app can update the file indicator in the toolbar below the panel."""

    def on_resize(self, event: events.Resize) -> None:
        super().on_resize(event)
        # RichLog defers writes until its size is first known. Now that those
        # writes have been rendered, their file headers can be indexed.
        app = self.app
        if isinstance(app, MygitApp) and app._last_diff_text is not None:
            app._update_diff_file_sections(self, app._last_diff_text)

    def watch_scroll_y(self, old_value: float, new_value: float) -> None:
        super().watch_scroll_y(old_value, new_value)
        app = self.app
        if isinstance(app, MygitApp):
            app._update_diff_file_toolbar()


class ToolbarLabel(Static):
    """Label in the diff toolbar; text selection disabled so mouse clicks
    and double-clicks on the toolbar are never interpreted as selections."""

    ALLOW_SELECT = False


class LinkButton(ToolbarLabel, can_focus=False):
    """Clickable text that runs an app action; mouse-only, not keyboard-focusable."""

    def __init__(self, label: str, action: str, **kwargs):
        super().__init__(label, classes="linkbutton", **kwargs)
        self._action = action

    def on_click(self, event: events.Click) -> None:
        getattr(self.app, self._action)()
        # jump + focus, so keyboard scrolling ({, }, j/k) works right after
        diff = self.app.query_one("#diff", DiffLog)
        if diff.can_focus:
            diff.focus()


class TextPrompt(ModalScreen[str | None]):
    """Modal with a single text input; dismissed with the value, or None on Esc."""

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, prompt: str, default: str = ""):
        super().__init__()
        self._prompt = prompt
        self._default = default

    def compose(self) -> ComposeResult:
        with Vertical(id="prompt-box"):
            yield Label(
                f"{self._prompt}\n\n[enter] submit   [esc] cancel",
                id="prompt-label",
                markup=False,
            )
            yield Input(value=self._default, id="prompt-input")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#prompt-input", Input).focus()

    @on(Input.Submitted)
    def _submit(self, event: Input.Submitted) -> None:
        self.dismiss(event.value)

    def action_cancel(self) -> None:
        self.dismiss(None)


class HelpScreen(ModalScreen[None]):
    BINDINGS = [
        Binding("escape", "close", show=False),
        Binding("q", "close", show=False),
        Binding("?", "close", show=False),
        Binding("enter", "close", show=False),
        # app-level j/k and ctrl+f/ctrl+b never fire while a modal is open
        # (Textual truncates the binding chain at the last modal screen),
        # so bind them here; arrows and pgup/pgdn work natively on the
        # focused VerticalScroll
        Binding("j", "scroll_down", show=False),
        Binding("k", "scroll_up", show=False),
        Binding("ctrl+f", "scroll_page_down", show=False),
        Binding("ctrl+b", "scroll_page_up", show=False),
    ]

    def __init__(self, key_style: str = "bold primary") -> None:
        super().__init__()
        # semantic style for the Key column, resolved against the app theme
        self._key_style = key_style

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="help-scroll"):
            yield Static(id="help-box")

    def on_mount(self) -> None:
        self._refresh_table()
        self.query_one("#help-scroll", VerticalScroll).focus()
        app = self.app
        if isinstance(app, MygitApp):
            app.theme_changed_signal.subscribe(self, self._on_theme_changed)

    def _refresh_table(self) -> None:
        app = self.app
        style = (
            app._resolve_style(self._key_style)
            if isinstance(app, MygitApp)
            else self._key_style
        )
        self.query_one("#help-box", Static).update(build_help_table(style))

    def _on_theme_changed(self, theme: Theme) -> None:
        self._refresh_table()

    def action_close(self) -> None:
        self.dismiss()

    def action_scroll_down(self) -> None:
        self.query_one("#help-scroll", VerticalScroll).scroll_down(animate=False)

    def action_scroll_up(self) -> None:
        self.query_one("#help-scroll", VerticalScroll).scroll_up(animate=False)

    def action_scroll_page_down(self) -> None:
        self.query_one("#help-scroll", VerticalScroll).scroll_page_down(animate=False)

    def action_scroll_page_up(self) -> None:
        self.query_one("#help-scroll", VerticalScroll).scroll_page_up(animate=False)


class InfoScreen(ModalScreen[None]):
    """Scrollable message dialog (e.g. push/pull errors); q/esc/enter close."""

    BINDINGS = [
        Binding("q", "close", show=False),
        Binding("escape", "close", show=False),
        Binding("enter", "close", show=False),
    ]

    def __init__(self, title: str, text: str):
        super().__init__()
        self._title = title
        self._text = text

    def compose(self) -> ComposeResult:
        with Vertical(id="info-box"):
            yield Label(self._title, id="info-title", markup=False)
            yield RichLog(id="info-text", wrap=True, auto_scroll=False, max_lines=1000)

    def on_mount(self) -> None:
        log = self.query_one("#info-text", RichLog)
        for line in self._text.splitlines() or [""]:
            log.write(Text(line))
        log.scroll_home(animate=False)

    def action_close(self) -> None:
        self.dismiss()


class MessageScreen(ModalScreen[None]):
    """Message dialog with a single OK button."""

    BINDINGS = [Binding("escape", "close", show=False)]

    def __init__(self, message: str):
        super().__init__()
        self._message = message

    def compose(self) -> ComposeResult:
        with Vertical(id="message-box"):
            yield Label(self._message, id="message-label", markup=False)
            with Center(id="message-button"):
                yield Button("OK", id="message-ok")

    def on_mount(self) -> None:
        self.query_one("#message-ok", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss()

    def action_close(self) -> None:
        self.dismiss()


class ConfirmScreen(ModalScreen[bool]):
    """Yes/No confirmation modal; y/enter confirm, n/escape cancel."""

    BINDINGS = [
        Binding("y", "yes", "Yes"),
        Binding("enter", "yes", show=False),
        Binding("n", "no", "No"),
        Binding("escape", "no", show=False),
    ]

    def __init__(self, prompt: str, title: str | None = None):
        super().__init__()
        self._prompt = prompt
        self._title = title

    def compose(self) -> ComposeResult:
        with Vertical(id="confirm-box"):
            if self._title is not None:
                yield Label(self._title, id="confirm-title", markup=False)
            yield Label(
                f"{self._prompt}\n\n[y]es   [n]o / [esc] cancel",
                id="confirm-label",
                markup=False,
            )
        yield Footer()

    def action_yes(self) -> None:
        self.dismiss(True)

    def action_no(self) -> None:
        self.dismiss(False)


class SaveThemeScreen(ModalScreen[str | None]):
    """On quit after an in-session theme change: persist the new theme to the
    user config, to the project mygit.toml, or not at all.

    Dismisses with "user", "project", or None (don't save)."""

    BINDINGS = [
        Binding("u", "save_user", "Save for all projects"),
        Binding("p", "save_project", "Save for this project"),
        Binding("n", "dont_save", "Don't save"),
        Binding("escape", "dont_save", show=False),
        # quitting while the prompt is open means "don't save", not another prompt
        Binding("q", "dont_save", show=False),
        Binding("ctrl+q", "dont_save", show=False),
    ]

    def __init__(self, theme_name: str, project_theme: str | None = None) -> None:
        super().__init__()
        self._theme_name = theme_name
        self._project_theme = project_theme

    def compose(self) -> ComposeResult:
        if self._project_theme:
            # a project-level theme would mask a user-level save in this repo;
            # disclose that choosing [u] removes it
            user_option = (
                "[u] Save for all projects (user config)\n"
                f"    also removes this project's '{self._project_theme}'"
                " override from mygit.toml"
            )
        else:
            user_option = "[u] Save for all projects (user config)"
        with Vertical(id="confirm-box"):
            yield Label(
                f"Theme changed to '{self._theme_name}'. Save this theme?\n\n"
                f"{user_option}\n"
                "[p] Save for this project only (mygit.toml)\n"
                "[n] Don't save",
                id="confirm-label",
                markup=False,
            )
        yield Footer()

    def action_save_user(self) -> None:
        self.dismiss("user")

    def action_save_project(self) -> None:
        self.dismiss("project")

    def action_dont_save(self) -> None:
        self.dismiss(None)


class DiffModalScreen(ModalScreen[None]):
    """Near-fullscreen, scroll-only view for ad-hoc diffs (g, d in Commits).

    The Diff panel stays locked to the last selection-panel selection; these
    one-off diffs open here instead. Scroll with arrows, j/k or
    pgup/pgdn/ctrl+b/ctrl+f; q/esc/enter closes.

    The vim page keys are bound here (not just at app level) because Textual
    truncates the binding chain at the last modal screen, so app-level
    bindings never fire while this screen is open.
    """

    BINDINGS = [
        Binding("q", "close", show=False),
        Binding("escape", "close", show=False),
        Binding("enter", "close", show=False),
        Binding("j", "scroll_down", show=False),
        Binding("k", "scroll_up", show=False),
        Binding("ctrl+f", "scroll_page_down", show=False),
        Binding("ctrl+b", "scroll_page_up", show=False),
    ]

    def __init__(self, title: str, text: str):
        super().__init__()
        self._title = title
        self._text = text

    def compose(self) -> ComposeResult:
        with Vertical(id="modal-diff-box"):
            yield Label(self._title, id="modal-diff-title", markup=False)
            yield RichLog(id="modal-diff", wrap=True, auto_scroll=False)

    def on_mount(self) -> None:
        app = self.app
        log = self.query_one("#modal-diff", RichLog)
        if isinstance(app, MygitApp):
            app._render_diff(log, self._text)
            app.theme_changed_signal.subscribe(self, self._on_theme_changed)
        log.scroll_home(animate=False)
        log.focus()

    def _on_theme_changed(self, theme: Theme) -> None:
        """Re-render with the new theme's colors, keeping the scroll position."""
        app = self.app
        if isinstance(app, MygitApp):
            log = self.query_one("#modal-diff", RichLog)
            y = log.scroll_offset.y
            app._render_diff(log, self._text)
            log.scroll_to(y=y, animate=False)

    def action_close(self) -> None:
        self.dismiss()

    def action_scroll_down(self) -> None:
        self.query_one("#modal-diff", RichLog).scroll_down(animate=False)

    def action_scroll_up(self) -> None:
        self.query_one("#modal-diff", RichLog).scroll_up(animate=False)

    def action_scroll_page_down(self) -> None:
        self.query_one("#modal-diff", RichLog).scroll_page_down(animate=False)

    def action_scroll_page_up(self) -> None:
        self.query_one("#modal-diff", RichLog).scroll_page_up(animate=False)


class DefaultBranchScreen(ModalScreen[str | None]):
    """Startup error shown when the configured default branch does not resolve
    in this repo (no local branch and no remote-tracking ref of that name).

    Enter sets the entered branch as the project default, written to
    ``mygit.toml`` in the repo root; Esc declines and quits the app.
    """

    BINDINGS = [Binding("escape", "cancel", show=False)]

    def __init__(self, default: str, suggestion: str, remote: str):
        super().__init__()
        self._default = default
        self._suggestion = suggestion
        self._remote = remote

    def compose(self) -> ComposeResult:
        with Vertical(id="default-branch-box"):
            yield Label(
                f"Default branch '{self._default}' does not exist in this repository\n"
                f"(no local branch '{self._default}' and no '{self._remote}/{self._default}').\n\n"
                "Set the project default branch below — it is written to mygit.toml\n"
                "in the repository root — or press esc to quit.\n\n"
                "[enter] set default branch   [esc] quit",
                id="default-branch-label",
                markup=False,
            )
            yield Input(value=self._suggestion, id="default-branch-input")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#default-branch-input", Input).focus()

    @on(Input.Submitted)
    def _submit(self, event: Input.Submitted) -> None:
        value = event.value.strip()
        self.dismiss(value or None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class MygitApp(App[None]):
    TITLE = "mygit"

    CSS = """
    #main { height: 1fr; }
    #left { width: 42%; min-width: 34; }
    #right { width: 1fr; }
    .panel { border: round $primary; height: 1fr; padding: 0 1; }
    .panel:focus-within { border: round $accent; }
    #diffpanel { height: 3fr; }
    #logpanel { height: 1fr; }
    #diff-toolbar { height: 1; padding: 0 1; display: none; align: left middle; }
    #difffile-name { width: 1fr; height: 1; overflow: hidden; text-overflow: ellipsis; }
    #difffile-label { width: auto; }
    .linkbutton { width: auto; padding: 0 1; color: $text-accent; text-style: underline; }
    .linkbutton:hover { color: $accent; text-style: bold underline; }
    ListView, RichLog { height: 1fr; background: transparent; }
    #commits-view { height: 1fr; }
    #graph { display: none; }
    TextPrompt, ConfirmScreen, HelpScreen, InfoScreen, MessageScreen, SaveThemeScreen { align: center middle; }
    #info-box {
        width: 90; max-width: 96%; height: auto; max-height: 80%;
        padding: 1 2; border: round $accent; background: $surface;
    }
    #info-text { height: auto; max-height: 24; }
    #message-box {
        width: 60; max-width: 96%; height: auto; padding: 1 2;
        border: round $accent; background: $surface;
    }
    #message-label { width: 100%; height: auto; text-align: center; }
    #message-button { margin-top: 1; }
    #message-ok { width: auto; }
    #prompt-box {
        width: 62; height: auto; padding: 1 2;
        border: round $accent; background: $surface;
    }
    DiffModalScreen { align: center middle; }
    #modal-diff-box {
        width: 96%; height: 92%; padding: 0 1;
        border: round $accent; background: $surface;
    }
    #modal-diff-title { padding-top: 1; text-style: bold; }
    #modal-diff { height: 1fr; }
    DefaultBranchScreen { align: center middle; }
    #default-branch-box {
        width: 72; height: auto; padding: 1 2;
        border: round $accent; background: $surface;
    }
    #default-branch-label { width: 100%; height: auto; }
    #default-branch-input { width: 100%; }
    #prompt-label { width: 100%; height: auto; }
    #help-scroll {
        width: 100; max-width: 96%; height: auto; max-height: 90%;
        padding: 1 2; border: round $accent; background: $surface;
    }
    #help-box {
        width: 1fr; height: auto;
    }
    #confirm-box {
        width: 80; max-width: 96%; height: auto; padding: 1 2;
        border: round $accent; background: $surface;
    }
    #confirm-label { width: 100%; height: auto; }
    #confirm-title { width: 100%; height: auto; text-style: bold; padding-bottom: 1; }
    """

    BINDINGS = [
        Binding("q", "quit_app", "Quit"),
        Binding("ctrl+q", "quit_app", "Quit", show=False),
        Binding("?", "help", "Help"),
        Binding("r", "refresh", "Refresh"),
        Binding("R", "refresh", "Refresh", show=False),
        # Textual runs the tty in raw mode, so Ctrl-Z arrives as a key event
        # instead of SIGTSTP; route it to App.action_suspend_process, which
        # sends SIGTSTP (the driver restores cooked mode while stopped)
        Binding("ctrl+z", "suspend_process", "Suspend", show=False),
        Binding("1", "focus_index(1)", "Panel 1", show=False),
        Binding("2", "focus_index(2)", "Panel 2", show=False),
        Binding("3", "focus_index(3)", "Panel 3", show=False),
        Binding("4", "focus_index(4)", "Panel 4", show=False),
        # Files panel
        Binding("space", "files_toggle", "Stage", show=False),
        Binding("a", "files_stage_all", "Stage all", show=False),
        Binding("u", "files_unstage_all", "Unstage all", show=False),
        Binding("c", "files_commit", "Commit", show=False),
        # Branches panel
        Binding("n", "branch_new", "New branch", show=False),
        Binding("m", "branch_merge", "Merge", show=False),
        Binding("M", "branch_merge_into_default", "Merge into default", show=False),
        Binding("d", "press_d", "Del/Diff", show=False),
        Binding("D", "press_D", "Force delete", show=False),
        Binding("g", "diff_default", "Diff default", show=False),
        Binding("S", "branch_set_default", "Set default", show=False),
        Binding("A", "merge_abort", "Abort merge", show=False),
        Binding("p", "branch_pull", "Pull", show=False),
        Binding("P", "branch_push", "Push", show=False),
        # Commits panel
        Binding("y", "commits_yank", "Yank commit id", show=False),
        # vim-style navigation: j/k move in lists, scroll in the diff panel
        Binding("j", "move_down", show=False),
        Binding("k", "move_up", show=False),
        # vim-style paging: ctrl+f / ctrl+b mirror PgDn / PgUp on the focused panel
        Binding("ctrl+f", "page_active_down", show=False),
        Binding("ctrl+b", "page_active_up", show=False),
        # jump between files in a multi-file diff (Diff panel focused)
        Binding("{", "diff_file_prev_key", "Prev file", show=False),
        Binding("}", "diff_file_next_key", "Next file", show=False),
    ]

    PANEL_NAMES = {"files": "Files", "branches": "Branches", "commits": "Commits", "diff": "Diff"}
    DEFAULT_PANEL_ORDER = ["files", "branches", "commits", "diff"]
    _LOG_HISTORY_LIMIT = 500

    def __init__(self, repo_path: str = "."):
        super().__init__()
        self.repo = GitRepo(repo_path)
        self.config = load_effective_config(self.repo.root)
        # startup theme: explicit config (project winning over user) beats
        # TEXTUAL_THEME / Textual's default; unknown names are ignored and
        # reported in the log panel once mounted
        self._invalid_theme = ""
        configured_theme = str(self.config.get("theme") or "").strip()
        if configured_theme:
            if configured_theme in self.available_themes:
                self.theme = configured_theme
            else:
                self._invalid_theme = configured_theme
        # theme name at startup, to detect in-session changes when quitting;
        # _startup_complete guards the theme-changed handler against the
        # publish scheduled by applying the configured theme above
        self._startup_theme = self.theme
        self._startup_complete = False
        # "git" mode: git emits ANSI colors; its color.* slots are overridden
        # with the active theme's colors so the output stays theme-consistent
        self.repo.color = self.config["diff_colors"] == "git"
        if self.repo.color:
            self.repo.color_overrides = self._git_color_overrides()
        self.default_remote = self.config["default_remote"]
        self.fetch_interval = int(self.config.get("fetch_interval", 180))
        self.default_branch = self.config["default_branch"]
        self.title = self._window_title()
        order = list(self.DEFAULT_PANEL_ORDER)
        first = self.config.get("first_panel", "files")
        if first in order:
            order.remove(first)
            order.insert(0, first)
        self.panel_order = order
        self.panel_keys = {panel: i + 1 for i, panel in enumerate(order)}
        # the diff-selection panel (Files/Branches/Commits) whose selection the
        # Diff panel currently shows; starts as the first panel and changes
        # whenever one of the three lists gains focus
        self._active_selection_panel = order[0]
        self._commits_view = "list"  # or "graph"
        self._diff_file_lines: list[int] = []  # RichLog line index of each "diff --git" header
        self._diff_file_names: list[str] = []  # file path of each section, parallel to the above
        # last rendered diff, so update_diff() can tell whether the content
        # actually changed (only then is the scroll position reset)
        self._last_diff_text: str | None = None
        self._last_diff_title: str | None = None
        self._branches_selected_name: str | None = None
        # comparison base used for commit highlighting, set by _refresh_commits
        self._commits_base_ref: str | None = None
        self._commits_base_is_upstream: bool = False
        self._busy: str | None = None  # None or "fetching"/"pushing"/"pulling"
        self._fetch_timer: Timer | None = None  # periodic fetch timer, paused while unfocused
        # (message, semantic style) pairs for the log panel, so a theme switch
        # can re-resolve their colors; bounded to keep memory flat
        self._log_history: list[tuple[str, str]] = []

    # ------------------------------------------------------------- composition
    def _list_panel(self, panel_id: str) -> Panel:
        if panel_id == "commits":
            # two views in one section, toggled by pressing the section key again
            child = Vertical(
                CommitsList(id="commits"),
                RichLog(id="graph", wrap=False, auto_scroll=False),
                id="commits-view",
            )
        else:
            child = {
                "files": FilesList(id="files"),
                "branches": BranchesList(id="branches"),
            }[panel_id]
        return Panel(self.PANEL_NAMES[panel_id], child, f"{panel_id}panel")

    def compose(self) -> ComposeResult:
        yield Header()
        # left column follows the configured panel order; diff/log stay on the right
        left_order = [p for p in self.panel_order if p != "diff"]
        with Horizontal(id="main"):
            with Vertical(id="left"):
                for panel_id in left_order:
                    yield self._list_panel(panel_id)
            with Vertical(id="right"):
                yield Panel("Diff", DiffLog(id="diff", wrap=True, auto_scroll=False), "diffpanel")
                yield Horizontal(
                    ToolbarLabel("", id="difffile-name"),
                    ToolbarLabel("", id="difffile-label"),
                    LinkButton("prev", "action_diff_file_prev", id="difffile-prev"),
                    LinkButton("next", "action_diff_file_next", id="difffile-next"),
                    id="diff-toolbar",
                )
                yield Panel(
                    "Log",
                    RichLog(id="log", wrap=True, auto_scroll=True, max_lines=500),
                    "logpanel",
                )
        yield Footer()

    def _window_title(self) -> str:
        """Terminal window title: config ``title`` with ``{folder}`` expanded
        to the repository folder name (basename of the repo root)."""
        template = str(self.config.get("title") or "mygit")
        folder = os.path.basename(self.repo.root.rstrip(os.sep)) or self.repo.root
        title = template.replace("{folder}", folder)
        # strip chars that would break or terminate the OSC escape sequence
        return title.replace("\x1b", "").replace("\x07", "").replace("\x9c", "")

    def on_mount(self) -> None:
        # set the terminal window/tab title (OSC 0; respected by kitty,
        # alacritty, wezterm, etc.) — Textual only uses App.title in the Header
        driver = getattr(self, "_driver", None)
        if driver is not None:
            driver.write(f"\x1b]0;{self.title}\x07")
        self.query_one("#log", RichLog).can_focus = False
        for panel_id, number in self.panel_keys.items():
            self.query_one(f"#{panel_id}panel", Panel).border_title = (
                f"[{number}] {self.PANEL_NAMES[panel_id]}"
            )
        project_cfg = project_config_path(self.repo.root)
        if os.path.exists(project_cfg):
            self._log(f"project config: {project_cfg}")
        # refresh_all() runs the unified diff routine, so the startup diff is
        # just the first panel's current selection — same routine as always
        self.refresh_all()
        self._maybe_fetch()
        if self.fetch_interval > 0:
            self._fetch_timer = self.set_interval(self.fetch_interval, self._maybe_fetch)
        self.query_one(f"#{self.panel_order[0]}", Widget).focus()
        # re-resolve theme-dependent colors when the theme is switched at
        # runtime (command palette -> Theme); published after the CSS refresh
        self.theme_changed_signal.subscribe(self, self._on_theme_changed)
        if self._invalid_theme:
            self._log(
                f"unknown theme '{self._invalid_theme}' in config; using '{self._startup_theme}'",
                "warning",
            )
        self._startup_complete = True
        # if the configured default branch resolves nowhere in this repo, ask
        # once at startup; declining quits. Empty repos are exempt (no commits
        # yet, so there is nothing to diff against anyway).
        if self.repo.has_commits() and self._default_ref() is None:
            suggested = next(
                (b for b in ("main", "master") if self.repo.branch_exists(b)),
                None,
            ) or self.repo.current_branch
            self.push_screen(
                DefaultBranchScreen(self.default_branch, suggested, self.default_remote),
                self._on_default_branch_set,
            )

    def _on_default_branch_set(self, name: str | None) -> None:
        if name is None:
            self.exit()  # user declined to set a default branch
            return
        set_project_default_branch(self.repo.root, name)
        self.config = load_effective_config(self.repo.root)
        self.default_branch = self.config["default_branch"]
        self._log(f"default branch set to '{name}' (written to mygit.toml)", "success")
        self.refresh_all()

    def _maybe_fetch(self) -> None:
        """Fetch the default remote in a background worker (never blocks the UI)."""
        if self._busy is not None or not self.repo.has_remote(self.default_remote):
            return
        if not self.app_focus:
            return  # terminal reports the app unfocused: fetches paused until refocus
        self._busy = "fetching"
        self._set_branches_busy("fetching")
        self._log(f"fetching {self.default_remote}…")
        self._fetch_worker()

    def on_app_blur(self, event: events.AppBlur) -> None:
        """Pause the periodic fetch while the terminal reports the app unfocused.

        AppBlur/AppFocus only arrive on terminals with focus reporting (the
        driver enables DECSET 1004); on other terminals app_focus stays True
        and these handlers never fire, so fetching is unaffected there.
        """
        if self._fetch_timer is not None:
            self._fetch_timer.pause()

    def on_app_focus(self, event: events.AppFocus) -> None:
        """Resume the periodic fetch on refocus, refresh the UI to pick up
        external changes, and fetch once to catch up.

        The refresh and catch-up fetch are deferred to after refresh because
        this handler runs before App._on_app_focus in the MRO, so app_focus
        is not updated yet.
        """
        if self._fetch_timer is not None:
            self._fetch_timer.resume()
        self.call_after_refresh(self.refresh_all)
        if self.fetch_interval > 0:
            self.call_after_refresh(self._maybe_fetch)

    @work(thread=True, exclusive=True, name="fetch")
    def _fetch_worker(self):
        return self.repo.fetch(self.default_remote)

    @work(thread=True, exclusive=True, name="pushpull")
    def _push_pull_worker(self, kind: str, branch: str):
        if kind == "push":
            return kind, branch, self.repo.push(self.default_remote, branch)
        return kind, branch, self.repo.pull(self.default_remote, branch)

    @on(Worker.StateChanged)
    def _on_worker_done(self, event: Worker.StateChanged) -> None:
        worker = event.worker
        if not worker.is_finished:
            return  # ignore RUNNING etc. — only react when the worker is done
        if worker.name == "fetch" and self._busy == "fetching":
            self._busy = None
            self._set_branches_busy(None)
            if event.state == WorkerState.SUCCESS:
                ok, out = worker.result
                self._log(f"fetched {self.default_remote}" if ok else f"fetch failed: {out}",
                          "" if ok else "error")
            else:
                self._log(f"fetch {self.default_remote} failed", "error")
            self.refresh_all()
        elif worker.name == "pushpull" and self._busy is not None:
            kind, branch, (ok, out) = worker.result
            self._busy = None
            self._set_branches_busy(None)
            if ok:
                self._log(f"{kind} {branch} {'to' if kind == 'push' else 'from'} "
                          f"{self.default_remote}: ok", "success")
            else:
                self._log(f"{kind} {branch} failed — see dialog", "error")
                self.push_screen(InfoScreen(f"{kind} {branch} failed", out))
            self.refresh_all()

    def _set_branches_busy(self, label: str | None) -> None:
        num = self.panel_keys["branches"]
        suffix = f"  ⟳ {label}…" if label else ""
        self.query_one("#branchespanel", Panel).border_title = f"[{num}] Branches{suffix}"

    def _default_ref(self) -> str | None:
        """The configured default branch resolved to a diffable ref: the local
        branch if present, else the remote-tracking ref (<remote>/<name>)."""
        remote = self.default_remote if self.repo.has_remote(self.default_remote) else None
        return self.repo.resolve_default_ref(self.default_branch, remote)

    def update_diff(self) -> None:
        """The single routine that decides what the Diff panel shows.

        The diff panel always reflects the last active diff-selection panel
        (Files / Branches / Commits) and that panel's current selection:

        - Files: the selected file vs HEAD (blank when the tree is clean)
        - Branches: the selected branch vs the default branch (blank when the
          selected branch IS the default or the default doesn't resolve)
        - Commits: the selected commit's diff

        It runs at startup, when a selection panel is activated (focus), when
        its selection changes, and after every refresh — and it reads the
        lists' current state rather than trusting event payloads, so the
        panel can never go stale when a refresh rebuilds the lists.
        """
        panel = self._active_selection_panel
        item = self._selected(panel)
        if panel == "files":
            fs = getattr(item, "filestatus", None)
            if fs is not None:
                self._show_file_diff(fs)
            else:
                self._blank_diff()  # clean tree: the active Files panel has no diff
        elif panel == "branches":
            branch = getattr(item, "branch", None)
            if branch is not None:
                self._show_branch_diff(branch)
            else:
                self._blank_diff()
        elif panel == "commits":
            commit = getattr(item, "commit", None)
            if commit is not None:
                self._show_commit(commit)
            else:
                self._blank_diff()

    # ---------------------------------------------------------------- helpers
    def _panel(self) -> str | None:
        if isinstance(self.screen, ModalScreen):
            return None  # no panel shortcuts while a modal (prompt/confirm/help) is open
        focused = self.focused
        return focused.id if focused is not None else None

    def _selected(self, list_id: str):
        lv = self.query_one(f"#{list_id}", ListView)
        return lv.highlighted_child

    def _resolve_style(self, style: str) -> str:
        """Resolve semantic color tokens in a Rich style string to hex colors
        from the active Textual theme (e.g. "bold error" -> "bold #B93C5B").

        Tokens that are not semantic names (bold, dim, literal Rich colors)
        pass through unchanged, so user-configured color values keep working.
        """
        if not style:
            return style
        variables = self.get_css_variables()
        parts = []
        for token in style.split():
            key = _THEME_STYLE_TOKENS.get(token)
            parts.append(str(variables.get(key)) if key and variables.get(key) else token)
        return " ".join(parts)

    def _theme_hex(self, name: str) -> str:
        """Hex color of a Textual theme variable (e.g. "success")."""
        return str(self.get_css_variables().get(name, ""))

    def _diff_theme(self) -> ANSISyntaxTheme:
        """A diff syntax theme built from the active Textual theme's colors,
        replacing Rich's hardcoded default (monokai)."""
        style_map = {
            Token.Generic.Inserted: Style(color=self._theme_hex("success")),
            Token.Generic.Deleted: Style(color=self._theme_hex("error")),
            Token.Generic.Heading: Style(color=self._theme_hex("primary"), bold=True),
            Token.Generic.Subheading: Style(color=self._theme_hex("accent"), bold=True),
        }
        return ANSISyntaxTheme(style_map)

    def _git_color_overrides(self) -> dict[str, str]:
        """git color.* slots mapped to the active theme's hex colors, passed
        to git via -c so "git" diff mode emits theme-consistent colors."""
        return {
            "color.diff.old": self._theme_hex("error"),
            "color.diff.new": self._theme_hex("success"),
            "color.diff.meta": self._theme_hex("primary"),
            "color.diff.frag": self._theme_hex("accent"),
            "color.diff.commit": self._theme_hex("accent"),
        }

    def _log(self, message: str, style: str = "") -> None:
        self._log_history.append((message, style))
        if len(self._log_history) > self._LOG_HISTORY_LIMIT:
            del self._log_history[: len(self._log_history) - self._LOG_HISTORY_LIMIT]
        self.query_one("#log", RichLog).write(Text(message, style=self._resolve_style(style)))

    def _rerender_log(self) -> None:
        """Rewrite the log panel with colors resolved from the current theme."""
        log = self.query_one("#log", RichLog)
        log.clear()
        for message, style in self._log_history:
            log.write(Text(message, style=self._resolve_style(style)))

    def _render_diff(self, log: RichLog, text: str) -> None:
        """Write raw diff text into a RichLog (theme Syntax or git ANSI colors)."""
        log.clear()
        if text.strip():
            lines = text.splitlines()
            if self.repo.color:
                # git-emitted ANSI colors (color.* slots overridden to theme
                # colors); one decoder instance so SGR state
                # carries across lines (Rich 15: decode() is a generator)
                decoder = AnsiDecoder()
                for line in lines:  # no keepends: RichLog adds the newline
                    # strip ANSI escapes first: in color mode the line starts
                    # with SGR codes (e.g. "\x1b[1;34mdiff --git ..."), so a
                    # plain startswith would never match
                    if _ANSI_RE.sub("", line).startswith("diff --git"):
                        log.write(Text(""))  # blank line before each new file section
                    log.write(decoder.decode_line(line))
            else:
                # blank line before each new file section so files don't bleed together
                text = "\n".join(
                    ("\n" + line) if line.startswith("diff --git") else line
                    for line in lines
                )
                log.write(Syntax(text, "diff", word_wrap=True, theme=self._diff_theme()))
        else:
            log.write(Text("(no changes)", style="dim"))

    def _show_diff(self, title: str, text: str) -> None:
        panel = self.query_one("#diffpanel", Panel)
        full_title = f"[{self.panel_keys['diff']}] Diff: {title}"
        if text == self._last_diff_text:
            # content unchanged: keep the rendered lines and scroll position,
            # only the title may change
            panel.border_title = full_title
            self._last_diff_title = full_title
            return
        self._last_diff_text = text
        self._last_diff_title = full_title
        panel.border_title = full_title
        diff = self.query_one("#diff", RichLog)
        self._write_diff(diff, text)
        diff.scroll_home(animate=False)

    def _write_diff(self, diff: RichLog, text: str) -> None:
        """Render diff text into the panel's RichLog and refresh the
        file-section bookkeeping. Shared by _show_diff and the theme-change
        re-render so the two paths can't drift apart."""
        self._render_diff(diff, text)
        self._update_diff_file_sections(diff, text)

    def _update_diff_file_sections(self, diff: RichLog, text: str) -> None:
        """Index file headers in the rendered lines for the diff toolbar.

        DiffLog calls this again after its first resize, when RichLog has
        flushed writes that were deferred during startup.
        """
        # remember where each file section starts, for the toolbar's prev/next
        self._diff_file_lines = [
            i for i, strip in enumerate(diff.lines) if strip.text.startswith("diff --git")
        ]
        # file names come from the raw diff text: a long header wraps across
        # several rendered strips, so the strip text alone is truncated
        names = [
            _diff_header_path(line)
            for line in text.splitlines()
            if line.startswith("diff --git")
        ]
        self._diff_file_names = names[: len(self._diff_file_lines)]
        self._update_diff_file_toolbar()

    def _rerender_diff(self) -> None:
        """Re-render the current diff after a theme switch (its colors were
        resolved from the previous theme), keeping the scroll position."""
        if self._last_diff_text is None:
            return
        diff = self.query_one("#diff", RichLog)
        y = diff.scroll_offset.y
        self._write_diff(diff, self._last_diff_text)
        diff.scroll_to(y=y, animate=False)

    def _on_theme_changed(self, theme: Theme) -> None:
        """Theme switched at runtime: re-render everything whose colors were
        resolved from the previous theme (CSS-driven styles update themselves).

        List selections and the diff scroll position are preserved.
        """
        if not self._startup_complete:
            # the publish scheduled by applying the configured startup theme
            return
        self.repo.color_overrides = self._git_color_overrides()
        self._refresh_files(preserve_selection=True)
        self._refresh_commits(preserve_selection=True)  # also re-renders the graph if visible
        self._rerender_diff()
        self._rerender_log()

    def _prompt(self, text: str, default: str, callback) -> None:
        self.push_screen(TextPrompt(text, default), callback)

    # ---------------------------------------------------------------- refresh
    def refresh_all(self, *, preserve_selection: bool = False) -> None:
        """Rebuild all panels. With preserve_selection, the Files and Commits
        lists keep their highlight on the same row content across the rebuild."""
        branch = self.repo.current_branch
        merging = "yes" if self.repo.is_merging() else "no"
        self.sub_title = (
            f"{self.repo.path}  |  branch: {branch}  |  default: {self.default_branch}"
            f"  |  remote: {self.default_remote}  |  merging: {merging}"
        )
        self._refresh_files(preserve_selection=preserve_selection)
        self._refresh_branches()
        self._refresh_commits(preserve_selection=preserve_selection)
        # re-derive the diff from the active selection panel's current
        # selection, so background fetches / actions can't leave it stale
        self.update_diff()

    @staticmethod
    def _select(lv: ListView, target: int) -> None:
        """Set the list index AND the visible -highlight class on the item.

        Setting index alone is not enough after a rebuild: ListView's
        watch_index can run while its internal node list is stale (children
        not mounted yet), leaving the index correct but no item visibly
        highlighted. Enforce the flags after the refresh, when children are
        live.
        """
        lv.index = target

        def enforce() -> None:
            if not lv.children:
                return
            if lv.index is None or not 0 <= lv.index < len(lv.children):
                lv.index = min(target, len(lv.children) - 1)
            for i, item in enumerate(lv.children):
                item.highlighted = i == lv.index

        lv.call_after_refresh(enforce)

    def _refresh_files(self, *, preserve_selection: bool = False) -> None:
        lv = self.query_one("#files", ListView)
        prev_row = (
            getattr(lv.highlighted_child, "row_text", None) if preserve_selection else None
        )
        lv.remove_children()
        icon_mode = self.config.get("file_icons", "nerd")
        # Sort by path only, ignoring the XY status: git's porcelain output
        # groups staged / unstaged / untracked files, so a file would change
        # rows every time it is staged or unstaged. A stable order keeps every
        # row put; the icon and color already show the staged state.
        statuses = sorted(self.repo.status(), key=lambda fs: fs.path)
        for fs in statuses:
            icon, style = self._file_glyph(fs.xy, icon_mode)
            text = Text()
            if icon:
                text.append(f"{icon} ", style=self._resolve_style(style))
            text.append(fs.path)
            item = ListItem(Label(text))
            item.filestatus = fs
            item.row_text = fs.path
            lv.append(item)
        if not statuses:
            lv.append(ListItem(Label("(working tree clean)", markup=False)))
        if lv.children:
            target = 0
            if prev_row is not None:
                for i, item in enumerate(lv.children):
                    if getattr(item, "row_text", None) == prev_row:
                        target = i
                        break
            self._select(lv, target)

    @staticmethod
    def _file_glyph(xy: str, mode: str) -> tuple[str, str]:
        """Map a porcelain XY status to a (icon, style) pair.

        ``mode`` is the ``file_icons`` config: "nerd" uses Nerd Font glyphs,
        "ascii" plain letters, "off" no icon at all. The style is a semantic
        color token (success/error/warning/primary, optionally with "bold"),
        resolved to theme hex colors by the caller via _resolve_style().
        """
        if mode == "off":
            return "", ""
        x, y = xy[0], xy[1]
        if "U" in xy or xy in ("AA", "DD"):
            style = "bold error"
            icon = "!" if mode == "ascii" else ("\uf071" if mode == "nerd" else "")
        elif x == "?":
            style = "primary"
            icon = "?" if mode in ("nerd", "ascii") else ""
        elif x != " ":
            style = "success"
            if mode == "ascii":
                icon = x
            elif mode == "nerd":
                icon = {"A": "\u271a", "D": "\u2716", "R": "\u21c4"}.get(x, "\u25cf")
            else:
                icon = ""
        elif y != " ":
            style = "error" if y == "D" else "warning"
            if mode == "ascii":
                icon = y.lower()
            elif mode == "nerd":
                icon = "\u2716" if y == "D" else "\u25cb"
            else:
                icon = ""
        else:
            icon, style = "", ""
        return icon, style

    @staticmethod
    def _toggle_stages(xy: str) -> bool | None:
        """What Space does to a file with porcelain status XY: True stages it
        (including marking conflicts resolved), False unstages it, None means
        Space has no effect on that status."""
        x, y = xy[0], xy[1]
        if "U" in xy or xy in ("AA", "DD"):
            return True
        if x == "?":
            return True
        if x != " ":
            return False
        if y in "MD":
            return True
        return None

    def _refresh_branches(self) -> None:
        lv = self.query_one("#branches", ListView)
        prev = getattr(lv.highlighted_child, "branch", None)
        prev_name = prev.name if prev is not None else None
        lv.remove_children()
        remote = self.default_remote if self.repo.has_remote(self.default_remote) else None
        branches = self.repo.branches(remote=remote)
        for b in branches:
            marker = "*" if b.current else " "
            suffix = "  [default]" if b.name == self.default_branch else ""
            if b.ahead is not None:
                if b.ahead:
                    suffix += f"  ↑{b.ahead}"
                if b.behind:
                    suffix += f"  ↓{b.behind}"
            item = BranchItem(BranchLabel(f"{marker} {b.name}{suffix}", markup=False))
            item.branch = b
            item.row_text = f"{marker} {b.name}{suffix}"
            lv.append(item)
        if branches:
            # retain the selection across refreshes: keep the previously selected
            # branch; if it no longer exists (e.g. just deleted), fall back to the
            # current branch; on the initial build, select the first row.
            # Use the freshly fetched branch list, not lv.children: remove/append
            # above settle asynchronously, so lv.children can still hold the
            # removed items here (which would keep a deleted branch selected).
            names = [b.name for b in branches]
            if prev_name is None:
                # initial build: highlight the current branch
                target = names.index(self.repo.current_branch) if self.repo.current_branch in names else 0
            elif prev_name in names:
                target = names.index(prev_name)
            elif self.repo.current_branch in names:
                target = names.index(self.repo.current_branch)
            else:
                target = 0
            self._select(lv, target)
            # the selected branch drives the Commits/Graph section
            self._branches_selected_name = names[target]

    def _commits_ref(self) -> str:
        """The branch the Commits/Graph section shows: the selected branch, else HEAD."""
        return self._branches_selected_name or self.repo.current_branch

    def _commits_base(self, ref: str) -> tuple[str | None, bool]:
        """(base, is_upstream) for commit highlighting: the shown branch's
        upstream when it exists locally (unpushed commits), otherwise the
        default branch ref. Base is None when viewing the default branch
        itself without an upstream — nothing is highlighted then."""
        upstream = self.repo.upstream_ref(ref)
        if upstream is not None:
            return upstream, True
        default_ref = self._default_ref()
        if default_ref and ref not in (self.default_branch, default_ref):
            return default_ref, False
        return None, False

    def _update_commits_title(self) -> None:
        num = self.panel_keys["commits"]
        view = "Graph" if self._commits_view == "graph" else "Commits"
        ref = self._commits_ref()
        suffix = f" @ {ref}" if ref != self.repo.current_branch else ""
        if self._commits_base_ref and self._commits_base_is_upstream:
            # upstream-based highlighting (unpushed commits) is called out in
            # the title; the default-branch fallback keeps the classic title
            suffix += f" (vs {self._commits_base_ref})"
        self.query_one("#commitspanel", Panel).border_title = f"[{num}] {view}{suffix}"

    def _refresh_commits(self, *, preserve_selection: bool = False) -> None:
        lv = self.query_one("#commits", ListView)
        prev_sha = None
        if preserve_selection:
            commit = getattr(lv.highlighted_child, "commit", None)
            prev_sha = commit.sha if commit is not None else None
        ref = self._commits_ref()
        commits = self.repo.commits(ref)
        # commits reachable from the shown ref but not from the comparison
        # base get highlighted: the branch's upstream when it has one
        # (unpushed commits), otherwise the default branch; viewing the
        # default branch itself highlights nothing unless it has an upstream
        self._commits_base_ref, self._commits_base_is_upstream = self._commits_base(ref)
        unique = (
            self.repo.unique_commits(ref, self._commits_base_ref)
            if self._commits_base_ref
            else set()
        )
        color = self._resolve_style(self.config.get("unique_commit_color", "success"))
        lv.remove_children()
        for c in commits:
            if c.sha in unique:
                main_label = Label(f"[{color}][b]{c.short}[/b] {c.subject}[/{color}]")
            else:
                main_label = Label(f"[b]{c.short}[/b] {c.subject}")
            item = ListItem(
                main_label,
                Label(f"[dim]{c.author} · {c.relative}[/dim]"),
            )
            item.commit = c
            item.row_text = f"{c.short} {c.subject}"
            lv.append(item)
        if not commits:
            lv.append(ListItem(Label("(no commits yet)", markup=False)))
        if lv.children:
            target = 0
            if prev_sha is not None:
                for i, item in enumerate(lv.children):
                    c = getattr(item, "commit", None)
                    if c is not None and c.sha == prev_sha:
                        target = i
                        break
            self._select(lv, target)
        self._update_commits_title()
        if self._commits_view == "graph":
            # keep the visible graph in sync at the same points as the list
            self._render_graph(self.query_one("#graph", RichLog))

    # ---------------------------------------------------------------- actions
    def action_quit_app(self) -> None:
        if self.theme != self._startup_theme:
            # theme changed during the session: offer to persist it
            project_theme = load_project_config(self.repo.root).get("theme")
            self.push_screen(
                SaveThemeScreen(self.theme, project_theme), self._on_save_theme_choice
            )
        else:
            self.exit()

    def _on_save_theme_choice(self, choice: str | None) -> None:
        """Handle the SaveThemeScreen result: "user", "project", or None."""
        if choice is None:
            self.exit()
            return
        try:
            if choice == "user":
                set_theme(self.theme)
                # a project-level theme would mask the user-level save in this
                # repo; the prompt disclosed its removal, so clear it
                if load_project_config(self.repo.root).get("theme"):
                    clear_project_theme(self.repo.root)
            elif choice == "project":
                set_project_theme(self.repo.root, self.theme)
        except (OSError, ValueError) as exc:
            self.push_screen(InfoScreen("could not save theme", str(exc)))
            return
        self.exit()

    def action_help(self) -> None:
        self.push_screen(HelpScreen("bold primary"))

    def action_refresh(self) -> None:
        self._maybe_fetch()  # manual refresh forces a fetch of the default remote
        self.refresh_all()
        self._log("refreshed")

    def action_focus_index(self, index: int) -> None:
        if not 1 <= index <= len(self.panel_order):
            return
        panel = self.panel_order[index - 1]
        if panel == "commits" and self._panel() in ("commits", "graph"):
            self._toggle_commits_view()  # pressing 3 again cycles the section's views
        else:
            target = "graph" if (panel == "commits" and self._commits_view == "graph") else panel
            self.query_one(f"#{target}", Widget).focus()

    def _toggle_commits_view(self) -> None:
        if self._commits_view == "list":
            self._commits_view = "graph"
            self.query_one("#commits", ListView).display = False
            graph = self.query_one("#graph", RichLog)
            graph.display = True
            self._render_graph(graph)
            self._update_commits_title()
            graph.focus()
        else:
            self._commits_view = "list"
            self.query_one("#graph", RichLog).display = False
            commits = self.query_one("#commits", ListView)
            commits.display = True
            self._update_commits_title()
            commits.focus()

    def _render_graph(self, graph: RichLog) -> None:
        graph.clear()
        text = self.repo.log_graph(self._commits_ref())
        if self.repo.color:
            decoder = AnsiDecoder()
            for line in text.splitlines():
                graph.write(decoder.decode_line(line))
        else:
            for line in text.splitlines():
                graph.write(Text(line))
        graph.scroll_home(animate=False)

    def _move_highlight(self, list_id: str, delta: int) -> None:
        lv = self.query_one(f"#{list_id}", ListView)
        if not lv.children:
            return
        if lv.index is None:
            lv.index = 0 if delta > 0 else len(lv.children) - 1
        else:
            lv.index = max(0, min(len(lv.children) - 1, lv.index + delta))

    def action_move_down(self) -> None:
        panel = self._panel()
        if panel in ("files", "branches", "commits"):
            self._move_highlight(panel, 1)
        elif panel in ("diff", "graph"):
            self.query_one(f"#{panel}", RichLog).scroll_down(animate=False)

    def action_move_up(self) -> None:
        panel = self._panel()
        if panel in ("files", "branches", "commits"):
            self._move_highlight(panel, -1)
        elif panel in ("diff", "graph"):
            self.query_one(f"#{panel}", RichLog).scroll_up(animate=False)

    def action_page_active_down(self) -> None:
        self._page_active(down=True)

    def action_page_active_up(self) -> None:
        self._page_active(down=False)

    def _page_active(self, down: bool) -> None:
        """Page the focused panel, mirroring what PgDn/PgUp do there.

        PgDn/PgUp are handled by the focused widget itself (Textual's
        ScrollableContainer bindings), so these vim keys forward the same
        one-page scroll to whatever panel is active — and only to that
        panel. Instant (animate=False), like the j/k scrolling above.
        """
        focused = self.focused
        if not isinstance(focused, ScrollableContainer) or not focused.allow_vertical_scroll:
            return
        if down:
            focused.scroll_page_down(animate=False)
        else:
            focused.scroll_page_up(animate=False)

    # ---- diff file toolbar -------------------------------------------------
    def _current_diff_file_index(self) -> int:
        """0-based index of the file section at (or above) the diff's scroll position.

        When the diff is scrolled to the very bottom, the top line can sit above
        the last file's header even though that header is on screen (scroll_to
        clamps there); in that case count headers down to the bottom edge, so
        the indicator reaches the last file instead of stopping one short.
        """
        diff = self.query_one("#diff", DiffLog)
        y = int(diff.scroll_offset.y)
        if diff.max_scroll_y > 0 and y >= diff.max_scroll_y - 0.5:
            y += diff.scrollable_content_region.height
        index = 0
        for i, line_no in enumerate(self._diff_file_lines):
            if line_no <= y:
                index = i
            else:
                break
        return index

    def _update_diff_file_toolbar(self) -> None:
        """Sync the diff toolbar with the current diff and scroll position.

        Visible whenever the diff has at least one file section (hidden for
        blank or "no changes" diffs, where it would be empty): the current
        file name sits on the left, "Files: x of y" and the prev/next links
        on the right. The links are hidden when there is only one file.
        """
        try:
            toolbar = self.query_one("#diff-toolbar", Horizontal)
        except NoMatches:
            return  # not mounted yet (early scroll events)
        total = len(self._diff_file_lines)
        toolbar.display = total > 0
        current = self._current_diff_file_index() if total else 0
        name = ""
        if total and current < len(self._diff_file_names):
            name = self._diff_file_names[current]
        self.query_one("#difffile-name", Static).update(name)
        label = f"Files: {current + 1} of {total}" if total else ""
        self.query_one("#difffile-label", Static).update(label)
        show_links = total > 1
        self.query_one("#difffile-prev", LinkButton).display = show_links
        self.query_one("#difffile-next", LinkButton).display = show_links

    def _skip_diff_file(self, delta: int) -> None:
        lines = self._diff_file_lines
        if len(lines) < 2:
            return
        target = self._current_diff_file_index() + delta
        if not 0 <= target < len(lines):
            return
        self.query_one("#diff", DiffLog).scroll_to(y=lines[target], animate=False)
        self._update_diff_file_toolbar()

    def action_diff_file_prev(self) -> None:
        self._skip_diff_file(-1)

    def action_diff_file_next(self) -> None:
        self._skip_diff_file(1)

    def action_diff_file_prev_key(self) -> None:
        if self._panel() == "diff":
            self._skip_diff_file(-1)

    def action_diff_file_next_key(self) -> None:
        if self._panel() == "diff":
            self._skip_diff_file(1)

    # ---- list selection (enter) -------------------------------------------
    @on(ListView.Selected)
    def _on_selected(self, event: ListView.Selected) -> None:
        list_id = event.list_view.id
        item = event.item
        if list_id == "branches":
            self._checkout(item.branch)
        elif list_id == "commits":
            self._show_commit(item.commit)
        elif list_id == "files":
            fs = getattr(item, "filestatus", None)
            if fs is not None:
                self._show_file_diff(fs)

    @on(ListView.Highlighted)
    def _on_highlighted(self, event: ListView.Highlighted) -> None:
        # a selection change in the active diff-selection panel re-runs the
        # unified diff routine; echoes from the other lists (e.g. startup
        # rebuilds) are ignored. The routine reads the list's current state,
        # so a highlight event that raced a list rebuild is harmless.
        if event.list_view.id != self._active_selection_panel:
            return
        if event.list_view.id == "branches":
            # the selected branch also drives the Commits/Graph section
            # (_refresh_commits re-renders the graph when it is the visible view)
            branch = getattr(event.list_view.highlighted_child, "branch", None)
            if branch is not None:
                self._branches_selected_name = branch.name
            self._refresh_commits()
        self.update_diff()

    def _show_file_diff(self, fs: FileStatus) -> None:
        self._show_diff(f"file {fs.path} vs HEAD", self.repo.diff_file(fs.path))

    def _show_branch_diff(self, branch: Branch) -> None:
        """Diff of the selected branch against the default branch; blank if it is the default."""
        ref = self._default_ref()
        if branch.name == self.default_branch or ref is None:
            self._blank_diff()
            return
        text = self.repo.diff_branch_vs_default(branch.name, ref)
        self._show_diff(f"{ref}...{branch.name}", text)

    def _blank_diff(self) -> None:
        full_title = f"[{self.panel_keys['diff']}] Diff"
        if self._last_diff_text == "" and self._last_diff_title == full_title:
            return  # already blank: keep content and scroll position
        self._last_diff_text = ""
        self._last_diff_title = full_title
        self.query_one("#diffpanel", Panel).border_title = full_title
        diff = self.query_one("#diff", RichLog)
        diff.clear()
        diff.scroll_home(animate=False)
        self._diff_file_lines = []
        self._diff_file_names = []
        self._update_diff_file_toolbar()

    # ---- files panel ------------------------------------------------------
    def action_files_toggle(self) -> None:
        if self._panel() != "files":
            return
        item = self._selected("files")
        fs: FileStatus | None = getattr(item, "filestatus", None)
        if fs is None:
            return
        stages = self._toggle_stages(fs.xy)
        if stages is None:
            return
        try:
            if stages:
                self.repo.stage(fs.path)
                if "U" in fs.xy or fs.xy in ("AA", "DD"):
                    self._log(f"marked resolved: {fs.path}", "success")
                else:
                    self._log(f"staged: {fs.path}", "success")
            else:
                self.repo.unstage(fs.path)
                self._log(f"unstaged: {fs.path}", "warning")
        except GitError as exc:
            self._log(f"error: {exc}", "error")
            self.refresh_all(preserve_selection=True)
            return
        # Keep the highlight on the same file (the stable path ordering means
        # it stays on the same row), then advance to the next file below that
        # the same operation would act on, so repeated Space sweeps the list.
        self.refresh_all(preserve_selection=True)
        self._auto_advance_files(stages)

    def _auto_advance_files(self, stages: bool) -> None:
        """Move the files highlight to the next row below whose Space toggle
        has the same direction (staging after a stage, unstaging after an
        unstage). Stays on the current file when no row below matches."""
        lv = self.query_one("#files", ListView)
        if lv.index is None:
            return
        for i in range(lv.index + 1, len(lv.children)):
            fs = getattr(lv.children[i], "filestatus", None)
            if fs is not None and self._toggle_stages(fs.xy) is stages:
                self._select(lv, i)
                return

    def action_files_stage_all(self) -> None:
        if self._panel() != "files":
            return
        self.repo.stage_all()
        self._log("staged all changes", "success")
        self.refresh_all(preserve_selection=True)

    def action_files_unstage_all(self) -> None:
        if self._panel() != "files":
            return
        self.repo.unstage_all()
        self._log("unstaged all changes", "warning")
        self.refresh_all(preserve_selection=True)

    def action_files_commit(self) -> None:
        if self._panel() != "files":
            return

        def done(message: str | None) -> None:
            if not message:
                return
            ok, out = self.repo.commit(message)
            if ok:
                self._log(f"committed: {message}", "success")
            else:
                self._log(f"commit failed: {out}", "error")
            self.refresh_all()

        def prompt() -> None:
            self._prompt("Commit message", "", done)

        def stage_all_and_prompt(confirmed: bool) -> None:
            if not confirmed:
                return
            try:
                self.repo.stage_all()
            except GitError as exc:
                self._log(f"stage all failed: {exc}", "error")
                return
            self._log("staged all changes", "success")
            self.refresh_all()
            prompt()

        try:
            has_staged_changes = self.repo.has_staged_changes()
            working_tree_clean = not has_staged_changes and not self.repo.status()
        except GitError as exc:
            self._log(f"could not check repository status: {exc}", "error")
            return
        if has_staged_changes:
            prompt()
        elif working_tree_clean:
            self.push_screen(MessageScreen("Nothing staged, working tree clean"))
        else:
            self.push_screen(
                ConfirmScreen(
                    "Nothing is staged. Stage all changes and commit?",
                    title="Commit",
                ),
                stage_all_and_prompt,
            )

    # ---- branches panel ---------------------------------------------------
    def _checkout(self, branch: Branch) -> None:
        if branch.current:
            self._log(f"already on {branch.name}")
            return
        try:
            self.repo.checkout(branch.name)
            self._log(f"switched to branch {branch.name}", "success")
        except GitError as exc:
            self._log(f"checkout failed: {exc}", "error")
        self.refresh_all()

    def action_branch_new(self) -> None:
        if self._panel() != "branches":
            return
        selected = getattr(self._selected("branches"), "branch", None)
        base_default = selected.name if selected is not None else "HEAD"

        def after_base(base: str | None, name: str) -> None:
            if base is None:
                return
            base = base.strip() or "HEAD"
            try:
                self.repo.create_branch(name, base)
                self._log(f"created branch {name} at {base}", "success")
                if self.config.get("switch_on_create", True):
                    self.repo.checkout(name)
                    self._log(f"switched to branch {name}", "success")
            except GitError as exc:
                self._log(f"could not create branch: {exc}", "error")
            self.refresh_all()

        def after_name(name: str | None) -> None:
            if not name or not name.strip():
                return
            name = name.strip()
            self._prompt(
                "Start point (branch, commit, ...; empty = HEAD)",
                base_default,  # prefilled with the selected branch
                lambda base: after_base(base, name),
            )

        self._prompt("New branch name", "", after_name)

    def action_branch_merge(self) -> None:
        if self._panel() != "branches":
            return
        item = self._selected("branches")
        branch: Branch | None = getattr(item, "branch", None)
        if branch is None:
            return
        if branch.current:
            self._log(f"cannot merge {branch.name} into itself")
            return
        ok, out = self.repo.merge(branch.name, no_ff=self.config.get("merge_no_ff", False))
        if ok:
            self._log(f"merged {branch.name} into {self.repo.current_branch}", "success")
            for line in out.splitlines():
                self._log(f"  {line}")
        else:
            self._log(f"merge of {branch.name} did not complete:", "bold error")
            for line in out.splitlines():
                self._log(f"  {line}", "error")
            if self.repo.is_merging():
                self._log(
                    "conflicts: edit files, stage them in Files (space), commit (c), "
                    "or press A in Branches to abort",
                    "bold warning",
                )
        self.refresh_all()

    def action_branch_merge_into_default(self) -> None:
        """M in Branches: switch to the default branch, merge the selected branch
        into it, then offer to delete the now-merged branch."""
        if self._panel() != "branches":
            return
        item = self._selected("branches")
        branch: Branch | None = getattr(item, "branch", None)
        if branch is None:
            return
        if branch.name == self.default_branch:
            self._log(f"{branch.name} is already the default branch", "warning")
            return

        source_branch = branch.name
        default = self.default_branch

        # resolve the default branch to a local branch name (it may only exist
        # as a remote-tracking ref, which we cannot check out and merge into)
        if not self.repo.branch_exists(default):
            self._log(
                f"default branch '{default}' does not exist locally; cannot merge into it",
                "error",
            )
            return

        def after_merge(ok: bool, out: str) -> None:
            if not ok:
                self._log(f"merge of {source_branch} into {default} did not complete:", "bold error")
                for line in out.splitlines():
                    self._log(f"  {line}", "error")
                if self.repo.is_merging():
                    self._log(
                        "conflicts: edit files, stage them in Files (space), commit (c), "
                        "or press A in Branches to abort",
                        "bold warning",
                    )
                self.refresh_all()
                return

            self._log(f"merged {source_branch} into {default}", "success")
            for line in out.splitlines():
                self._log(f"  {line}")

            def after_confirm(delete: bool | None) -> None:
                if delete:
                    ok_del, out_del = self.repo.delete_branch(source_branch, force=False)
                    if ok_del:
                        self._log(f"deleted branch {source_branch}", "success")
                    else:
                        self._log(f"could not delete {source_branch}: {out_del}", "error")
                self.refresh_all()

            self.push_screen(
                ConfirmScreen(
                    f"Branch '{source_branch}' is fully merged and can be safely deleted.\n\n"
                    f"Delete branch '{source_branch}'? [y/N]",
                    title=f"Merged '{source_branch}' into '{default}'.",
                ),
                after_confirm,
            )

        try:
            self.repo.checkout(default)
            self._log(f"switched to branch {default}", "success")
        except GitError as exc:
            self._log(f"checkout of {default} failed: {exc}", "error")
            self.refresh_all()
            return

        ok, out = self.repo.merge(source_branch, no_ff=self.config.get("merge_no_ff", False))
        after_merge(ok, out)

    # ---- push / pull (act on the ACTIVE branch) ------------------------------
    def action_branch_push(self) -> None:
        if self._panel() != "branches":
            return
        self._push_pull("push")

    def action_branch_pull(self) -> None:
        if self._panel() != "branches":
            return
        self._push_pull("pull")

    def _push_pull(self, kind: str) -> None:
        # Fetch, push, and pull share the same worker group and busy state.
        # Do not let a new operation cancel an in-flight one.
        if self._busy is not None:
            return
        current = self.repo.current_branch
        selected = getattr(self._selected("branches"), "branch", None)

        def run() -> None:
            # A fetch may have started while a confirmation dialog was open.
            if self._busy is not None:
                return
            # dialog is already dismissed; run the git operation in a worker so
            # the UI stays responsive and shows a "⟳ pushing…/pulling…" indicator
            self._busy = f"{kind}ing"
            self._set_branches_busy(f"{kind}ing")
            self._log(f"{kind}ing {current} {'to' if kind == 'push' else 'from'} "
                      f"{self.default_remote}…")
            self._push_pull_worker(kind, current)

        if selected is not None and selected.name != current:
            self.push_screen(
                ConfirmScreen(
                    f"Selected branch '{selected.name}' is not the active branch. "
                    f"{kind.capitalize()} applies to the active branch '{current}'. "
                    f"Proceed with '{current}'?"
                ),
                lambda ok: run() if ok else None,
            )
        else:
            run()

    def action_merge_abort(self) -> None:
        if self._panel() != "branches":
            return
        if not self.repo.is_merging():
            self._log("no merge in progress")
            return
        ok, out = self.repo.merge_abort()
        self._log("merge aborted" if ok else f"abort failed: {out}", "success" if ok else "error")
        self.refresh_all()

    def action_branch_set_default(self) -> None:
        if self._panel() != "branches":
            return
        item = self._selected("branches")
        branch: Branch | None = getattr(item, "branch", None)
        if branch is None:
            return
        try:
            set_default_branch(branch.name)
            self.default_branch = branch.name
            self._log(f"default branch is now {branch.name} (saved to user config)", "success")
        except ValueError as exc:
            self._log(str(exc), "error")
        self.refresh_all()

    # ---- branches: delete ---------------------------------------------------
    def action_press_d(self) -> None:
        panel = self._panel()
        if panel == "branches":
            self._delete_branch(force=False)
        else:
            self._diff_context()

    def action_press_D(self) -> None:
        if self._panel() == "branches":
            self._delete_branch(force=True)

    def _delete_branch(self, force: bool) -> None:
        item = self._selected("branches")
        branch: Branch | None = getattr(item, "branch", None)
        if branch is None:
            return
        if branch.current:
            self._log(f"cannot delete {branch.name}: it is the current branch", "error")
            return
        if force:
            def confirmed(ok: bool | None) -> None:
                if ok:
                    self._do_delete(branch, force=True)

            self.push_screen(
                ConfirmScreen(
                    f"Force delete branch '{branch.name}'? (git branch -D, discards "
                    f"unmerged work) [y/N]"
                ),
                confirmed,
            )
        else:
            self._do_delete(branch, force=False)

    def _do_delete(self, branch: Branch, force: bool) -> None:
        ok, out = self.repo.delete_branch(branch.name, force=force)
        if ok:
            self._log(f"deleted branch {branch.name} ({'-D' if force else '-d'})", "success")
        else:
            self._log(f"could not delete {branch.name}: {out}", "error")
            if not force:
                self._log("if it has unmerged changes, force delete with D", "warning")
        self.refresh_all()

    # ---- commits panel ------------------------------------------------------
    def action_commits_yank(self) -> None:
        """y in Commits: copy the selected commit's id to the clipboard."""
        if self._panel() != "commits":
            return
        item = self._selected("commits")
        commit: Commit | None = getattr(item, "commit", None)
        if commit is None:
            return
        self.copy_to_clipboard(commit.sha)
        self._log(f"yanked {commit.short} to clipboard", "success")

    # ---- diffs ------------------------------------------------------------
    def _diff_context(self) -> None:
        """d in Commits/Files: ad-hoc diff against HEAD.

        In Commits this opens a fullscreen modal (the Diff panel stays locked
        to the selection-panel behavior); in Files it is the same diff the
        selection already shows, so it goes to the Diff panel as before.
        """
        panel = self._panel()
        if panel == "commits":
            item = self._selected("commits")
            commit: Commit | None = getattr(item, "commit", None)
            if commit is None:
                return
            text = self.repo.diff_commit_vs_head(commit.sha)
            self.push_screen(DiffModalScreen(f"{commit.short}..HEAD", text))
        elif panel == "files":
            item = self._selected("files")
            fs: FileStatus | None = getattr(item, "filestatus", None)
            if fs is not None:
                self._show_file_diff(fs)

    def action_diff_default(self) -> None:
        """g in Branches: current-vs-default diff in a fullscreen modal."""
        if self._panel() != "branches":
            return
        ref = self._default_ref()
        if ref is None:
            self._log(
                f"default branch '{self.default_branch}' does not resolve in this repo", "error"
            )
            return
        text = self.repo.diff_current_vs_default(ref)
        self.push_screen(DiffModalScreen(f"{ref}...HEAD", text))

    def _show_commit(self, commit: Commit) -> None:
        text = self.repo.diff_commit(commit.sha)
        self._show_diff(f"commit {commit.short}", text)
