import asyncio
import os
import subprocess

import pytest
from textual import events
from textual.containers import VerticalScroll
from textual.widgets import Button, Label, ListView, Static

from mygit.app import MygitApp
from mygit.config import get_default_branch, set_title


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    )


def commit_file(repo, name, content, message):
    (repo / name).write_text(content)
    git(repo, "add", name)
    git(repo, "commit", "-qm", message)


@pytest.fixture
def repo_path(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "main", ".")
    git(r, "config", "user.email", "t@t")
    git(r, "config", "user.name", "t")
    commit_file(r, "a.txt", "one\n", "init")
    git(r, "checkout", "-qb", "feature")
    commit_file(r, "f.txt", "feat\n", "feature work")
    git(r, "checkout", "-q", "main")
    return r


@pytest.fixture
def config_env(tmp_path, monkeypatch):
    monkeypatch.setenv("MYGIT_CONFIG", str(tmp_path / "mygit-config.json"))
    return tmp_path / "mygit-config.json"


def run(coro):
    return asyncio.run(coro)


def test_app_loads_and_lists_branches(repo_path, config_env):
    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            branches = app.query_one("#branches")
            labels = [item.row_text for item in branches.children]
            assert any("main" in l and "[default]" in l for l in labels)
            assert any("feature" in l for l in labels)
            assert any("*" in l and "main" in l for l in labels)
            commits = app.query_one("#commits")
            assert len(commits.children) == 1  # main has just the init commit

    run(main())


