import os
import subprocess

import pytest

from mygit.git import GitRepo


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    )


def commit_file(repo, name, content, message):
    import os
    path = repo.path if hasattr(repo, "path") else str(repo)
    with open(os.path.join(path, name), "w") as fh:
        fh.write(content)
    git(path, "add", name)
    git(path, "commit", "-qm", message)


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "main", ".")
    git(r, "config", "user.email", "t@t")
    git(r, "config", "user.name", "t")
    commit_file(r, "a.txt", "one\n", "init")
    return GitRepo(r)


def test_current_branch(repo):
    assert repo.current_branch == "main"


def test_branches_and_checkout(repo):
    repo.create_branch("feature")
    names = [b.name for b in repo.branches()]
    assert names == ["feature", "main"]
    current = [b.name for b in repo.branches() if b.current]
    assert current == ["main"]
    repo.checkout("feature")
    assert repo.current_branch == "feature"


def test_create_branch_at_base(repo):
    repo.create_branch("topic", "HEAD~0")
    assert repo.branch_exists("topic")


def test_commits(repo):
    commit_file(repo, "b.txt", "two\n", "second")
    commits = repo.commits()
    assert len(commits) == 2
    assert commits[0].subject == "second"
    assert commits[1].subject == "init"


def test_unique_commits(repo):
    commit_file(repo, "b.txt", "two\n", "second")
    repo.create_branch("feature")
    repo.checkout("feature")
    commit_file(repo, "f.txt", "feat\n", "feature work")
    feature_head = repo.commits("feature")[0].sha
    assert repo.unique_commits("feature", "main") == {feature_head}
    assert repo.unique_commits("main", "main") == set()


def test_upstream_ref_none_when_not_configured(repo):
    assert repo.upstream_ref("main") is None


@pytest.fixture
def repo_with_remote(tmp_path):
    """A repo whose main is pushed to a local bare 'origin' (upstream set)."""
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "main", ".")
    git(r, "config", "user.email", "t@t")
    git(r, "config", "user.name", "t")
    commit_file(r, "a.txt", "one\n", "init")
    git(r, "remote", "add", "origin", str(remote))
    git(r, "push", "-qu", "origin", "main")
    return GitRepo(r)


def test_upstream_ref_returns_configured_upstream(repo_with_remote):
    assert repo_with_remote.upstream_ref("main") == "origin/main"


def test_upstream_ref_may_differ_in_name_from_branch(repo_with_remote):
    repo = repo_with_remote
    repo.create_branch("feature")
    git(repo.path, "branch", "--set-upstream-to=origin/main", "feature")
    assert repo.upstream_ref("feature") == "origin/main"


def test_upstream_ref_none_when_upstream_ref_not_fetched(repo_with_remote):
    # upstream configured but the remote-tracking ref does not exist locally
    repo = repo_with_remote
    repo.create_branch("feature")
    git(repo.path, "config", "branch.feature.remote", "origin")
    git(repo.path, "config", "branch.feature.merge", "refs/heads/feature")
    assert repo.upstream_ref("feature") is None


def test_upstream_ref_none_for_non_branch_refs(repo):
    assert repo.upstream_ref("detached@abc123") is None
    assert repo.upstream_ref("no-such-branch") is None


def test_diff_branch_vs_current(repo):
    repo.create_branch("feature")
    repo.checkout("feature")
    commit_file(repo, "f.txt", "feat\n", "feature work")
    repo.checkout("main")
    diff = repo.diff_branch_vs_current("feature")
    assert "f.txt" in diff and "+feat" in diff
    # main is an ancestor of feature, so the reverse three-dot diff is empty
    assert repo.diff_current_vs_default("feature").strip() == ""
    commit_file(repo, "m.txt", "main work\n", "main work")
    assert "m.txt" in repo.diff_current_vs_default("feature")


def test_diff_commit(repo):
    commit_file(repo, "b.txt", "two\n", "second")
    sha = repo.commits()[0].sha
    diff = repo.diff_commit(sha)
    assert "second" in diff and "+two" in diff
    head_diff = repo.diff_commit_vs_head(sha)
    assert head_diff.strip() == ""  # sha is HEAD itself


