import subprocess

import pytest

from mygit.cli import main


def git(repo, *args, check=True):
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=check, capture_output=True, text=True
    )


def commit_file(repo, name, content, message):
    (repo / name).write_text(content)
    git(repo, "add", name)
    git(repo, "commit", "-qm", message)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A simple repo on main with one commit, no remotes."""
    monkeypatch.setenv("MYGIT_CONFIG", str(tmp_path / "cfg.json"))
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "main", ".")
    git(r, "config", "user.email", "t@t")
    git(r, "config", "user.name", "t")
    commit_file(r, "a.txt", "one\n", "init")
    return r


@pytest.fixture
def repo_with_remote(tmp_path, monkeypatch):
    """A repo whose main is pushed to a local bare 'origin' (upstream set)."""
    monkeypatch.setenv("MYGIT_CONFIG", str(tmp_path / "cfg.json"))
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
    return r


def run_cli(capsys, *argv):
    code = main(list(argv))
    out, err = capsys.readouterr()
    return code, out, err


# ------------------------------------------------------------------ upstream


def test_upstream_with_unpushed_commits(repo_with_remote, capsys):
    commit_file(repo_with_remote, "l.txt", "local\n", "local commit")
    commit_file(repo_with_remote, "m.txt", "more\n", "another commit")
    code, out, _ = run_cli(capsys, "--branch-status", str(repo_with_remote))
    assert code == 0
    lines = out.splitlines()
    assert lines[0] == "main ↑2"
    assert lines[1] == "Unpushed vs origin/main (2):"
    assert any("local commit" in l for l in lines[2:])
    assert any("another commit" in l for l in lines[2:])


def test_upstream_up_to_date(repo_with_remote, capsys):
    code, out, _ = run_cli(capsys, "--branch-status", str(repo_with_remote))
    assert code == 0
    lines = out.splitlines()
    assert lines[0] == "main"
    assert lines[1] == "Up to date with origin/main."


def test_upstream_feature_branch_unpushed(repo_with_remote, capsys):
    git(repo_with_remote, "checkout", "-qb", "feature")
    git(repo_with_remote, "push", "-qu", "origin", "feature")
    commit_file(repo_with_remote, "f.txt", "feat\n", "feature work")
    code, out, _ = run_cli(capsys, "--branch-status", str(repo_with_remote))
    assert code == 0
    lines = out.splitlines()
    assert lines[0] == "feature ↑1"
    assert lines[1] == "Unpushed vs origin/feature (1):"
    assert any("feature work" in l for l in lines[2:])


# ------------------------------------------------------------- no remote


def test_no_remote_ahead_of_default(repo, capsys):
    git(repo, "checkout", "-qb", "feature")
    commit_file(repo, "f.txt", "feat\n", "feature work")
    commit_file(repo, "g.txt", "more\n", "more work")
    code, out, _ = run_cli(capsys, "--branch-status", str(repo))
    assert code == 0
    lines = out.splitlines()
    assert lines[0] == "feature +2 vs main"
    assert lines[1] == "Ahead of main by 2 commits (no upstream configured):"
    assert any("feature work" in l for l in lines[2:])
    assert any("more work" in l for l in lines[2:])


def test_no_remote_on_default_branch(repo, capsys):
    code, out, _ = run_cli(capsys, "--branch-status", str(repo))
    assert code == 0
    lines = out.splitlines()
    assert lines[0] == "main"
    assert "no remote" in lines[1]


# ------------------------------------------------- remote but no upstream


def test_remote_but_no_upstream_ahead(repo_with_remote, capsys):
    # feature branch with no upstream configured; origin exists
    git(repo_with_remote, "checkout", "-qb", "feature")
    commit_file(repo_with_remote, "f.txt", "feat\n", "feature work")
    code, out, _ = run_cli(capsys, "--branch-status", str(repo_with_remote))
    assert code == 0
    lines = out.splitlines()
    assert lines[0] == "feature +1 vs main"
    assert lines[1] == "Ahead of main by 1 commits (no upstream configured):"
    assert any("feature work" in l for l in lines[2:])


def test_remote_but_no_upstream_on_default(repo_with_remote, capsys):
    # main has upstream (set by push -u), so create a scenario where the
    # current branch has no upstream but remotes exist and default ref resolves
    git(repo_with_remote, "checkout", "-qb", "feature")
    # feature has no commits beyond main, no upstream
    code, out, _ = run_cli(capsys, "--branch-status", str(repo_with_remote))
    assert code == 0
    lines = out.splitlines()
    assert lines[0] == "feature"
    assert "Up to date with main" in lines[1]


# ------------------------------------------------------------ detached HEAD


def test_detached_head(repo, capsys):
    sha = git(repo, "rev-parse", "--short", "HEAD").stdout.strip()
    git(repo, "checkout", "-q", "HEAD~0")
    git(repo, "checkout", "-q", sha)
    code, out, _ = run_cli(capsys, "--branch-status", str(repo))
    assert code == 0
    lines = out.splitlines()
    assert lines[0].startswith("detached@")
    assert "Detached HEAD" in lines[1]


# ---------------------------------------------------------------- not a repo


def test_not_a_repo(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("MYGIT_CONFIG", str(tmp_path / "cfg.json"))
    plain = tmp_path / "plain"
    plain.mkdir()
    code, out, _ = run_cli(capsys, "--branch-status", str(plain))
    assert code == 0
    assert out == ""


# ------------------------------------------------------------- subdirectory


def test_invoked_from_subdirectory(repo, capsys):
    sub = repo / "sub" / "dir"
    sub.mkdir(parents=True)
    commit_file(repo, "b.txt", "two\n", "second")
    git(repo, "checkout", "-qb", "feature")
    commit_file(repo, "f.txt", "feat\n", "feature work")
    code, out, _ = run_cli(capsys, "--branch-status", str(sub))
    assert code == 0
    lines = out.splitlines()
    assert lines[0] == "feature +1 vs main"


# ------------------------------------------------------------- commit cap


def test_commit_list_capped_at_20(repo, capsys):
    git(repo, "checkout", "-qb", "feature")
    for i in range(25):
        commit_file(repo, f"f{i}.txt", f"{i}\n", f"commit {i}")
    code, out, _ = run_cli(capsys, "--branch-status", str(repo))
    assert code == 0
    lines = out.splitlines()
    assert lines[0] == "feature +25 vs main"
    # line 1 is the header; then up to 20 commit lines; then the truncation note
    commit_lines = [l for l in lines[2:] if l and not l.startswith("…")]
    assert len(commit_lines) == 20
    assert lines[-1] == "… and 5 more"
