import asyncio
import subprocess

import pytest
from textual.events import AppBlur, AppFocus
from textual.widgets import Label, ListView

from mygit.app import MygitApp
from mygit.config import load_effective_config, set_default_remote


def git(repo, *args, check=True):
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=check, capture_output=True, text=True
    )


def commit_file(repo, name, content, message):
    (repo / name).write_text(content)
    git(repo, "add", name)
    git(repo, "commit", "-qm", message)


@pytest.fixture
def remote_env(tmp_path, monkeypatch):
    """A repo with a local bare 'origin' remote; returns (repo_path, remote_path)."""
    monkeypatch.setenv("MYGIT_CONFIG", str(tmp_path / "cfg.json"))
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main", ".")
    git(repo, "config", "user.email", "t@t")
    git(repo, "config", "user.name", "t")
    commit_file(repo, "a.txt", "one\n", "init")
    git(repo, "remote", "add", "origin", str(remote))
    git(repo, "push", "-qu", "origin", "main")
    return repo, remote


def run(coro):
    return asyncio.run(coro)


def test_ahead_behind_displayed_after_fetch(remote_env):
    repo, remote = remote_env
    # add a commit on the remote side via a second clone
    clone = remote.parent / "clone"
    subprocess.run(["git", "clone", "-q", str(remote), str(clone)], check=True)
    git(clone, "config", "user.email", "t@t")
    git(clone, "config", "user.name", "t")
    commit_file(clone, "r.txt", "remote\n", "remote commit")
    git(clone, "push", "-q", "origin", "main")
    # local commit -> ahead 1
    commit_file(repo, "l.txt", "local\n", "local commit")

    async def main():
        app = MygitApp(str(repo))  # startup kicks off a background fetch of origin
        async with app.run_test() as pilot:
            await pilot.pause()
            # wait for the background fetch worker to finish
            for _ in range(200):
                if app._busy is None:
                    break
                await pilot.pause(0.05)
            assert app._busy is None
            branches = app.query_one("#branches", ListView)
            row = branches.children[0].row_text
            assert "↑1" in row and "↓1" in row, row
            assert "origin" in app.sub_title
            # fetching indicator is gone once done
            title = app.query_one("#branchespanel").border_title
            assert "fetching" not in title and title == "[2] Branches"

    run(main())


def test_fetch_indicator_title(remote_env):
    repo, remote = remote_env

    async def main():
        app = MygitApp(str(repo))
        async with app.run_test() as pilot:
            await pilot.pause()
            for _ in range(200):
                if app._busy is None:
                    break
                await pilot.pause(0.05)
            # indicator on while fetching, off afterwards (helper drives the title)
            app._set_branches_busy("fetching")
            assert "fetching" in app.query_one("#branchespanel").border_title
            assert app.query_one("#branchespanel").border_title.startswith("[2] Branches")
            app._set_branches_busy(None)
            assert app.query_one("#branchespanel").border_title == "[2] Branches"

    run(main())


def test_push_active_branch_and_pull(remote_env):
    repo, remote = remote_env
    commit_file(repo, "l.txt", "local\n", "local commit")

    async def main():
        app = MygitApp(str(repo))
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("2")
            await pilot.pause()
            # selected == active (main) -> no confirm dialog, straight push
            await pilot.press("P")
            await pilot.pause()
            assert app.screen.__class__.__name__ == "Screen"
            pushed = git(remote, "log", "-1", "--pretty=%s", "main").stdout.strip()
            assert pushed == "local commit"
            # pull with nothing new -> ok
            await pilot.press("p")
            await pilot.pause()
            assert app.screen.__class__.__name__ == "Screen"

    run(main())


def test_push_asks_confirmation_when_other_branch_selected(remote_env):
    repo, remote = remote_env
    git(repo, "checkout", "-qb", "feature")
    git(repo, "checkout", "-q", "main")

    async def main():
        app = MygitApp(str(repo))
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("2")
            await pilot.press("k")  # highlight "feature" (main is active)
            await pilot.pause()
            await pilot.press("P")
            await pilot.pause()
            assert app.screen.__class__.__name__ == "ConfirmScreen"
            label = str(app.screen.query_one("#confirm-label", Label).render())
            assert "feature" in label and "main" in label
            # the label is width-constrained to the dialog, so it wraps instead
            # of being cropped: the full message must be present
            box_w = app.screen.query_one("#confirm-box").outer_size.width
            assert app.screen.query_one("#confirm-label").outer_size.width <= box_w
            assert "Proceed with 'main'?" in label
            await pilot.press("n")  # abort: nothing pushed
            await pilot.pause()
            assert git(remote, "rev-parse", "--verify", "-q", "refs/heads/feature", check=False).returncode != 0
            await pilot.press("P")
            await pilot.pause()
            await pilot.press("y")  # confirm: pushes ACTIVE branch (main)
            await pilot.pause()
            assert git(remote, "rev-parse", "--verify", "-q", "refs/heads/feature", check=False).returncode != 0
            assert git(remote, "rev-parse", "--verify", "-q", "refs/heads/main", check=False).returncode == 0

    run(main())