def test_merge_fast_forward(repo):
    repo.create_branch("feature")
    repo.checkout("feature")
    commit_file(repo, "f.txt", "feat\n", "feature work")
    repo.checkout("main")
    ok, out = repo.merge("feature")
    assert ok, out
    assert not repo.is_merging()
    import os
    assert os.path.exists(os.path.join(repo.path, "f.txt"))


def test_merge_no_ff_creates_merge_commit(repo):
    repo.create_branch("feature")
    repo.checkout("feature")
    commit_file(repo, "f.txt", "feat\n", "feature work")
    repo.checkout("main")
    ok, out = repo.merge("feature", no_ff=True)
    assert ok, out
    parents = repo._run("rev-list", "--parents", "-n", "1", "HEAD").stdout.split()
    assert len(parents) == 3  # merge commit + 2 parents
    assert "Merge branch 'feature'" in repo._run("log", "-1", "--pretty=%s").stdout


def test_merge_conflict_and_abort(repo):
    repo.create_branch("feature")
    repo.checkout("feature")
    commit_file(repo, "a.txt", "feature\n", "feature change")
    repo.checkout("main")
    commit_file(repo, "a.txt", "main\n", "main change")
    ok, out = repo.merge("feature")
    assert not ok
    assert repo.is_merging()
    conflicted = [f for f in repo.status() if "U" in f.xy]
    assert any(f.path == "a.txt" for f in conflicted)
    ok, _ = repo.merge_abort()
    assert ok
    assert not repo.is_merging()


def test_color_flag_emits_ansi(repo):
    repo.create_branch("feature")
    repo.checkout("feature")
    commit_file(repo, "f.txt", "feat\n", "feature work")
    repo.checkout("main")
    plain = GitRepo(repo.path, color=False)
    colored = GitRepo(repo.path, color=True)
    assert "\x1b[" not in plain.diff_branch_vs_default("feature", "main")
    assert "\x1b[" in colored.diff_branch_vs_default("feature", "main")
    assert "\x1b[" in colored.diff_commit(colored.commits()[0].sha)


def test_status_staging(repo):
    import os

    with open(os.path.join(repo.path, "a.txt"), "w") as fh:
        fh.write("changed\n")
    with open(os.path.join(repo.path, "new.txt"), "w") as fh:
        fh.write("new\n")
    st = {f.path: f.xy for f in repo.status()}
    assert st["a.txt"] == " M"
    assert st["new.txt"] == "??"
    repo.stage("a.txt")
    repo.stage("new.txt")
    st = {f.path: f.xy for f in repo.status()}
    assert st["a.txt"] == "M "
    assert st["new.txt"] == "A "
    repo.unstage("a.txt")
    st = {f.path: f.xy for f in repo.status()}
    assert st["a.txt"] == " M"


def test_has_staged_changes(repo):
    assert not repo.has_staged_changes()

    with open(os.path.join(repo.path, "a.txt"), "w") as fh:
        fh.write("changed\n")
    with open(os.path.join(repo.path, "new.txt"), "w") as fh:
        fh.write("new\n")
    assert not repo.has_staged_changes()  # unstaged and untracked don't count

    repo.stage("a.txt")
    assert repo.has_staged_changes()
    repo.unstage_all()
    assert not repo.has_staged_changes()


def test_has_staged_changes_before_first_commit(tmp_path):
    path = tmp_path / "unborn"
    path.mkdir()
    git(path, "init", "-q", "-b", "main", ".")
    repo = GitRepo(path)
    assert not repo.has_staged_changes()

    (path / "new.txt").write_text("new\n")
    assert not repo.has_staged_changes()
    repo.stage_all()
    assert repo.has_staged_changes()


def test_color_overrides_injected_via_dash_c(repo):
    repo.create_branch("feature")
    repo.checkout("feature")
    commit_file(repo, "f.txt", "feat\n", "feature work")
    repo.checkout("main")
    colored = GitRepo(repo.path, color=True)
    colored.color_overrides = {"color.diff.new": "#4EBF71", "color.diff.old": "#B93C5B"}
    raw = colored.diff_branch_vs_default("feature", "main")
    # hex colors are emitted by git as ANSI truecolor sequences
    assert "38;2;78;191;113" in raw  # #4EBF71
    # without overrides, git's own default colors are used instead
    plain = GitRepo(repo.path, color=True)
    assert "38;2;78;191;113" not in plain.diff_branch_vs_default("feature", "main")