def test_switch_branch_via_enter(repo_path, config_env):
    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("2")  # focus branches (current branch "main" highlighted)
            await pilot.press("up")  # highlight "feature"
            await pilot.press("enter")
            await pilot.pause(0.001)
            assert git(repo_path, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() == "feature"

    run(main())


def test_branch_click_selects_double_click_switches(repo_path, config_env):
    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("2")  # focus branches
            branches = app.query_one("#branches", ListView)
            feature = next(
                item for item in branches.children if "feature" in item.row_text
            )
            # single click: only the highlight moves, the branch does not switch
            await pilot.click(feature)
            await pilot.pause(0.001)
            assert git(repo_path, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() == "main"
            assert branches.highlighted_child is feature
            # double-click: switches to the branch
            await pilot.click(feature, times=2)
            await pilot.pause(0.001)
            assert git(repo_path, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() == "feature"

    run(main())


def test_create_branch_via_prompt(repo_path, config_env):
    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("2")
            await pilot.press("n")
            await pilot.pause(0.001)
            await pilot.press(*"topic")
            await pilot.press("enter")  # submit name
            await pilot.pause(0.001)
            # start point is prefilled with the selected branch ("main", the current one)
            from textual.widgets import Input

            assert app.screen.query_one("#prompt-input", Input).value == "main"
            await pilot.press("enter")  # accept prefilled base
            await pilot.pause(0.001)
            assert "topic" in git(repo_path, "branch", "--list").stdout
            # created from the selected branch and switched to (default)
            assert git(repo_path, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() == "topic"
            assert git(repo_path, "rev-parse", "topic").stdout.strip() == git(
                repo_path, "rev-parse", "main"
            ).stdout.strip()

    run(main())


def test_create_branch_no_switch_when_disabled(repo_path, tmp_path, monkeypatch):
    monkeypatch.setenv("MYGIT_CONFIG", str(tmp_path / "cfg.json"))
    from mygit.config import set_switch_on_create

    set_switch_on_create(False)

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("2")
            await pilot.press("n")
            await pilot.pause(0.001)
            await pilot.press(*"topic")
            await pilot.press("enter")
            await pilot.pause(0.001)
            await pilot.press("enter")
            await pilot.pause(0.001)
            assert "topic" in git(repo_path, "branch", "--list").stdout
            assert git(repo_path, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() == "main"

    run(main())


def test_merge_branch_via_key(repo_path, config_env):
    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("2")
            await pilot.press("up")  # highlight "feature"
            await pilot.press("m")  # merge "feature" into main
            await pilot.pause(0.001)
            assert os.path.exists(repo_path / "f.txt")  # fast-forwarded
            assert git(repo_path, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() == "main"

    run(main())


def test_merge_into_default_branch_via_key(repo_path, config_env):
    """M on a non-default branch: switches to default, merges, offers delete."""
    git(repo_path, "checkout", "-q", "feature")  # start on feature

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("2")
            await pilot.pause(0.001)
            # feature is current and highlighted; select it explicitly
            branches = app.query_one("#branches", ListView)
            assert branches.highlighted_child.branch.name == "feature"
            await pilot.press("M")  # merge feature into default (main)
            await pilot.pause(0.001)
            # should have switched to main and merged
            assert git(repo_path, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() == "main"
            assert os.path.exists(repo_path / "f.txt")  # fast-forwarded
            # a confirm dialog should be showing to delete the merged branch
            assert app.screen.__class__.__name__ == "ConfirmScreen"
            # the dialog should confirm the merge succeeded before asking about deletion
            title = str(app.screen.query_one("#confirm-title", Label).render())
            assert "Merged 'feature' into 'main'" in title
            label = str(app.screen.query_one("#confirm-label", Label).render())
            assert "fully merged and can be safely deleted" in label
            assert "Delete branch 'feature'?" in label
            await pilot.press("y")  # yes, delete it
            await pilot.pause(0.001)
            assert "feature" not in git(repo_path, "branch", "--list").stdout

    run(main())


def test_merge_into_default_decline_delete(repo_path, config_env):
    """M merges into default but 'n' keeps the source branch."""
    git(repo_path, "checkout", "-q", "feature")

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("2")
            await pilot.pause(0.001)
            await pilot.press("M")
            await pilot.pause(0.001)
            assert git(repo_path, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() == "main"
            assert app.screen.__class__.__name__ == "ConfirmScreen"
            await pilot.press("n")  # no, keep the branch
            await pilot.pause(0.001)
            assert "feature" in git(repo_path, "branch", "--list").stdout

    run(main())


def test_merge_into_default_on_default_branch_is_noop(repo_path, config_env):
    """M on the default branch itself does nothing."""

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("2")
            await pilot.pause(0.001)
            branches = app.query_one("#branches", ListView)
            # main (default) is highlighted initially
            assert branches.highlighted_child.branch.name == "main"
            await pilot.press("M")
            await pilot.pause(0.001)
            # no dialog, still on main, feature untouched
            assert app.screen.__class__.__name__ == "Screen"
            assert git(repo_path, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() == "main"
            assert "feature" in git(repo_path, "branch", "--list").stdout

    run(main())


def test_merge_into_default_with_conflict(repo_path, config_env):
    """M with a conflicting merge: stays on default, shows conflict, no delete prompt."""
    git(repo_path, "checkout", "-q", "feature")
    commit_file(repo_path, "a.txt", "feature\n", "feature change")
    git(repo_path, "checkout", "-q", "main")
    commit_file(repo_path, "a.txt", "main\n", "main change")
    git(repo_path, "checkout", "-q", "feature")  # start on feature

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("2")
            await pilot.pause(0.001)
            await pilot.press("M")
            await pilot.pause(0.001)
            # switched to main, merge conflicted
            assert git(repo_path, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() == "main"
            mh = subprocess.run(
                ["git", "-C", str(repo_path), "rev-parse", "-q", "--verify", "MERGE_HEAD"],
                capture_output=True,
            )
            assert mh.returncode == 0  # merge in progress
            # no delete confirmation on conflict
            assert app.screen.__class__.__name__ == "Screen"
            # cleanup: abort the merge
            await pilot.press("A")
            await pilot.pause(0.001)

    run(main())


def test_diff_branch_shows_in_diff_panel(repo_path, config_env):
    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("2")
            await pilot.press("k")  # highlight "feature" (current "main" starts highlighted)
            await pilot.pause(0.001)
            diff = app.query_one("#diff")
            content = "\n".join(strip.text for strip in diff.lines)
            assert "f.txt" in content
            assert app.query_one("#diffpanel").border_title.startswith("[4] Diff: main...feature")

    run(main())


def test_diff_file_toolbar_multi_file(repo_path, config_env):
    # second change on the feature branch so main...feature touches two files;
    # make it long enough that the diff cannot fit on screen (so jumping to
    # the second file header is not clamped by max scroll)
    git(repo_path, "checkout", "-q", "feature")
    commit_file(repo_path, "g.txt", "line\n" * 60, "more work")
    git(repo_path, "checkout", "-q", "main")

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            # clean tree: startup diff is blank -> toolbar hidden
            assert app.query_one("#diff-toolbar").display is False
            assert len(app._diff_file_lines) == 0
            assert app.query_one("#difffile-label", Static).content == ""
            assert app.query_one("#difffile-name", Static).content == ""

            await pilot.press("2")
            await pilot.press("k")  # highlight "feature" -> main...feature diff, two files
            await pilot.pause(0.001)
            assert app.query_one("#diff-toolbar").display is True
            assert len(app._diff_file_lines) == 2
            label = app.query_one("#difffile-label", Static)
            assert label.content == "Files: 1 of 2"
            name = app.query_one("#difffile-name", Static)
            assert name.content == "f.txt"
            assert app.query_one("#difffile-prev").display is True
            assert app.query_one("#difffile-next").display is True

            # toolbar sits under the diff panel in the right column
            right = app.query_one("#right")
            ids = [child.id for child in right.children]
            assert ids.index("diff-toolbar") == ids.index("diffpanel") + 1

            await pilot.click("#difffile-next")
            await pilot.pause(0.001)
            diff = app.query_one("#diff")
            assert int(diff.scroll_offset.y) == app._diff_file_lines[1]
            assert app.query_one("#difffile-label", Static).content == "Files: 2 of 2"
            assert name.content == "g.txt"
            # clicking a link focuses the diff panel
            assert app.focused is diff

            await pilot.click("#difffile-prev")
            await pilot.pause(0.001)
            assert int(diff.scroll_offset.y) == app._diff_file_lines[0]
            assert app.query_one("#difffile-label", Static).content == "Files: 1 of 2"
            assert name.content == "f.txt"

            # scrolling the diff by hand also updates the indicator
            diff.scroll_to(y=app._diff_file_lines[1], animate=False)
            await pilot.pause(0.001)
            assert app.query_one("#difffile-label", Static).content == "Files: 2 of 2"
            assert name.content == "g.txt"

    run(main())


def test_diff_file_toolbar_last_file_clamped(repo_path, config_env):
    # three files on the feature branch; the last one is tiny, so its header
    # sits within the final screenful and scroll_to clamps before reaching it
    git(repo_path, "checkout", "-q", "feature")
    commit_file(repo_path, "big1.txt", "line\n" * 60, "big one")
    commit_file(repo_path, "big2.txt", "line\n" * 60, "big two")
    commit_file(repo_path, "tiny.txt", "x\n", "tiny")
    git(repo_path, "checkout", "-q", "main")

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("2")
            await pilot.press("k")  # highlight "feature" -> three-file diff
            await pilot.pause(0.001)
            assert len(app._diff_file_lines) == 4  # f.txt + big1 + big2 + tiny
            label = app.query_one("#difffile-label", Static)
            name = app.query_one("#difffile-name", Static)
            assert label.content == "Files: 1 of 4"
            assert name.content == "big1.txt"  # git lists files alphabetically

            await pilot.click("#difffile-next")
            await pilot.pause(0.001)
            assert label.content == "Files: 2 of 4"
            assert name.content == "big2.txt"

            await pilot.click("#difffile-next")
            await pilot.pause(0.001)
            assert label.content == "Files: 3 of 4"
            assert name.content == "f.txt"

            # the last header is below max scroll: the jump clamps at the
            # bottom, but the indicator must still reach the last file
            diff = app.query_one("#diff")
            assert app._diff_file_lines[3] > diff.max_scroll_y
            await pilot.click("#difffile-next")
            await pilot.pause(0.001)
            assert int(diff.scroll_offset.y) == int(diff.max_scroll_y)  # clamped at bottom
            assert label.content == "Files: 4 of 4"
            assert name.content == "tiny.txt"

            # prev from the clamped position still lands on the previous header
            await pilot.click("#difffile-prev")
            await pilot.pause(0.001)
            assert int(diff.scroll_offset.y) == app._diff_file_lines[2]
            assert label.content == "Files: 3 of 4"
            assert name.content == "f.txt"

            # toolbar text must not be selectable (clicks must stay clicks)
            assert app.query_one("#difffile-next").allow_select is False
            assert app.query_one("#difffile-prev").allow_select is False
            assert app.query_one("#difffile-label").allow_select is False
            assert app.query_one("#difffile-name").allow_select is False

    run(main())


def test_diff_file_toolbar_keyboard_shortcuts(repo_path, config_env):
    git(repo_path, "checkout", "-q", "feature")
    commit_file(repo_path, "g.txt", "line\n" * 60, "more work")
    git(repo_path, "checkout", "-q", "main")

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("2")
            await pilot.press("k")  # highlight "feature" -> two-file diff
            await pilot.pause(0.001)
            diff = app.query_one("#diff")
            label = app.query_one("#difffile-label", Static)
            name = app.query_one("#difffile-name", Static)
            assert label.content == "Files: 1 of 2"
            assert name.content == "f.txt"

            # keys only act while the Diff panel is focused
            await pilot.press("}")
            await pilot.pause(0.001)
            assert int(diff.scroll_offset.y) == 0  # unchanged

            await pilot.press("4")  # focus diff panel
            await pilot.press("}")
            await pilot.pause(0.001)
            assert int(diff.scroll_offset.y) == app._diff_file_lines[1]
            assert label.content == "Files: 2 of 2"
            assert name.content == "g.txt"

            await pilot.press("{")
            await pilot.pause(0.001)
            assert int(diff.scroll_offset.y) == app._diff_file_lines[0]
            assert label.content == "Files: 1 of 2"
            assert name.content == "f.txt"

    run(main())


def test_diff_file_toolbar_single_file(repo_path, config_env):
    # in the base fixture main...feature touches only f.txt
    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("2")
            await pilot.press("k")  # highlight "feature" -> single-file diff
            await pilot.pause(0.001)
            assert len(app._diff_file_lines) == 1
            # toolbar stays visible with the label and file name, no prev/next links
            assert app.query_one("#diff-toolbar").display is True
            assert app.query_one("#difffile-label", Static).content == "Files: 1 of 1"
            assert app.query_one("#difffile-name", Static).content == "f.txt"
            assert app.query_one("#difffile-prev").display is False
            assert app.query_one("#difffile-next").display is False

            # paging keys are no-ops with a single file
            await pilot.press("4")  # focus diff panel
            await pilot.press("}")
            await pilot.pause(0.001)
            assert int(app.query_one("#diff").scroll_offset.y) == 0
            assert app.query_one("#difffile-label", Static).content == "Files: 1 of 1"

    run(main())


def test_diff_file_toolbar_hidden_for_merge_commit(repo_path, config_env):
    # a clean merge commit: "git show" prints no "diff --git" sections, so
    # the diff panel has no file sections and the toolbar must stay hidden
    git(repo_path, "checkout", "-q", "feature")
    commit_file(repo_path, "g.txt", "g\n", "more work")
    git(repo_path, "checkout", "-q", "main")
    commit_file(repo_path, "h.txt", "h\n", "main work")
    git(repo_path, "merge", "--no-ff", "-m", "merge feature", "feature")

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("3")  # focus commits
            await pilot.pause(0.001)
            commits = app.query_one("#commits", ListView)
            merge_index = next(
                i for i, item in enumerate(commits.children) if "merge feature" in item.row_text
            )
            commits.index = merge_index
            await pilot.pause(0.001)
            await pilot.press("enter")  # show the merge commit's diff
            await pilot.pause(0.001)
            assert app.query_one("#diffpanel").border_title.startswith("[4] Diff: commit")
            assert len(app._diff_file_lines) == 0
            assert app.query_one("#diff-toolbar").display is False

            # a regular commit right after still shows the toolbar
            commits.index = merge_index + 1  # "main work" (touches h.txt)
            await pilot.pause(0.001)
            await pilot.press("enter")
            await pilot.pause(0.001)
            assert len(app._diff_file_lines) == 1
            assert app.query_one("#diff-toolbar").display is True
            assert app.query_one("#difffile-label", Static).content == "Files: 1 of 1"
            assert app.query_one("#difffile-name", Static).content == "h.txt"
            assert app.query_one("#difffile-prev").display is False
            assert app.query_one("#difffile-next").display is False

    run(main())


def test_diff_header_path_parsing():
    from mygit.app import _diff_header_path

    assert _diff_header_path("diff --git a/f.txt b/f.txt") == "f.txt"
    assert _diff_header_path("diff --git a/old.txt b/new.txt") == "new.txt"
    assert _diff_header_path("diff --git a/dir/f.txt b/dir/f.txt") == "dir/f.txt"
    # unquoted paths with spaces (git does not quote spaces): same path on
    # both sides is split in the middle, renames take the b/ side
    assert _diff_header_path(
        "diff --git a/some long name.txt b/some long name.txt"
    ) == "some long name.txt"
    assert _diff_header_path("diff --git a/old name.txt b/new name.txt") == "new name.txt"
    # a path that itself contains " b/"
    assert _diff_header_path("diff --git a/x b/y b/x b/y") == "x b/y"
    # quoted paths with spaces
    assert _diff_header_path('diff --git "a/foo bar.txt" "b/foo bar.txt"') == "foo bar.txt"
    # core.quotePath octal escapes for UTF-8 bytes
    assert _diff_header_path('diff --git "a/caf\\303\\251.txt" "b/caf\\303\\251.txt"') == "café.txt"
    # escaped quotes and backslashes
    assert _diff_header_path('diff --git "a/a\\"b" "b/a\\"b"') == 'a"b'
    assert _diff_header_path('diff --git "a/a\\\\b" "b/a\\\\b"') == "a\\b"
    # not a file header at all: passes through unchanged
    assert _diff_header_path("diff --git") == "diff --git"
    assert _diff_header_path("diff --cc combined.diff") == "diff --cc combined.diff"


def test_commits_follow_selected_branch(repo_path, config_env):
    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            commits = app.query_one("#commits", ListView)
            title = lambda: app.query_one("#commitspanel").border_title
            # before any branch selection: current branch (main, 1 commit)
            assert [i.row_text.split(" ", 1)[1] for i in commits.children] == ["init"]
            assert title() == "[3] Commits"
            # selecting "feature" in Branches retargets the Commits section
            await pilot.press("2")  # main (current) highlighted, commits unchanged
            await pilot.pause(0.001)
            assert commits.children[0].commit.subject == "init"
            await pilot.press("k")  # highlight "feature"
            await pilot.pause(0.001)
            assert commits.children[0].commit.subject == "feature work"
            assert len(commits.children) == 2
            assert title() == "[3] Commits @ feature"
            # graph view follows too
            await pilot.press("3")
            await pilot.pause(0.001)
            await pilot.press("3")  # toggle to graph
            await pilot.pause(0.001)
            assert title() == "[3] Graph @ feature"
            graph_text = "\n".join(s.text for s in app.query_one("#graph").lines)
            assert "feature work" in graph_text
            # selecting main again retargets (main == current, no @ marker)
            await pilot.press("2")
            await pilot.press("j")  # highlight main
            await pilot.pause(0.001)
            assert commits.children[0].commit.subject == "init"
            assert title() == "[3] Graph"  # still in graph view, now of main
            graph_text = "\n".join(s.text for s in app.query_one("#graph").lines)
            assert "feature work" not in graph_text
            await pilot.press("3")  # focus section (still graph view)
            await pilot.press("3")  # toggle back to the list view
            await pilot.pause(0.001)
            assert title() == "[3] Commits"

    run(main())


def test_unique_commits_colored_in_commits_panel(repo_path, config_env):
    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            commits = app.query_one("#commits", ListView)
            success = app.get_css_variables()["success"]

            def styles(item):
                return {str(span.style) for span in item.children[0].render().spans}

            # on main (the default branch) nothing is highlighted
            assert all(success not in styles(i) for i in commits.children)
            # selecting "feature" highlights only the commit not in main
            await pilot.press("2")
            await pilot.press("k")  # highlight "feature"
            await pilot.pause(0.001)
            by_subject = {i.commit.subject: i for i in commits.children}
            assert success in styles(by_subject["feature work"])
            assert success not in styles(by_subject["init"])
            # back on main: no highlight again
            await pilot.press("j")  # highlight main
            await pilot.pause(0.001)
            assert all(success not in styles(i) for i in commits.children)

    run(main())


def test_press_3_toggles_commits_graph_views(repo_path, config_env):
    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            commits = app.query_one("#commits", ListView)
            graph = app.query_one("#graph")
            title = lambda: app.query_one("#commitspanel").border_title
            # pressing 3 from another section focuses Commits, no toggle
            await pilot.press("3")
            await pilot.pause(0.001)
            assert app.focused.id == "commits"
            assert commits.display is True and graph.display is False
            assert title() == "[3] Commits"
            # pressing 3 again toggles to the graph view
            await pilot.press("3")
            await pilot.pause(0.001)
            assert app.focused.id == "graph"
            assert commits.display is False and graph.display is True
            assert title() == "[3] Graph"
            content = "\n".join(s.text for s in graph.lines)
            assert "init" in content and "*" in content  # graph line + commit
            # and back
            await pilot.press("3")
            await pilot.pause(0.001)
            assert app.focused.id == "commits"
            assert commits.display is True and graph.display is False
            assert title() == "[3] Commits"
            # j/k scroll the graph while it is shown
            await pilot.press("3")
            await pilot.pause(0.001)
            await pilot.press("j")
            await pilot.pause(0.001)
            assert app.query_one("#graph").scroll_offset.y >= 0

    run(main())


def test_branch_selection_retained_after_switch_and_failed_delete(repo_path, config_env):
    git(repo_path, "checkout", "-q", "feature")
    commit_file(repo_path, "f.txt", "more\n", "unmerged work")  # feature now unmerged
    git(repo_path, "checkout", "-q", "main")

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            branches = app.query_one("#branches", ListView)

            def selected():
                return branches.highlighted_child.branch.name

            def highlighted_flags():
                return [c.highlighted for c in branches.children]

            # switching branches keeps the selection on the branch we switched to
            await pilot.press("2")
            branches.index = 1  # main
            await pilot.pause(0.001)
            await pilot.press("enter")
            await pilot.pause(0.001)
            assert git(repo_path, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() == "main"
            assert selected() == "main"
            assert highlighted_flags() == [False, True]  # visibly highlighted

            # failed safe-delete (unmerged) keeps the selection on that branch
            branches.index = 0  # feature
            await pilot.pause(0.001)
            assert selected() == "feature"
            await pilot.press("d")
            await pilot.pause(0.001)
            assert "feature" in git(repo_path, "branch", "--list").stdout
            assert selected() == "feature"
            assert highlighted_flags() == [True, False]  # still visibly highlighted

            # after a successful force delete, fall back to the current branch
            await pilot.press("D")
            await pilot.pause(0.001)
            await pilot.press("y")
            await pilot.pause(0.001)
            assert "feature" not in git(repo_path, "branch", "--list").stdout
            assert selected() == "main"
            assert highlighted_flags() == [True]

    run(main())


def test_commits_stay_populated_after_merge_and_delete(repo_path, config_env):
    """Regression: merging the selected branch then deleting it must not blank
    the Commits view — the selection must fall back to the current branch."""
    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            commits = app.query_one("#commits", ListView)
            branches = app.query_one("#branches", ListView)

            def subjects():
                return [getattr(i, "commit", None) and i.commit.subject for i in commits.children]

            title = lambda: app.query_one("#commitspanel").border_title
            # main is active and highlighted in Branches; select "feature"
            await pilot.press("2")
            await pilot.pause(0.001)
            assert branches.highlighted_child.branch.name == "main"
            await pilot.press("up")
            await pilot.pause(0.001)
            assert branches.highlighted_child.branch.name == "feature"
            assert title() == "[3] Commits @ feature"
            # merge "feature" into main, then delete the merged branch
            await pilot.press("m")
            await pilot.pause(0.001)
            await pilot.press("d")
            await pilot.pause(0.001)
            assert "feature" not in git(repo_path, "branch", "--list").stdout
            # selection fell back to main and the Commits view shows its commits
            assert branches.highlighted_child.branch.name == "main"
            assert app._branches_selected_name == "main"
            assert subjects() == ["feature work", "init"]
            assert title() == "[3] Commits"

    run(main())


def test_graph_view_updates_like_list_on_merge_delete_and_refresh(repo_path, config_env):
    """Regression: while the Commits panel shows the Graph, it must refresh at the
    same points as the commits list (merge/delete/refresh_all), not only on toggle
    or branch highlight."""
    commit_file(repo_path, "m.txt", "main\n", "main work")  # main diverges from feature

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            commits = app.query_one("#commits", ListView)
            graph = app.query_one("#graph")

            def subjects():
                return [getattr(i, "commit", None) and i.commit.subject for i in commits.children]

            def graph_text():
                return "\n".join(s.text for s in graph.lines)

            title = lambda: app.query_one("#commitspanel").border_title
            # select "feature" in Branches, then switch the Commits section to Graph
            await pilot.press("2")
            await pilot.press("up")  # highlight feature
            await pilot.pause(0.001)
            assert title() == "[3] Commits @ feature"
            await pilot.press("3")
            await pilot.press("3")  # toggle to graph view
            await pilot.pause(0.001)
            assert title() == "[3] Graph @ feature"
            assert "feature work" in graph_text()
            assert "main work" not in graph_text()
            # merge feature into main, then delete the merged branch
            await pilot.press("2")  # back to Branches (feature still highlighted)
            await pilot.pause(0.001)
            await pilot.press("m")
            await pilot.pause(0.001)
            await pilot.press("d")
            await pilot.pause(0.001)
            assert "feature" not in git(repo_path, "branch", "--list").stdout
            # the list updated...
            assert subjects() == ["Merge branch 'feature'", "main work", "feature work", "init"]
            assert title() == "[3] Graph"
            # ...so the visible graph must have too (was stale: still showed feature)
            assert "Merge branch 'feature'" in graph_text()
            assert "main work" in graph_text()
            # an external commit + manual refresh must update the graph as well
            commit_file(repo_path, "b.txt", "two\n", "external commit")
            await pilot.press("r")
            await pilot.pause(0.001)
            assert subjects()[0] == "external commit"
            assert "external commit" in graph_text()

    run(main())


def test_delete_branch_safe_and_force(repo_path, config_env):
    git(repo_path, "checkout", "-q", "feature")
    commit_file(repo_path, "f.txt", "more\n", "more feature work")  # feature now unmerged
    git(repo_path, "checkout", "-q", "main")
    git(repo_path, "branch", "merged")  # points at main: safe to -d

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            branches = app.query_one("#branches", ListView)

            def names():
                return git(repo_path, "branch", "--list").stdout.split()

            # safe delete of a merged branch: "merged" is index 1 (feature, main, merged)
            await pilot.press("2")
            branches.index = 2
            await pilot.pause(0.001)
            assert branches.highlighted_child.branch.name == "merged"
            await pilot.press("d")
            await pilot.pause(0.001)
            assert "merged" not in names()

            # safe delete of unmerged "feature" fails, branch remains
            branches.index = 0
            await pilot.pause(0.001)
            await pilot.press("d")
            await pilot.pause(0.001)
            assert "feature" in names()

            # force delete asks for confirmation; "n" cancels
            await pilot.press("D")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "ConfirmScreen"
            # dialog is centered and shows how to proceed/abort
            assert tuple(app.screen.styles.align) == ("center", "middle")
            label = str(app.screen.query_one("#confirm-label", Label).render())
            assert "[y]es" in label and "[esc] cancel" in label
            await pilot.press("n")
            await pilot.pause(0.001)
            assert "feature" in names()

            # "y" confirms the force delete
            await pilot.press("D")
            await pilot.pause(0.001)
            await pilot.press("y")
            await pilot.pause(0.001)
            assert "feature" not in names()

            # cannot delete the current branch
            branches.index = 0
            await pilot.pause(0.001)
            assert branches.highlighted_child.branch.name == "main"
            await pilot.press("d")
            await pilot.pause(0.001)
            assert "main" in names()

    run(main())


def test_set_default_branch_key(repo_path, config_env):
    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("2")
            # move highlight to "main" (index 1) and set as default
            await pilot.press("down")
            await pilot.press("S")
            await pilot.pause(0.001)
            assert get_default_branch() == "main"
            # switch default to feature
            await pilot.press("up")
            await pilot.press("S")
            await pilot.pause(0.001)
            assert get_default_branch() == "feature"
            assert app.default_branch == "feature"

    run(main())


def test_merge_conflict_flow(repo_path, config_env):
    git(repo_path, "checkout", "-q", "feature")
    commit_file(repo_path, "a.txt", "feature\n", "feature change")
    git(repo_path, "checkout", "-q", "main")
    commit_file(repo_path, "a.txt", "main\n", "main change")

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("2")
            await pilot.press("up")
            await pilot.press("m")  # conflicting merge
            await pilot.pause(0.001)
            mh = subprocess.run(
                ["git", "-C", str(repo_path), "rev-parse", "-q", "--verify", "MERGE_HEAD"],
                capture_output=True,
            )
            assert mh.returncode == 0
            files = app.query_one("#files")
            labels = [i.row_text for i in files.children]
            assert any("a.txt" in l for l in labels)
            await pilot.press("A")  # abort
            await pilot.pause(0.001)
            mh = subprocess.run(
                ["git", "-C", str(repo_path), "rev-parse", "-q", "--verify", "MERGE_HEAD"],
                capture_output=True,
            )
            assert mh.returncode != 0

    run(main())


def test_commit_flow(repo_path, config_env):
    (repo_path / "a.txt").write_text("changed\n")

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("1")
            await pilot.press("a")  # stage all
            await pilot.pause(0.001)
            await pilot.press("c")  # commit
            await pilot.pause(0.001)
            await pilot.press(*"my change")
            await pilot.press("enter")
            await pilot.pause(0.001)
            log = git(repo_path, "log", "-1", "--pretty=%s").stdout.strip()
            assert log == "my change"

    run(main())


def test_commit_without_staged_changes_can_stage_all(repo_path, config_env):
    (repo_path / "a.txt").write_text("changed\n")
    (repo_path / "new.txt").write_text("new\n")

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("1")
            await pilot.press("c")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "ConfirmScreen"
            label = str(app.screen.query_one("#confirm-label", Label).render())
            assert "stage all" in label.lower()

            await pilot.press("y")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "TextPrompt"
            staged = git(repo_path, "diff", "--cached", "--name-only").stdout.splitlines()
            assert set(staged) == {"a.txt", "new.txt"}

            await pilot.press(*"stage everything")
            await pilot.press("enter")
            await pilot.pause(0.001)
            log = git(repo_path, "log", "-1", "--pretty=%s").stdout.strip()
            assert log == "stage everything"
            assert git(repo_path, "status", "--porcelain").stdout == ""

    run(main())


def test_commit_without_staged_changes_decline_cancels(repo_path, config_env):
    (repo_path / "a.txt").write_text("changed\n")
    original_head = git(repo_path, "rev-parse", "HEAD").stdout.strip()

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("1")
            await pilot.press("c")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "ConfirmScreen"

            await pilot.press("n")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "Screen"
            assert git(repo_path, "rev-parse", "HEAD").stdout.strip() == original_head
            assert git(repo_path, "diff", "--cached", "--name-only").stdout == ""
            assert git(repo_path, "status", "--porcelain").stdout == " M a.txt\n"

    run(main())


def test_commit_with_clean_working_tree_shows_message(repo_path, config_env):
    original_head = git(repo_path, "rev-parse", "HEAD").stdout.strip()

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)

            def unexpected_git_action(*args, **kwargs):
                raise AssertionError("a clean tree must not be staged or committed")

            app.repo.stage_all = unexpected_git_action
            app.repo.commit = unexpected_git_action
            await pilot.press("1")
            await pilot.press("c")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "MessageScreen"
            label = str(app.screen.query_one("#message-label", Label).render())
            assert label == "Nothing staged, working tree clean"
            assert app.screen.query_one("#message-label", Label).styles.text_align == "center"
            buttons = list(app.screen.query(Button))
            assert len(buttons) == 1
            assert str(buttons[0].label).strip() == "OK"
            assert buttons[0].variant == "default"
            box_region = app.screen.query_one("#message-box").content_region
            button_region = buttons[0].region
            left_gap = button_region.x - box_region.x
            right_gap = box_region.right - button_region.right
            assert abs(left_gap - right_gap) <= 1

            await pilot.click("#message-ok")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "Screen"
            assert git(repo_path, "rev-parse", "HEAD").stdout.strip() == original_head
            assert git(repo_path, "status", "--porcelain").stdout == ""

    run(main())


def test_commit_prompt_shows_keys_and_footer(repo_path, config_env):
    from textual.widgets import Footer

    (repo_path / "a.txt").write_text("changed\n")

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("1")
            await pilot.press("a")  # stage all
            await pilot.pause(0.001)
            await pilot.press("c")  # commit
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "TextPrompt"
            # dialog is centered and shows how to proceed/abort
            assert tuple(app.screen.styles.align) == ("center", "middle")
            label = str(app.screen.query_one("#prompt-label", Label).render())
            assert "[enter]" in label and "[esc] cancel" in label
            # the modal has its own footer (esc Cancel), not the app's
            assert len(app.screen.query(Footer)) == 1
            # esc cancels without committing
            await pilot.press("escape")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "Screen"
            log = git(repo_path, "log", "-1", "--pretty=%s").stdout.strip()
            assert log == "init"

    run(main())


def test_panel_titles_show_focus_keys(repo_path, config_env):
    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            assert app.query_one("#filespanel").border_title == "[1] Files"
            assert app.query_one("#branchespanel").border_title == "[2] Branches"
            assert app.query_one("#commitspanel").border_title == "[3] Commits"
            assert app.query_one("#diffpanel").border_title.startswith("[4] Diff")
            # numeric keys still work while hidden from the footer
            await pilot.press("2")
            await pilot.pause(0.001)
            assert app.focused.id == "branches"

    run(main())


def test_project_config_branches_first(repo_path, config_env):
    (repo_path / "mygit.toml").write_text('first_panel = "branches"\n')

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            assert app.panel_order == ["branches", "files", "commits", "diff"]
            # branches panel is focused on startup, titled [1], and shown first
            assert app.focused.id == "branches"
            left_ids = [w.id for w in app.query_one("#left").children]
            assert left_ids == ["branchespanel", "filespanel", "commitspanel"]
            assert app.query_one("#branchespanel").border_title == "[1] Branches"
            assert app.query_one("#filespanel").border_title == "[2] Files"
            assert app.query_one("#commitspanel").border_title == "[3] Commits"
            assert app.query_one("#diffpanel").border_title.startswith("[4] Diff")
            # numeric keys follow the configured order
            await pilot.press("2")
            await pilot.pause(0.001)
            assert app.focused.id == "files"
            await pilot.press("1")
            await pilot.pause(0.001)
            assert app.focused.id == "branches"
            # branch actions still work from the branches panel
            await pilot.press("up")  # highlight "feature"
            await pilot.press("enter")
            await pilot.pause(0.001)
            assert git(repo_path, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() == "feature"

    run(main())


def test_navigating_commits_live_updates_diff(repo_path, config_env):
    commit_file(repo_path, "b.txt", "two\n", "second commit")

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            commits = app.repo.commits()
            # clean tree: startup diff is blank while Files is the active panel
            assert app.query_one("#diffpanel").border_title == "[4] Diff"
            await pilot.press("3")
            await pilot.pause(0.001)
            # the latest commit is shown once the Commits panel is active
            assert app.query_one("#diffpanel").border_title == f"[4] Diff: commit {commits[0].short}"
            await pilot.press("j")  # move to the older commit
            await pilot.pause(0.001)
            assert app.query_one("#commits", ListView).index == 1
            assert app.query_one("#diffpanel").border_title == f"[4] Diff: commit {commits[1].short}"
            diff_text = "\n".join(s.text for s in app.query_one("#diff").lines)
            assert "init" in diff_text
            await pilot.press("k")  # and back up
            await pilot.pause(0.001)
            assert app.query_one("#diffpanel").border_title == f"[4] Diff: commit {commits[0].short}"

    run(main())


def test_navigating_files_live_updates_diff(repo_path, config_env):
    (repo_path / "a.txt").write_text("changed\n")  # modified, unstaged
    (repo_path / "b.txt").write_text("new\n")  # untracked

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            files = app.query_one("#files", ListView)
            statuses = app.repo.status()
            assert len(statuses) == 2
            assert [i.row_text for i in files.children] == sorted(s.path for s in statuses)
            assert app.focused.id == "files"
            # startup diff follows the focused Files panel: the selected file
            assert app.query_one("#diffpanel").border_title == (
                f"[4] Diff: file {statuses[0].path} vs HEAD"
            )
            await pilot.press("j")  # highlight the second file
            await pilot.pause(0.001)
            assert files.index == 1
            assert app.query_one("#diffpanel").border_title == (
                f"[4] Diff: file {statuses[1].path} vs HEAD"
            )
            await pilot.press("k")  # back to the first file
            await pilot.pause(0.001)
            assert app.query_one("#diffpanel").border_title == (
                f"[4] Diff: file {statuses[0].path} vs HEAD"
            )
            diff_text = "\n".join(s.text for s in app.query_one("#diff").lines)
            assert "changed" in diff_text
            # arrow keys work too
            await pilot.press("down")
            await pilot.pause(0.001)
            assert app.query_one("#diffpanel").border_title == (
                f"[4] Diff: file {statuses[1].path} vs HEAD"
            )
            await pilot.press("up")
            await pilot.pause(0.001)
            assert app.query_one("#diffpanel").border_title == (
                f"[4] Diff: file {statuses[0].path} vs HEAD"
            )
            # leaving the panel switches the diff; focusing it again restores the file diff
            await pilot.press("2")
            await pilot.press("k")  # branches: highlight feature -> branch diff
            await pilot.pause(0.001)
            assert app.query_one("#diffpanel").border_title == "[4] Diff: main...feature"
            await pilot.press("1")  # back to files -> selected file's diff again
            await pilot.pause(0.001)
            assert app.focused.id == "files"
            assert app.query_one("#diffpanel").border_title == (
                f"[4] Diff: file {statuses[0].path} vs HEAD"
            )

    run(main())


def test_jk_and_arrows_navigate_lists(repo_path, config_env):
    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("2")  # branches: feature, main; current (main) highlighted
            branches = app.query_one("#branches", ListView)
            assert branches.index == 1
            await pilot.press("j")  # clamped at the end
            await pilot.pause(0.001)
            assert branches.index == 1
            await pilot.press("k")
            await pilot.pause(0.001)
            assert branches.index == 0
            await pilot.press("k")  # clamped at the start
            await pilot.pause(0.001)
            assert branches.index == 0
            await pilot.press("down")  # arrow keys still work
            await pilot.pause(0.001)
            assert branches.index == 1
            await pilot.press("up")
            await pilot.pause(0.001)
            assert branches.index == 0

    run(main())


def test_merge_no_ff_via_config(repo_path, tmp_path, monkeypatch):
    monkeypatch.setenv("MYGIT_CONFIG", str(tmp_path / "cfg.json"))
    from mygit.config import set_merge_no_ff

    set_merge_no_ff(True)

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("2")
            await pilot.press("up")
            await pilot.press("m")  # merge feature into main with --no-ff
            await pilot.pause(0.001)
            parents = git(
                repo_path, "rev-list", "--parents", "-n", "1", "HEAD"
            ).stdout.split()
            assert len(parents) == 3  # a real merge commit was created

    run(main())


def test_git_diff_colors_mode(repo_path, tmp_path, monkeypatch):
    monkeypatch.setenv("MYGIT_CONFIG", str(tmp_path / "cfg.json"))
    from mygit.config import set_diff_colors

    set_diff_colors("git")

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            assert app.repo.color is True
            raw = app.repo.diff_branch_vs_default("feature", "main")
            assert "\x1b[" in raw  # ANSI, with color.* slots overridden to theme colors
            await pilot.press("2")
            await pilot.press("k")
            await pilot.pause(0.001)
            title = app.query_one("#diffpanel").border_title
            assert title == "[4] Diff: main...feature"
            content = "\n".join(s.text for s in app.query_one("#diff").lines)
            assert "f.txt" in content  # decoded diff content, not a repr of the decoder
            assert "AnsiDecoder" not in content and "generator" not in content
            # one panel line per diff line, plus a blank line before each
            # `diff --git` file header (ANSI escapes stripped before matching)
            import re as _re
            file_headers = sum(
                1 for l in raw.splitlines()
                if _re.sub(r"\x1b\[[0-9;]*m", "", l).startswith("diff --git")
            )
            assert file_headers >= 1
            assert len(app.query_one("#diff").lines) == len(raw.splitlines()) + file_headers
            # ANSI colors were decoded into styled segments
            strips = app.query_one("#diff").lines
            assert any(
                seg.style is not None for strip in strips for seg in strip._segments
            )

    run(main())


def test_navigating_branches_live_updates_diff(repo_path, config_env):
    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("2")  # current branch main starts highlighted -> blank diff
            await pilot.pause(0.001)
            assert app.query_one("#diffpanel").border_title == "[4] Diff"
            await pilot.press("k")  # highlight feature -> diff vs default branch main
            await pilot.pause(0.001)
            assert app.query_one("#diffpanel").border_title == "[4] Diff: main...feature"
            diff_text = "\n".join(s.text for s in app.query_one("#diff").lines)
            assert "f.txt" in diff_text
            # move to main (the default) -> diff area is blanked
            await pilot.press("j")
            await pilot.pause(0.001)
            assert app.query_one("#diffpanel").border_title == "[4] Diff"
            assert len(app.query_one("#diff").lines) == 0
            # to commits -> commit diff; back to branches -> branch diff restored
            await pilot.press("k")
            await pilot.press("3")
            await pilot.pause(0.001)
            latest = app.query_one("#commits", ListView).children[0].commit  # selected branch's latest
            assert app.query_one("#diffpanel").border_title == f"[4] Diff: commit {latest.short}"
            await pilot.press("2")
            await pilot.pause(0.001)
            assert app.query_one("#diffpanel").border_title == "[4] Diff: main...feature"

    run(main())


def test_branches_first_startup_shows_branch_vs_default_diff(repo_path, config_env):
    (repo_path / "mygit.toml").write_text('first_panel = "branches"\n')
    git(repo_path, "checkout", "-q", "feature")  # current != default (main)

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            # startup runs the same unified routine as always: Branches is the
            # active selection panel and the current branch (feature) is selected
            title = app.query_one("#diffpanel").border_title
            assert title == "[4] Diff: main...feature", title
            diff_text = "\n".join(s.text for s in app.query_one("#diff").lines)
            assert "f.txt" in diff_text  # feature's change vs main
            assert app.query_one("#diff-toolbar").display is True
            assert len(app._diff_file_lines) == 1
            assert app.query_one("#difffile-label", Static).content == "Files: 1 of 1"
            assert app.query_one("#difffile-name", Static).content == "f.txt"
            # focusing the commits panel switches back to the latest commit diff
            await pilot.press("3")
            await pilot.pause(0.001)
            latest = app.repo.commits()[0]
            assert app.query_one("#diffpanel").border_title == f"[4] Diff: commit {latest.short}"

    run(main())


def test_branches_first_on_default_branch_shows_blank_diff(repo_path, config_env):
    (repo_path / "mygit.toml").write_text('first_panel = "branches"\n')
    # still on main == default branch: no branch-vs-default diff, so blank

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            assert app.query_one("#diffpanel").border_title == "[4] Diff"
            assert not app.query_one("#diff").lines

    run(main())


def test_default_order_startup_clean_tree_shows_blank_diff(repo_path, config_env):
    git(repo_path, "checkout", "-q", "feature")  # off default, but files-first

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            # clean working tree: Files is active but has no file -> blank diff
            assert app.focused.id == "files"
            assert app.query_one("#diffpanel").border_title == "[4] Diff"
            assert not app.query_one("#diff").lines
            # selecting the Commits panel brings the commit diff up
            await pilot.press("3")
            await pilot.pause(0.001)
            latest = app.repo.commits()[0]
            assert app.query_one("#diffpanel").border_title == f"[4] Diff: commit {latest.short}"

    run(main())


def test_default_order_files_first(repo_path, config_env):
    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            assert app.panel_order == ["files", "branches", "commits", "diff"]
            assert app.focused.id == "files"
            left_ids = [w.id for w in app.query_one("#left").children]
            assert left_ids == ["filespanel", "branchespanel", "commitspanel"]

    run(main())


def test_left_column_scales_with_terminal_width(repo_path, config_env):
    async def check(width, height, min_left):
        app = MygitApp(str(repo_path))
        async with app.run_test(size=(width, height)) as pilot:
            await pilot.pause(0.001)
            left = app.query_one("#left").outer_size.width
            assert left >= min_left, f"{width}x{height}: left={left} < {min_left}"
            await pilot.press("q")

    async def main():
        await check(220, 60, 80)  # full-HD-ish terminal: left gets ~42%
        await check(80, 24, 34)  # small terminal: min-width floor

    run(main())


def test_help_is_a_two_column_table():
    from rich.table import Table

    from mygit.app import build_help_table

    table = build_help_table()
    assert isinstance(table, Table)
    assert len(table.columns) == 2  # Key | Action: descriptions wrap in their own column
    assert table.columns[0].no_wrap  # keys never wrap
    assert len(table.rows) > 10


def test_help_screen_opens_and_closes(repo_path, config_env):
    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("?")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "HelpScreen"
            await pilot.press("q")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "Screen"

    run(main())


def test_window_title_defaults_to_mygit(repo_path, config_env):
    app = MygitApp(str(repo_path))
    assert app.title == "mygit"


def test_window_title_folder_placeholder(repo_path, config_env):
    set_title("mygit: {folder}")
    app = MygitApp(str(repo_path))
    assert app.title == "mygit: repo"


def test_window_title_strips_escape_chars(repo_path, config_env):
    set_title("bad\x1b]0;evil\x07title")
    app = MygitApp(str(repo_path))
    assert app.title == "bad]0;eviltitle"
    assert "\x1b" not in app.title and "\x07" not in app.title


def test_file_glyph_modes():
    glyph = MygitApp._file_glyph
    # nerd font glyphs
    assert glyph("M ", "nerd") == ("\u25cf", "success")  # staged modification
    assert glyph(" M", "nerd") == ("\u25cb", "warning")  # unstaged modification
    assert glyph("A ", "nerd") == ("\u271a", "success")  # added
    assert glyph("??", "nerd") == ("?", "primary")  # untracked
    assert glyph("D ", "nerd") == ("\u2716", "success")  # staged deletion
    assert glyph(" D", "nerd") == ("\u2716", "error")  # unstaged deletion
    assert glyph("R ", "nerd") == ("\u21c4", "success")  # renamed
    assert glyph("UU", "nerd") == ("\uf071", "bold error")  # conflict
    # ascii fallback: single letters
    assert glyph("M ", "ascii") == ("M", "success")
    assert glyph(" M", "ascii") == ("m", "warning")
    assert glyph("??", "ascii") == ("?", "primary")
    assert glyph("UU", "ascii") == ("!", "bold error")
    # off: no icon
    assert glyph("M ", "off") == ("", "")
    assert glyph("??", "off") == ("", "")


def test_files_panel_shows_status_icons(repo_path, config_env):
    (repo_path / "a.txt").write_text("changed\n")  # modified, unstaged
    (repo_path / "b.txt").write_text("new\n")  # untracked
    git(repo_path, "add", "a.txt")  # staged modification

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            files = app.query_one("#files", ListView)
            rows = [i.row_text for i in files.children]
            assert rows == ["a.txt", "b.txt"]
            labels = [getattr(i.query_one(Label), "_Static__content") for i in files.children]
            assert labels[0].plain == "\u25cf a.txt"  # staged: filled circle
            variables = app.get_css_variables()
            assert labels[0].spans[0].style == variables["success"]
            assert labels[1].plain == "? b.txt"  # untracked: question mark
            assert labels[1].spans[0].style == variables["primary"]

    run(main())


def test_files_panel_icons_off(repo_path, config_env):
    from mygit.config import set_file_icons

    set_file_icons("off")
    (repo_path / "a.txt").write_text("changed\n")

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            files = app.query_one("#files", ListView)
            label = getattr(files.children[0].query_one(Label), "_Static__content")
            assert label.plain == "a.txt"
            assert not label.spans

    run(main())


def test_files_sorted_by_path_not_status(repo_path, config_env):
    """Rows follow path order only: git's porcelain output groups staged /
    unstaged / untracked files, which would move rows as files are staged."""
    (repo_path / "a.txt").write_text("changed\n")  # unstaged modification
    (repo_path / "alpha.txt").write_text("new\n")  # untracked
    (repo_path / "zeta.txt").write_text("new\n")
    git(repo_path, "add", "zeta.txt")  # staged addition

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            files = app.query_one("#files", ListView)
            # git status order would be zeta.txt (staged), a.txt (unstaged),
            # alpha.txt (untracked); the panel sorts purely by path
            assert [i.row_text for i in files.children] == [
                "a.txt",
                "alpha.txt",
                "zeta.txt",
            ]

    run(main())


def test_staging_sweeps_with_repeated_space(repo_path, config_env):
    """Staging keeps every row put, never resets the selection to the top, and
    advances to the next file below that still needs staging."""
    (repo_path / "a.txt").write_text("changed\n")  # unstaged modification
    (repo_path / "b.txt").write_text("new\n")  # untracked
    (repo_path / "c.txt").write_text("new\n")  # untracked

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("1")  # focus Files
            files = app.query_one("#files", ListView)
            rows = [i.row_text for i in files.children]
            assert rows == ["a.txt", "b.txt", "c.txt"]
            assert files.index == 0

            await pilot.press("space")  # stage a.txt -> advance to b.txt
            await pilot.pause(0.1)
            assert [i.row_text for i in files.children] == rows  # rows never move
            assert files.index == 1
            assert files.highlighted_child.row_text == "b.txt"
            staged = git(repo_path, "diff", "--cached", "--name-only").stdout.splitlines()
            assert staged == ["a.txt"]
            # the Diff panel follows the auto-advanced selection
            assert app.query_one("#diffpanel").border_title == (
                "[4] Diff: file b.txt vs HEAD"
            )

            await pilot.press("space")  # stage b.txt -> advance to c.txt
            await pilot.pause(0.1)
            assert files.index == 2
            assert files.highlighted_child.row_text == "c.txt"

            await pilot.press("space")  # stage c.txt -> nothing below: stay put
            await pilot.pause(0.1)
            assert files.index == 2
            assert files.highlighted_child.row_text == "c.txt"
            assert [i.row_text for i in files.children] == rows
            staged = git(repo_path, "diff", "--cached", "--name-only").stdout.splitlines()
            assert staged == ["a.txt", "b.txt", "c.txt"]
            status = git(repo_path, "status", "--porcelain").stdout.splitlines()
            assert status == ["M  a.txt", "A  b.txt", "A  c.txt"]

    run(main())


def test_unstaging_sweeps_with_repeated_space(repo_path, config_env):
    """Symmetrically, unstaging advances to the next staged file below."""
    (repo_path / "a.txt").write_text("changed\n")
    (repo_path / "b.txt").write_text("new\n")
    (repo_path / "c.txt").write_text("new\n")
    git(repo_path, "add", "-A")  # everything staged

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("1")  # focus Files
            files = app.query_one("#files", ListView)
            rows = [i.row_text for i in files.children]
            assert rows == ["a.txt", "b.txt", "c.txt"]

            await pilot.press("space")  # unstage a.txt -> advance to b.txt
            await pilot.pause(0.1)
            assert files.index == 1
            assert files.highlighted_child.row_text == "b.txt"
            assert [i.row_text for i in files.children] == rows

            await pilot.press("space")  # unstage b.txt -> advance to c.txt
            await pilot.pause(0.1)
            assert files.index == 2
            assert files.highlighted_child.row_text == "c.txt"

            await pilot.press("space")  # unstage c.txt -> nothing below: stay
            await pilot.pause(0.1)
            assert files.index == 2
            assert files.highlighted_child.row_text == "c.txt"
            assert [i.row_text for i in files.children] == rows
            assert git(repo_path, "diff", "--cached", "--name-only").stdout == ""
            status = git(repo_path, "status", "--porcelain").stdout.splitlines()
            assert status == [" M a.txt", "?? b.txt", "?? c.txt"]

    run(main())


def test_stage_all_and_unstage_all_preserve_selection(repo_path, config_env):
    """a / u rebuild the list but keep the highlight on the same file."""
    (repo_path / "a.txt").write_text("changed\n")
    (repo_path / "b.txt").write_text("new\n")
    (repo_path / "c.txt").write_text("new\n")

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("1")  # focus Files
            files = app.query_one("#files", ListView)
            await pilot.press("j")  # select b.txt
            await pilot.pause(0.001)
            assert files.highlighted_child.row_text == "b.txt"

            await pilot.press("a")  # stage all
            await pilot.pause(0.1)
            assert files.index == 1
            assert files.highlighted_child.row_text == "b.txt"
            staged = git(repo_path, "diff", "--cached", "--name-only").stdout.splitlines()
            assert staged == ["a.txt", "b.txt", "c.txt"]

            await pilot.press("u")  # unstage all
            await pilot.pause(0.1)
            assert files.index == 1
            assert files.highlighted_child.row_text == "b.txt"
            assert git(repo_path, "diff", "--cached", "--name-only").stdout == ""

    run(main())


def test_toggle_stages_predicate():
    """Space stages unstaged/untracked/conflicted files, unstages staged ones,
    and is a no-op for statuses it does not handle (e.g. unstaged typechange)."""
    ts = MygitApp._toggle_stages
    assert ts("??") is True  # untracked
    assert ts(" M") is True  # unstaged modification
    assert ts(" D") is True  # unstaged deletion
    assert ts("UU") is True  # conflict: staging marks it resolved
    assert ts("AA") is True
    assert ts("DD") is True
    assert ts("M ") is False  # staged modification
    assert ts("A ") is False  # staged addition
    assert ts("MM") is False  # staged + unstaged: space unstages
    assert ts("T ") is False  # staged typechange
    assert ts(" T") is None  # unstaged typechange: no-op


def test_ctrl_z_suspends_app(repo_path, config_env, monkeypatch):
    calls = []
    monkeypatch.setattr(MygitApp, "action_suspend_process", lambda self: calls.append(1))

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("ctrl+z")
            await pilot.pause(0.001)
            assert calls == [1]

    run(main())


@pytest.fixture
def master_repo_path(tmp_path):
    """A repo whose branches are master (current) + feature — no local 'main',
    so the configured default branch ('main') resolves nowhere."""
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "master", ".")
    git(r, "config", "user.email", "t@t")
    git(r, "config", "user.name", "t")
    commit_file(r, "a.txt", "one\n", "init")
    git(r, "checkout", "-qb", "feature")
    commit_file(r, "f.txt", "feat\n", "feature work")
    git(r, "checkout", "-q", "master")
    return r


def test_refresh_racing_branch_selection_keeps_diff(repo_path, config_env):
    # regression: a refresh (e.g. background fetch completing) rebuilding the
    # Branches list must not leave the Diff panel stale/blank
    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.press("2")
            await pilot.pause(0.001)
            await pilot.press("k")  # highlight "feature"; the Highlighted event is queued
            app.refresh_all()  # races the queued event, as a fetch completion would
            await pilot.pause(0.001)
            assert app.query_one("#diffpanel").border_title == "[4] Diff: main...feature"
            # a plain refresh with the selection retained keeps the diff too
            app.refresh_all()
            await pilot.pause(0.001)
            assert app.query_one("#diffpanel").border_title == "[4] Diff: main...feature"
            diff_text = "\n".join(s.text for s in app.query_one("#diff").lines)
            assert "f.txt" in diff_text

    run(main())


def test_diff_scroll_kept_when_content_unchanged_reset_when_changed(repo_path, config_env):
    commit_file(repo_path, "big.txt", "x\n" * 200, "big file on main")
    git(repo_path, "checkout", "-q", "feature")
    commit_file(repo_path, "big2.txt", "y\n" * 200, "big file on feature")
    git(repo_path, "checkout", "-q", "main")

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.press("2")
            await pilot.press("k")  # feature -> multi-file diff
            await pilot.pause(0.001)
            diff = app.query_one("#diff")
            diff.scroll_to(y=5, animate=False)
            await pilot.pause(0.001)
            assert int(diff.scroll_offset.y) == 5
            app.refresh_all()  # same content after refresh: scroll preserved
            await pilot.pause(0.001)
            assert int(diff.scroll_offset.y) == 5
            await pilot.press("3")  # Commits: different content -> scroll reset
            await pilot.pause(0.001)
            assert int(diff.scroll_offset.y) == 0
            assert app.query_one("#diffpanel").border_title.startswith("[4] Diff: commit")

    run(main())


def test_g_opens_fullscreen_modal_and_leaves_diff_panel_locked(repo_path, config_env):
    git(repo_path, "checkout", "-q", "feature")  # current != default, so g has content

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("2")
            await pilot.pause(0.001)
            panel_title = app.query_one("#diffpanel").border_title
            assert panel_title == "[4] Diff: main...feature"
            await pilot.press("g")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "DiffModalScreen"
            modal_text = "\n".join(s.text for s in app.screen.query_one("#modal-diff").lines)
            assert "f.txt" in modal_text
            # the Diff panel is untouched by the ad-hoc diff
            assert app.query_one("#diffpanel").border_title == panel_title
            await pilot.press("q")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "Screen"

    run(main())


def test_d_in_commits_opens_fullscreen_modal(repo_path, config_env):
    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("3")
            await pilot.pause(0.001)
            panel_title = app.query_one("#diffpanel").border_title
            await pilot.press("d")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "DiffModalScreen"
            assert "..HEAD" in app.screen._title
            assert app.query_one("#diffpanel").border_title == panel_title
            await pilot.press("escape")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "Screen"

    run(main())


def test_y_in_commits_yanks_commit_id(repo_path, config_env, monkeypatch):
    yanked = []
    monkeypatch.setattr(
        MygitApp, "copy_to_clipboard", lambda self, text: yanked.append(text)
    )

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("3")  # focus commits
            await pilot.pause(0.001)
            await pilot.press("y")
            await pilot.pause(0.001)
            head = git(repo_path, "rev-parse", "HEAD").stdout.strip()
            assert yanked == [head]
            log_text = "\n".join(s.text for s in app.query_one("#log").lines)
            assert "yanked" in log_text

    run(main())


def test_y_outside_commits_does_not_yank(repo_path, config_env, monkeypatch):
    yanked = []
    monkeypatch.setattr(
        MygitApp, "copy_to_clipboard", lambda self, text: yanked.append(text)
    )

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("1")  # focus files, not commits
            await pilot.pause(0.001)
            await pilot.press("y")
            await pilot.pause(0.001)
            assert yanked == []

    run(main())


def test_missing_default_branch_popup_set_writes_project_config(master_repo_path, config_env):
    from textual.widgets import Input

    async def main():
        app = MygitApp(str(master_repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "DefaultBranchScreen"
            # prepopulated with 'master' (the common default that exists locally)
            assert app.screen.query_one("#default-branch-input", Input).value == "master"
            await pilot.press("enter")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "Screen"
            assert app.default_branch == "master"
            content = (master_repo_path / "mygit.toml").read_text()
            assert 'default_branch = "master"' in content
            # branch-vs-default diffs work now
            await pilot.press("2")
            await pilot.press("k")  # highlight feature
            await pilot.pause(0.001)
            assert app.query_one("#diffpanel").border_title == "[4] Diff: master...feature"

    run(main())


def test_missing_default_branch_popup_decline_quits(master_repo_path, config_env):
    async def main():
        app = MygitApp(str(master_repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "DefaultBranchScreen"
            await pilot.press("escape")
            await pilot.pause(0.001)
            assert not (master_repo_path / "mygit.toml").exists()

    run(main())


def test_empty_repo_skips_default_branch_popup(tmp_path, config_env):
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "main", ".")
    git(r, "config", "user.email", "t@t")
    git(r, "config", "user.name", "t")

    async def main():
        app = MygitApp(str(r))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "Screen"  # no popup
            assert app.query_one("#diffpanel").border_title == "[4] Diff"

    run(main())


def test_default_branch_resolves_via_remote_tracking_ref(master_repo_path, tmp_path, config_env):
    # give the repo an origin whose main exists only as a remote-tracking ref
    other = tmp_path / "other"
    other.mkdir()
    git(other, "init", "-q", "-b", "main", ".")
    git(other, "config", "user.email", "t@t")
    git(other, "config", "user.name", "t")
    commit_file(other, "a.txt", "one\n", "init")
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    git(other, "remote", "add", "origin", str(remote))
    git(other, "push", "-q", "origin", "main")
    git(master_repo_path, "remote", "add", "origin", str(remote))
    git(master_repo_path, "fetch", "-q", "origin")

    async def main():
        app = MygitApp(str(master_repo_path))
        async with app.run_test() as pilot:
            await pilot.pause()
            # origin/main exists -> no popup, and diffs use the tracking ref
            assert app.screen.__class__.__name__ == "Screen"
            await pilot.press("2")
            await pilot.press("k")  # highlight feature
            await pilot.pause()
            assert app.query_one("#diffpanel").border_title == "[4] Diff: origin/main...feature"
            diff_text = "\n".join(s.text for s in app.query_one("#diff").lines)
            assert "f.txt" in diff_text

    run(main())


def test_resolve_style_semantic_tokens(repo_path, config_env):
    app = MygitApp(str(repo_path))
    variables = app.get_css_variables()
    # semantic tokens resolve to the active theme's hex colors
    assert app._resolve_style("success") == variables["success"]
    assert app._resolve_style("bold error") == f"bold {variables['error']}"
    assert app._resolve_style("warning") == variables["warning"]
    # non-semantic tokens pass through unchanged
    assert app._resolve_style("green") == "green"  # literal Rich color
    assert app._resolve_style("#ff0000") == "#ff0000"
    assert app._resolve_style("dim") == "dim"
    assert app._resolve_style("") == ""


def test_diff_theme_built_from_textual_theme(repo_path, config_env):
    from pygments.token import Token
    from rich.color import Color

    app = MygitApp(str(repo_path))
    variables = app.get_css_variables()
    theme = app._diff_theme()
    assert theme.get_style_for_token(Token.Generic.Inserted).color == Color.parse(
        variables["success"]
    )
    assert theme.get_style_for_token(Token.Generic.Deleted).color == Color.parse(
        variables["error"]
    )
    heading = theme.get_style_for_token(Token.Generic.Heading)
    assert heading.color == Color.parse(variables["primary"]) and heading.bold
    subheading = theme.get_style_for_token(Token.Generic.Subheading)
    assert subheading.color == Color.parse(variables["accent"]) and subheading.bold
    # no hardcoded background (Rich's default monokai theme paints one)
    background = theme.get_background_style()
    assert background.color is None and background.bgcolor is None


def test_theme_mode_diff_panel_uses_theme_colors(repo_path, config_env):
    from rich.color import Color
    from textual.widgets import RichLog

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            log = app.query_one("#diff", RichLog)
            app._render_diff(
                log,
                "diff --git a/f.txt b/f.txt\n"
                "--- a/f.txt\n"
                "+++ b/f.txt\n"
                "@@ -1 +1 @@\n"
                "-old\n"
                "+new\n",
            )
            await pilot.pause(0.001)
            variables = app.get_css_variables()
            seen = {}
            for strip in log.lines:
                for seg in strip._segments:
                    if seg.style is not None:
                        # no hardcoded (monokai) background anywhere
                        assert seg.style.bgcolor is None
                        if seg.text.strip() and seg.style.color is not None:
                            seen.setdefault(seg.text.strip(), seg.style.color)
            assert seen["+new"] == Color.parse(variables["success"])
            assert seen["-old"] == Color.parse(variables["error"])
            assert seen["@@ -1 +1 @@"] == Color.parse(variables["accent"])
            assert seen["diff --git a/f.txt b/f.txt"] == Color.parse(variables["primary"])

    run(main())


def test_git_mode_overrides_use_theme_colors(repo_path, config_env):
    from mygit.config import set_diff_colors

    set_diff_colors("git")
    app = MygitApp(str(repo_path))
    variables = app.get_css_variables()
    assert app.repo.color_overrides == {
        "color.diff.old": variables["error"],
        "color.diff.new": variables["success"],
        "color.diff.meta": variables["primary"],
        "color.diff.frag": variables["accent"],
        "color.diff.commit": variables["accent"],
    }
    # git emits the theme's success color as an ANSI truecolor sequence
    hex_new = variables["success"].lstrip("#")
    r, g, b = (int(hex_new[i : i + 2], 16) for i in (0, 2, 4))
    raw = app.repo.diff_branch_vs_default("feature", "main")
    assert f"38;2;{r};{g};{b}" in raw


def test_unique_commit_color_literal_rich_color_still_works(repo_path, config_env):
    import json

    config_env.write_text(json.dumps({"unique_commit_color": "magenta"}))

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("2")
            await pilot.press("k")  # highlight "feature"
            await pilot.pause(0.001)
            commits = app.query_one("#commits", ListView)
            by_subject = {i.commit.subject: i for i in commits.children}
            styles = {
                str(span.style)
                for span in by_subject["feature work"].children[0].render().spans
            }
            assert "magenta" in styles

    run(main())


def _segment_colors(log):
    """Map stripped segment text -> rich Color for a RichLog's rendered lines."""
    seen = {}
    for strip in log.lines:
        for seg in strip._segments:
            if seg.text.strip() and seg.style is not None and seg.style.color is not None:
                seen.setdefault(seg.text.strip(), seg.style.color)
    return seen


def test_theme_switch_rerenders_diff_and_log(repo_path, config_env):
    from rich.color import Color
    from textual.widgets import RichLog

    (repo_path / "a.txt").write_text("changed\n")  # unstaged modification

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            diff = app.query_one("#diff", RichLog)
            old = app.get_css_variables()
            assert _segment_colors(diff)["+changed"] == Color.parse(old["success"])

            app._log("theme switch test", "success")
            app.theme = "nord"
            await pilot.pause(0.001)
            await pilot.pause(0.001)
            await pilot.pause(0.001)

            new = app.get_css_variables()
            assert new["success"] != old["success"]
            # diff re-rendered with the new theme's colors
            colors = _segment_colors(diff)
            assert colors["+changed"] == Color.parse(new["success"])
            assert Color.parse(old["success"]) not in colors.values()
            # log history re-resolved too
            log = app.query_one("#log", RichLog)
            log_text = "\n".join(s.text for s in log.lines)
            assert "theme switch test" in log_text
            assert _segment_colors(log)["theme switch test"] == Color.parse(new["success"])

    run(main())


def test_theme_switch_preserves_selection_and_updates_lists(repo_path, config_env):
    (repo_path / "b.txt").write_text("new\n")  # untracked

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("2")  # branches panel
            await pilot.press("k")  # highlight "feature"
            await pilot.pause(0.001)
            branches = app.query_one("#branches", ListView)
            assert branches.highlighted_child.branch.name == "feature"

            old = app.get_css_variables()
            app.theme = "nord"
            await pilot.pause(0.001)
            await pilot.pause(0.001)
            await pilot.pause(0.001)

            new = app.get_css_variables()
            # selection survived the refresh
            assert branches.highlighted_child.branch.name == "feature"
            # commits panel re-resolved the unique-commit highlight
            commits = app.query_one("#commits", ListView)
            by_subject = {i.commit.subject: i for i in commits.children}
            styles = {
                str(span.style)
                for span in by_subject["feature work"].children[0].render().spans
            }
            assert new["success"] in styles
            assert old["success"] not in styles
            # files panel icons re-resolved
            files = app.query_one("#files", ListView)
            labels = [getattr(i.query_one(Label), "_Static__content") for i in files.children]
            untracked = next(l for l in labels if l.plain.endswith("b.txt"))
            assert untracked.spans[0].style == new["primary"]

    run(main())


def test_theme_switch_rerenders_modal_diff_and_help(repo_path, config_env):
    from rich.color import Color
    from textual.widgets import RichLog, Static

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("2")  # branches panel
            await pilot.press("k")  # highlight "feature"
            await pilot.press("enter")  # switch to it
            await pilot.pause(0.001)
            await pilot.press("g")  # ad-hoc diff vs default -> modal
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "DiffModalScreen"
            modal_log = app.screen.query_one("#modal-diff", RichLog)
            old = app.get_css_variables()
            assert _segment_colors(modal_log)["+feat"] == Color.parse(old["success"])

            app.theme = "nord"
            await pilot.pause(0.001)
            await pilot.pause(0.001)
            await pilot.pause(0.001)
            new = app.get_css_variables()
            assert _segment_colors(modal_log)["+feat"] == Color.parse(new["success"])
            await pilot.press("q")  # close modal
            await pilot.pause(0.001)

            await pilot.press("?")  # help screen
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "HelpScreen"
            table = app.screen.query_one("#help-box", Static).content
            assert table.columns[0].style == f"bold {new['primary']}"
            app.theme = "textual-dark"
            await pilot.pause(0.001)
            await pilot.pause(0.001)
            await pilot.pause(0.001)
            table = app.screen.query_one("#help-box", Static).content
            assert table.columns[0].style == (
                f"bold {app.get_css_variables()['primary']}"
            )
            await pilot.press("q")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "Screen"

    run(main())


def test_startup_applies_configured_theme(repo_path, config_env):
    import json

    config_env.write_text(json.dumps({"theme": "nord"}))
    app = MygitApp(str(repo_path))
    assert app.theme == "nord"
    assert app._startup_theme == "nord"

    async def main():
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            assert app.theme == "nord"

    run(main())


def test_startup_unknown_theme_falls_back_with_warning(repo_path, config_env):
    import json
    from textual.widgets import RichLog

    config_env.write_text(json.dumps({"theme": "no-such-theme"}))

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            assert app.theme != "no-such-theme"
            assert app.theme == app._startup_theme
            log_text = "\n".join(s.text for s in app.query_one("#log", RichLog).lines)
            assert "unknown theme 'no-such-theme'" in log_text

    run(main())


def test_quit_without_theme_change_exits_directly(repo_path, config_env):
    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("q")
            assert app._exit  # no prompt: exit happened immediately

    run(main())


def test_quit_no_prompt_when_theme_returned_to_startup(repo_path, config_env):
    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            app.theme = "nord"
            await pilot.pause(0.001)
            app.theme = app._startup_theme
            await pilot.pause(0.001)
            await pilot.press("q")
            assert app._exit  # net-zero change: no prompt

    run(main())


def test_quit_prompt_save_theme_to_user(repo_path, config_env):
    import json

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            app.theme = "nord"
            await pilot.pause(0.001)
            await pilot.press("q")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "SaveThemeScreen"
            # no project override in this repo: no removal disclosed
            label = app.screen.query_one("#confirm-label", Label)
            assert "override" not in str(getattr(label, "_Static__content"))
            await pilot.press("u")
            await pilot.pause(0.001)
        # app has exited; the user config now carries the theme
        assert json.loads(config_env.read_text())["theme"] == "nord"

    run(main())


def test_quit_prompt_save_theme_to_project(repo_path, config_env):
    import json

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            app.theme = "nord"
            await pilot.pause(0.001)
            await pilot.press("q")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "SaveThemeScreen"
            await pilot.press("p")
            await pilot.pause(0.001)
        toml = repo_path / "mygit.toml"
        assert toml.exists()
        assert 'theme = "nord"' in toml.read_text()
        # user config untouched
        assert not config_env.exists() or "theme" not in json.loads(config_env.read_text())

    run(main())


def test_quit_prompt_dont_save(repo_path, config_env):
    import json

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            app.theme = "nord"
            await pilot.pause(0.001)
            await pilot.press("q")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "SaveThemeScreen"
            await pilot.press("n")
            await pilot.pause(0.001)
        assert not (repo_path / "mygit.toml").exists()
        assert not config_env.exists() or "theme" not in json.loads(config_env.read_text())

    run(main())


def test_ctrl_q_also_prompts_and_escape_dont_save(repo_path, config_env):
    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            app.theme = "nord"
            await pilot.pause(0.001)
            await pilot.press("ctrl+q")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "SaveThemeScreen"
            await pilot.press("escape")
            await pilot.pause(0.001)
            assert app._exit

    run(main())


def test_quit_prompt_user_save_removes_project_override(repo_path, config_env):
    import json

    # project-level theme override exists (and wins at startup)
    (repo_path / "mygit.toml").write_text('default_branch = "main"\ntheme = "gruvbox"\n')

    async def main():
        app = MygitApp(str(repo_path))
        assert app.theme == "gruvbox"
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            app.theme = "nord"
            await pilot.pause(0.001)
            await pilot.press("q")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "SaveThemeScreen"
            # the prompt discloses the removal of the project override
            label = app.screen.query_one("#confirm-label", Label)
            content = str(getattr(label, "_Static__content"))
            assert "removes this project's 'gruvbox' override" in content
            await pilot.press("u")
            await pilot.pause(0.001)
        # user config saved...
        assert json.loads(config_env.read_text())["theme"] == "nord"
        # ...and the project override removed, other keys preserved
        text = (repo_path / "mygit.toml").read_text()
        assert "theme" not in text
        assert 'default_branch = "main"' in text

    run(main())


def test_vim_page_keys_page_the_focused_diff_panel(repo_path, config_env):
    # long uncommitted change so the diff overflows the panel
    (repo_path / "a.txt").write_text("line\n" * 200)

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            diff = app.query_one("#diff")
            height = diff.scrollable_content_region.height
            assert diff.max_scroll_y > 2 * height  # enough content to page through

            # keys do nothing to the diff while a list panel is focused
            await pilot.press("1")
            await pilot.pause(0.001)
            await pilot.press("ctrl+f")
            await pilot.pause(0.001)
            assert int(diff.scroll_offset.y) == 0

            await pilot.press("4")  # focus the Diff panel
            await pilot.pause(0.001)
            await pilot.press("ctrl+f")
            await pilot.pause(0.001)
            assert int(diff.scroll_offset.y) == height
            await pilot.press("ctrl+f")
            await pilot.pause(0.001)
            assert int(diff.scroll_offset.y) == 2 * height
            await pilot.press("ctrl+b")
            await pilot.pause(0.001)
            assert int(diff.scroll_offset.y) == height
            await pilot.press("ctrl+b")
            await pilot.pause(0.001)
            assert int(diff.scroll_offset.y) == 0

            # PgDn/PgUp page the same panel by the same amount
            await pilot.press("pagedown")
            await pilot.wait_for_animation()
            assert int(diff.scroll_offset.y) == height
            await pilot.press("pageup")
            await pilot.wait_for_animation()
            assert int(diff.scroll_offset.y) == 0

            # paging clamps at the bottom instead of overshooting
            diff.scroll_to(y=diff.max_scroll_y, animate=False)
            await pilot.pause(0.001)
            await pilot.press("ctrl+f")
            await pilot.pause(0.001)
            assert int(diff.scroll_offset.y) == int(diff.max_scroll_y)

    run(main())


def test_vim_page_keys_page_the_focused_list_only(repo_path, config_env):
    # many commits, each with a long diff, so both the Commits list and the
    # diff panel overflow their panels
    for i in range(40):
        commit_file(repo_path, "a.txt", f"line {i}\n" * 100, f"commit {i}")

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("3")  # focus Commits; diff follows the selected commit
            await pilot.pause(0.001)
            commits = app.query_one("#commits", ListView)
            diff = app.query_one("#diff")
            assert diff.max_scroll_y > 0

            # page the diff down first, then move focus to the list
            await pilot.press("4")
            await pilot.pause(0.001)
            await pilot.press("ctrl+f")
            await pilot.pause(0.001)
            diff_y = int(diff.scroll_offset.y)
            assert diff_y > 0

            await pilot.press("3")  # back to the Commits list (no view toggle)
            await pilot.pause(0.001)
            assert app.focused.id == "commits"
            assert int(diff.scroll_offset.y) == diff_y  # same content: scroll kept

            height = commits.scrollable_content_region.height
            assert commits.max_scroll_y > height
            highlighted = commits.highlighted_child
            await pilot.press("ctrl+f")
            await pilot.pause(0.001)
            assert int(commits.scroll_offset.y) == height
            assert commits.highlighted_child is highlighted  # paging scrolls, like PgDn
            assert int(diff.scroll_offset.y) == diff_y  # only the active panel pages

            await pilot.press("ctrl+b")
            await pilot.pause(0.001)
            assert int(commits.scroll_offset.y) == 0
            assert int(diff.scroll_offset.y) == diff_y

    run(main())


def test_vim_page_keys_page_the_graph_view(repo_path, config_env):
    for i in range(40):
        commit_file(repo_path, "a.txt", f"line {i}\n", f"commit {i}")

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("3")
            await pilot.press("3")  # toggle to the Graph view
            await pilot.pause(0.001)
            graph = app.query_one("#graph")
            assert app.focused.id == "graph"
            height = graph.scrollable_content_region.height
            assert graph.max_scroll_y > height
            await pilot.press("ctrl+f")
            await pilot.pause(0.001)
            assert int(graph.scroll_offset.y) == height
            await pilot.press("ctrl+b")
            await pilot.pause(0.001)
            assert int(graph.scroll_offset.y) == 0

    run(main())


def test_vim_page_keys_page_the_fullscreen_diff_modal(repo_path, config_env):
    git(repo_path, "checkout", "-q", "feature")  # current != default, so g has content
    commit_file(repo_path, "big.txt", "line\n" * 200, "big change")

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            await pilot.press("2")
            await pilot.press("g")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "DiffModalScreen"
            modal = app.screen.query_one("#modal-diff")
            height = modal.scrollable_content_region.height
            assert modal.max_scroll_y > 2 * height
            diff = app.query_one("#diff")
            diff_y = int(diff.scroll_offset.y)

            await pilot.press("ctrl+f")
            await pilot.pause(0.001)
            assert int(modal.scroll_offset.y) == height
            await pilot.press("ctrl+f")
            await pilot.pause(0.001)
            assert int(modal.scroll_offset.y) == 2 * height
            await pilot.press("ctrl+b")
            await pilot.pause(0.001)
            assert int(modal.scroll_offset.y) == height
            # the Diff panel behind the modal is untouched
            assert int(diff.scroll_offset.y) == diff_y

            await pilot.press("escape")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "Screen"

    run(main())


def test_vim_page_keys_ignore_non_scrollable_focus(repo_path, config_env):
    (repo_path / "a.txt").write_text("line\n" * 200)  # long diff in the panel

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            diff = app.query_one("#diff")
            await pilot.press("4")
            await pilot.press("ctrl+f")
            await pilot.pause(0.001)
            assert int(diff.scroll_offset.y) > 0

            # help modal: ctrl+f pages the help scroll (bound on the modal),
            # but the diff behind the modal must not page
            await pilot.press("?")
            await pilot.pause(0.001)
            y = int(diff.scroll_offset.y)
            await pilot.press("ctrl+f")
            await pilot.pause(0.001)
            assert int(diff.scroll_offset.y) == y
            await pilot.press("escape")
            await pilot.pause(0.001)

            # commit prompt: the Input keeps ctrl+f for itself; the diff behind
            # the modal must not page either
            await pilot.press("1")
            await pilot.press("a")  # stage all
            await pilot.press("c")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "TextPrompt"
            y = int(diff.scroll_offset.y)
            await pilot.press("ctrl+f")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "TextPrompt"  # still open
            assert int(diff.scroll_offset.y) == y
            await pilot.press("escape")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "Screen"

    run(main())


def test_refresh_picks_up_externally_deleted_file(repo_path, config_env):
    """Regression: an untracked file deleted in another terminal must disappear
    from the Files panel on manual refresh (r), not linger until restart."""
    (repo_path / "stale.txt").write_text("new\n")  # untracked

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            files = app.query_one("#files", ListView)
            rows = [i.row_text for i in files.children if hasattr(i, "row_text")]
            assert "stale.txt" in rows

            # delete the file externally (simulating another terminal)
            (repo_path / "stale.txt").unlink()

            await pilot.press("r")
            await pilot.pause(0.1)
            rows = [i.row_text for i in files.children if hasattr(i, "row_text")]
            assert "stale.txt" not in rows

    run(main())


def test_shift_r_also_refreshes(repo_path, config_env):
    """Uppercase R (Shift+r) is bound as a refresh alias, matching user expectation."""
    (repo_path / "stale.txt").write_text("new\n")  # untracked

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            files = app.query_one("#files", ListView)
            rows = [i.row_text for i in files.children if hasattr(i, "row_text")]
            assert "stale.txt" in rows

            (repo_path / "stale.txt").unlink()

            await pilot.press("R")
            await pilot.pause(0.1)
            rows = [i.row_text for i in files.children if hasattr(i, "row_text")]
            assert "stale.txt" not in rows

    run(main())


def test_app_focus_refreshes_files(repo_path, config_env):
    """Regaining window focus (alt-tab back) refreshes the UI to pick up
    external changes, so a file deleted elsewhere disappears without pressing r."""
    (repo_path / "stale.txt").write_text("new\n")  # untracked

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            files = app.query_one("#files", ListView)
            rows = [i.row_text for i in files.children if hasattr(i, "row_text")]
            assert "stale.txt" in rows

            (repo_path / "stale.txt").unlink()

            # simulate the terminal reporting the app regained focus
            app.post_message(events.AppFocus())
            await pilot.pause(0.1)
            rows = [i.row_text for i in files.children if hasattr(i, "row_text")]
            assert "stale.txt" not in rows

    run(main())


def test_help_screen_is_scrollable(repo_path, config_env):
    """The help dialog renders its content inside a VerticalScroll and scrolls
    with j/k. Regression: an auto-width scroll container circularly measured
    the auto-width Static to 0x0, rendering an empty box; the container needs
    a definite width and the content must visibly render and scroll."""
    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test(size=(120, 24)) as pilot:
            await pilot.pause(0.001)
            await pilot.press("?")
            await pilot.pause(0.001)
            screen = app.screen
            assert screen.__class__.__name__ == "HelpScreen"
            scroll = screen.query_one("#help-scroll", VerticalScroll)
            box = screen.query_one("#help-box", Static)
            # content actually rendered, not collapsed to an empty box
            assert box.region.width > 40
            assert box.region.height > 10
            # on a short terminal the content exceeds max-height and scrolls
            assert scroll.max_scroll_y > 0
            await pilot.press("j")
            await pilot.pause(0.1)
            assert scroll.scroll_offset.y > 0
            await pilot.press("k")
            await pilot.pause(0.1)
            assert scroll.scroll_offset.y == 0
            await pilot.press("q")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "Screen"

    run(main())


def test_app_focus_refreshes_files_behind_modal(repo_path, config_env):
    """A focus-triggered refresh runs even while a modal (help) is open, so
    the Files panel is already up to date when the modal closes."""
    (repo_path / "behind.txt").write_text("new\n")  # untracked

    async def main():
        app = MygitApp(str(repo_path))
        async with app.run_test() as pilot:
            await pilot.pause(0.001)
            files = app.query_one("#files", ListView)
            rows = [i.row_text for i in files.children if hasattr(i, "row_text")]
            assert "behind.txt" in rows
            await pilot.press("?")
            await pilot.pause(0.001)
            assert app.screen.__class__.__name__ == "HelpScreen"
            (repo_path / "behind.txt").unlink()
            app.post_message(events.AppFocus())
            await pilot.pause(0.3)
            await pilot.press("q")
            await pilot.pause(0.1)
            assert app.screen.__class__.__name__ == "Screen"
            rows = [i.row_text for i in files.children if hasattr(i, "row_text")]
            assert "behind.txt" not in rows

    run(main())