def test_pull_conflict_shows_dialog(remote_env):
    repo, remote = remote_env
    clone = remote.parent / "clone"
    subprocess.run(["git", "clone", "-q", str(remote), str(clone)], check=True)
    git(clone, "config", "user.email", "t@t")
    git(clone, "config", "user.name", "t")
    commit_file(clone, "a.txt", "remote\n", "remote change")
    git(clone, "push", "-q", "origin", "main")
    commit_file(repo, "a.txt", "local\n", "local change")  # diverged, uncommitted? no - committed

    async def main():
        app = MygitApp(str(repo))
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("2")
            await pilot.press("P")  # push local main first (will be rejected? no - diverged) 
            await pilot.pause()
            # push will fail (non-fast-forward) -> InfoScreen
            if app.screen.__class__.__name__ == "InfoScreen":
                await pilot.press("q")
                await pilot.pause()
            await pilot.press("p")  # pull -> merge conflict -> InfoScreen
            await pilot.pause()
            assert app.screen.__class__.__name__ == "InfoScreen"
            title = str(app.screen.query_one("#info-title", Label).render())
            assert "pull" in title.lower()
            await pilot.press("q")

    run(main())


def test_fetch_indicator_visible_during_slow_fetch(remote_env, monkeypatch):
    import threading

    from mygit.git import GitRepo

    repo, _ = remote_env
    orig = GitRepo.fetch
    fetch_started = threading.Event()
    release_fetch = threading.Event()

    def slow_fetch(self, remote_name):
        fetch_started.set()
        assert release_fetch.wait(timeout=5), "timed out waiting to finish the fetch"
        return orig(self, remote_name)

    monkeypatch.setattr(GitRepo, "fetch", slow_fetch)

    async def main():
        app = MygitApp(str(repo))
        async with app.run_test() as pilot:
            try:
                for _ in range(200):
                    if fetch_started.is_set():
                        break
                    await pilot.pause(0.01)
                assert fetch_started.is_set()
                assert app._busy == "fetching"
                title = app.query_one("#branchespanel").border_title
                assert "⟳ fetching…" in title, title
            finally:
                release_fetch.set()

            for _ in range(200):
                if app._busy is None:
                    break
                await pilot.pause(0.01)
            assert app._busy is None
            assert "fetching" not in app.query_one("#branchespanel").border_title

    run(main())


def test_push_dialog_closes_immediately_and_indicates(remote_env, monkeypatch):
    import threading

    from mygit.git import GitRepo

    repo, _ = remote_env
    git(repo, "checkout", "-qb", "feature")
    git(repo, "checkout", "-q", "main")
    orig = GitRepo.push
    push_started = threading.Event()
    release_push = threading.Event()

    def slow_push(self, remote_name, branch):
        push_started.set()
        assert release_push.wait(timeout=5), "timed out waiting to finish the push"
        return orig(self, remote_name, branch)

    monkeypatch.setattr(GitRepo, "push", slow_push)

    async def main():
        app = MygitApp(str(repo))
        async with app.run_test() as pilot:
            await pilot.pause()
            for _ in range(100):
                await pilot.pause(0.05)
                if app._busy is None:
                    break
            await pilot.press("2")
            await pilot.press("k")  # select feature (not active)
            await pilot.pause()
            await pilot.press("P")
            await pilot.pause()
            assert app.screen.__class__.__name__ == "ConfirmScreen"
            await pilot.press("y")
            try:
                for _ in range(200):
                    if push_started.is_set():
                        break
                    await pilot.pause(0.01)
                assert push_started.is_set()
                # The dialog closes while the push is still blocked in the worker.
                assert app.screen.__class__.__name__ == "Screen"
                assert app._busy == "pushing"
                assert "⟳ pushing…" in app.query_one("#branchespanel").border_title
            finally:
                release_push.set()

            for _ in range(200):
                if app._busy is None:
                    break
                await pilot.pause(0.01)
            assert app._busy is None

    run(main())


def test_second_push_while_push_running_is_ignored(remote_env, monkeypatch):
    import threading

    from mygit.git import GitRepo

    repo, remote = remote_env
    commit_file(repo, "l.txt", "local\n", "local commit")
    orig = GitRepo.push
    started = threading.Event()
    release = threading.Event()
    calls = 0

    def slow_push(self, remote_name, branch):
        nonlocal calls
        calls += 1
        started.set()
        assert release.wait(timeout=5), "timed out waiting to finish the push"
        return orig(self, remote_name, branch)

    monkeypatch.setattr(GitRepo, "push", slow_push)

    async def main():
        app = MygitApp(str(repo))
        async with app.run_test() as pilot:
            await pilot.pause()
            for _ in range(100):
                if app._busy is None:
                    break
                await pilot.pause(0.05)
            assert app._busy is None

            await pilot.press("2")
            await pilot.press("P")
            for _ in range(100):
                if started.is_set():
                    break
                await pilot.pause(0.02)
            assert started.is_set()
            assert app._busy == "pushing"

            try:
                await pilot.press("P")
                await pilot.pause(0.1)
                assert calls == 1
                assert app._busy == "pushing"
                assert app.screen.__class__.__name__ == "Screen"
            finally:
                release.set()

            for _ in range(100):
                if app._busy is None:
                    break
                await pilot.pause(0.05)
            assert app._busy is None
            assert calls == 1
            pushed = git(remote, "log", "-1", "--pretty=%s", "main").stdout.strip()
            assert pushed == "local commit"

    run(main())


@pytest.mark.parametrize("key", ["P", "p"])
def test_push_pull_during_fetch_is_ignored(remote_env, monkeypatch, key):
    import threading

    from mygit.git import GitRepo

    repo, _ = remote_env
    fetch_started = threading.Event()
    release_fetch = threading.Event()
    operations = []

    def slow_fetch(self, remote_name):
        fetch_started.set()
        assert release_fetch.wait(timeout=5), "timed out waiting to finish the fetch"
        return True, ""

    def record_push(self, remote_name, branch):
        operations.append(("push", branch))
        return True, ""

    def record_pull(self, remote_name, branch):
        operations.append(("pull", branch))
        return True, ""

    monkeypatch.setattr(GitRepo, "fetch", slow_fetch)
    monkeypatch.setattr(GitRepo, "push", record_push)
    monkeypatch.setattr(GitRepo, "pull", record_pull)

    async def main():
        app = MygitApp(str(repo))
        app.fetch_interval = 0
        async with app.run_test() as pilot:
            try:
                await pilot.pause()
                for _ in range(100):
                    if fetch_started.is_set():
                        break
                    await pilot.pause(0.02)
                assert fetch_started.is_set()
                assert app._busy == "fetching"

                await pilot.press("2")
                await pilot.press(key)
                await pilot.pause(0.1)
                assert operations == []
                assert app._busy == "fetching"
                assert app.screen.__class__.__name__ == "Screen"
            finally:
                release_fetch.set()

            for _ in range(100):
                if app._busy is None:
                    break
                await pilot.pause(0.05)
            assert app._busy is None
            assert operations == []

    run(main())


def test_push_confirmation_rechecks_busy_before_starting(remote_env, monkeypatch):
    import threading

    from mygit.git import GitRepo

    repo, _ = remote_env
    git(repo, "checkout", "-qb", "feature")
    git(repo, "checkout", "-q", "main")
    block_fetch = threading.Event()
    startup_fetch_done = threading.Event()
    fetch_started = threading.Event()
    release_fetch = threading.Event()
    push_calls = []

    def controlled_fetch(self, remote_name):
        if block_fetch.is_set():
            fetch_started.set()
            assert release_fetch.wait(timeout=5), "timed out waiting to finish the fetch"
        else:
            startup_fetch_done.set()
        return True, ""

    def record_push(self, remote_name, branch):
        push_calls.append(branch)
        return True, ""

    monkeypatch.setattr(GitRepo, "fetch", controlled_fetch)
    monkeypatch.setattr(GitRepo, "push", record_push)

    async def main():
        app = MygitApp(str(repo))
        app.fetch_interval = 0
        async with app.run_test() as pilot:
            await pilot.pause()
            for _ in range(100):
                if startup_fetch_done.is_set() and app._busy is None:
                    break
                await pilot.pause(0.02)
            assert startup_fetch_done.is_set()
            assert app._busy is None

            await pilot.press("2")
            await pilot.press("k")  # select feature (not active)
            await pilot.pause()
            await pilot.press("P")
            await pilot.pause()
            assert app.screen.__class__.__name__ == "ConfirmScreen"

            # Start a fetch after the dialog opened but before it is confirmed.
            block_fetch.set()
            app._maybe_fetch()
            try:
                for _ in range(100):
                    if fetch_started.is_set():
                        break
                    await pilot.pause(0.02)
                assert fetch_started.is_set()
                assert app._busy == "fetching"

                await pilot.press("y")
                await pilot.pause(0.1)
                assert push_calls == []
                assert app._busy == "fetching"
            finally:
                release_fetch.set()

            for _ in range(100):
                if app._busy is None:
                    break
                await pilot.pause(0.05)
            assert app._busy is None
            assert push_calls == []

    run(main())


def test_fetch_only_on_start_refresh_and_interval(remote_env, monkeypatch):
    from mygit.config import set_fetch_interval
    from mygit.git import GitRepo

    repo, remote = remote_env
    set_fetch_interval(1)  # 1s periodic fetch for the test
    calls = {"n": 0}
    orig = GitRepo.fetch

    def counting(self, r):
        calls["n"] += 1
        return orig(self, r)

    monkeypatch.setattr(GitRepo, "fetch", counting)

    async def main():
        app = MygitApp(str(repo))
        async with app.run_test() as pilot:
            # wait for the startup fetch
            for _ in range(100):
                await pilot.pause(0.05)
                if app._busy is None:
                    break
            assert calls["n"] == 1  # exactly one startup fetch
            # switching branches does NOT fetch
            git(repo, "checkout", "-qb", "feature")
            await pilot.press("2")
            await pilot.press("k")  # feature... wait, current main highlighted; k -> feature
            await pilot.press("enter")
            await pilot.pause()
            for _ in range(20):
                await pilot.pause(0.05)
                if app._busy is None:
                    break
            assert calls["n"] == 1, calls
            # manual refresh DOES fetch
            await pilot.press("r")
            for _ in range(100):
                await pilot.pause(0.05)
                if app._busy is None and calls["n"] >= 2:
                    break
            assert calls["n"] >= 2, calls
            # periodic timer fetches again after ~1s
            n_before = calls["n"]
            for _ in range(100):
                await pilot.pause(0.05)
                if calls["n"] > n_before:
                    break
            assert calls["n"] > n_before

    run(main())


def test_periodic_fetch_pauses_while_app_blurred(remote_env, monkeypatch):
    from mygit.git import GitRepo

    repo, remote = remote_env
    calls = {"n": 0}
    orig = GitRepo.fetch

    def counting(self, r):
        calls["n"] += 1
        return orig(self, r)

    monkeypatch.setattr(GitRepo, "fetch", counting)

    async def main():
        app = MygitApp(str(repo))
        app.fetch_interval = 0.2  # short interval so the test doesn't have to wait
        async with app.run_test() as pilot:
            for _ in range(100):
                await pilot.pause(0.05)
                if app._busy is None:
                    break
            assert calls["n"] == 1  # startup fetch
            # terminal reports the app lost focus (driver has DECSET 1004 on)
            app.post_message(AppBlur())
            await pilot.pause()
            assert app.app_focus is False
            assert app._fetch_timer is not None and not app._fetch_timer._active.is_set()
            n = calls["n"]
            await asyncio.sleep(0.7)  # several intervals elapse while blurred
            await pilot.pause()
            assert calls["n"] == n  # no periodic fetches while unfocused
            # terminal reports focus again: timer resumes + one catch-up fetch
            app.post_message(AppFocus())
            await pilot.pause()
            assert app.app_focus is True
            assert app._fetch_timer._active.is_set()
            for _ in range(100):
                await pilot.pause(0.05)
                if calls["n"] > n:
                    break
            assert calls["n"] > n  # catch-up fetch on refocus
            n = calls["n"]
            for _ in range(100):
                await pilot.pause(0.05)
                if calls["n"] > n:
                    break
            assert calls["n"] > n  # periodic fetch resumed

    run(main())


def test_maybe_fetch_skipped_while_app_unfocused(remote_env, monkeypatch):
    from mygit.git import GitRepo

    repo, remote = remote_env
    calls = {"n": 0}

    def fake_fetch(self, r):
        calls["n"] += 1
        return True, ""

    monkeypatch.setattr(GitRepo, "fetch", fake_fetch)

    async def main():
        app = MygitApp(str(repo))
        async with app.run_test() as pilot:
            for _ in range(100):
                await pilot.pause(0.05)
                if app._busy is None:
                    break
            calls["n"] = 0
            app.app_focus = False  # state after an AppBlur
            app._maybe_fetch()  # e.g. a timer tick racing the blur
            await pilot.pause()
            assert calls["n"] == 0 and app._busy is None
            app.app_focus = True
            app._maybe_fetch()
            for _ in range(100):
                await pilot.pause(0.05)
                if app._busy is None and calls["n"] > 0:
                    break
            assert calls["n"] == 1

    run(main())


def test_default_remote_precedence(tmp_path, monkeypatch):
    monkeypatch.setenv("MYGIT_CONFIG", str(tmp_path / "cfg.json"))
    set_default_remote("upstream")
    assert load_effective_config(str(tmp_path))["default_remote"] == "upstream"
    (tmp_path / "mygit.toml").write_text('default_remote = "fork"\n')
    assert load_effective_config(str(tmp_path))["default_remote"] == "fork"


def wait_for_fetch(app, pilot):
    async def wait():
        for _ in range(200):
            if app._busy is None:
                break
            await pilot.pause(0.05)

    return wait()


def commit_styles(app, item):
    success = app.get_css_variables()["success"]
    return success in {str(span.style) for span in item.children[0].render().spans}


def test_unpushed_commits_highlighted_when_branch_tracks_upstream(remote_env):
    repo, remote = remote_env
    git(repo, "checkout", "-qb", "feature")
    commit_file(repo, "f.txt", "feat\n", "feature work")
    git(repo, "push", "-qu", "origin", "feature")
    commit_file(repo, "w.txt", "wip\n", "wip")  # unpushed
    git(repo, "checkout", "-q", "main")

    async def main():
        app = MygitApp(str(repo))
        async with app.run_test() as pilot:
            await pilot.pause()
            await wait_for_fetch(app, pilot)
            commits = app.query_one("#commits", ListView)
            # select "feature" in Branches (current branch "main" starts highlighted)
            await pilot.press("2")
            await pilot.press("k")
            await pilot.pause()
            by_subject = {i.commit.subject: i for i in commits.children}
            # "feature work" is on origin/feature: not highlighted even though
            # it is not in main; only the unpushed "wip" commit is
            assert not commit_styles(app, by_subject["feature work"])
            assert commit_styles(app, by_subject["wip"])
            assert not commit_styles(app, by_subject["init"])
            title = app.query_one("#commitspanel").border_title
            assert title == "[3] Commits @ feature (vs origin/feature)"

    run(main())


def test_unpushed_commits_on_default_branch_highlighted(remote_env):
    repo, remote = remote_env
    commit_file(repo, "l.txt", "local\n", "local commit")  # on main, not pushed

    async def main():
        app = MygitApp(str(repo))
        async with app.run_test() as pilot:
            await pilot.pause()
            await wait_for_fetch(app, pilot)
            commits = app.query_one("#commits", ListView)
            by_subject = {i.commit.subject: i for i in commits.children}
            # main tracks origin/main: the unpushed local commit is highlighted
            assert commit_styles(app, by_subject["local commit"])
            assert not commit_styles(app, by_subject["init"])
            title = app.query_one("#commitspanel").border_title
            assert title == "[3] Commits (vs origin/main)"

    run(main())


def test_branch_without_upstream_falls_back_to_default_comparison(remote_env):
    repo, remote = remote_env
    git(repo, "checkout", "-qb", "feature")
    commit_file(repo, "f.txt", "feat\n", "feature work")
    git(repo, "checkout", "-q", "main")

    async def main():
        app = MygitApp(str(repo))
        async with app.run_test() as pilot:
            await pilot.pause()
            await wait_for_fetch(app, pilot)
            commits = app.query_one("#commits", ListView)
            await pilot.press("2")
            await pilot.press("k")  # highlight "feature"
            await pilot.pause()
            by_subject = {i.commit.subject: i for i in commits.children}
            # no upstream: falls back to comparing against the default branch
            assert commit_styles(app, by_subject["feature work"])
            assert not commit_styles(app, by_subject["init"])
            # classic title, no "(vs ...)" suffix
            title = app.query_one("#commitspanel").border_title
            assert title == "[3] Commits @ feature"

    run(main())
