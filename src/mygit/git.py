"""Thin wrapper around the git CLI used by the mygit UI."""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass


class GitError(Exception):
    """Raised when a git command fails."""


@dataclass
class FileStatus:
    xy: str  # two-letter porcelain status, e.g. "M ", " M", "??", "UU"
    path: str
    orig_path: str | None = None  # set for renames/copies


@dataclass
class Branch:
    name: str
    current: bool = False
    ahead: int | None = None  # commits ahead of the default remote's ref (if it exists)
    behind: int | None = None


@dataclass
class Commit:
    sha: str
    short: str
    author: str
    relative: str
    subject: str


class GitRepo:
    def __init__(self, path: str, color: bool = False):
        self.path = os.path.abspath(path)
        # when True, git is invoked with -c color.ui=always so diff/show output
        # carries ANSI escapes; color_overrides maps git color.* slots to
        # replacement colors (e.g. theme hex colors) injected via -c as well
        self.color = color
        self.color_overrides: dict[str, str] = {}
        if not self.is_repo:
            raise GitError(f"not a git repository: {self.path}")

    # ------------------------------------------------------------------ basics
    @property
    def root(self) -> str:
        """Top-level working tree path (so project config works from subdirs)."""
        return self._run("rev-parse", "--show-toplevel").stdout.strip()

    @property
    def is_repo(self) -> bool:
        return os.path.isdir(os.path.join(self.path, ".git")) or os.path.isfile(
            os.path.join(self.path, ".git")
        )

    def _run(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        argv = ["git", "-C", self.path]
        if self.color:
            argv += ["-c", "color.ui=always"]
            for key, value in self.color_overrides.items():
                argv += ["-c", f"{key}={value}"]
        argv += list(args)
        proc = subprocess.run(argv, capture_output=True, text=True)
        if check and proc.returncode != 0:
            raise GitError(proc.stderr.strip() or proc.stdout.strip() or "git error")
        return proc

    @property
    def current_branch(self) -> str:
        name = self._run("rev-parse", "--abbrev-ref", "HEAD", check=False)
        if name.returncode == 0 and name.stdout.strip() and name.stdout.strip() != "HEAD":
            return name.stdout.strip()
        # unborn HEAD (no commits yet) or detached
        sym = self._run("symbolic-ref", "--short", "HEAD", check=False)
        if sym.returncode == 0 and sym.stdout.strip():
            return sym.stdout.strip()  # unborn branch name, e.g. "main"
        short = self._run("rev-parse", "--short", "HEAD", check=False)
        return f"detached@{short.stdout.strip() or '?'}"

    @property
    def head_short(self) -> str:
        return self._run("rev-parse", "--short", "HEAD", check=False).stdout.strip()

    def has_commits(self) -> bool:
        return self._run("rev-parse", "--verify", "HEAD", check=False).returncode == 0

    # ------------------------------------------------------------------ status
    def status(self) -> list[FileStatus]:
        proc = self._run("status", "--porcelain=v1", "-z", check=False)
        out: list[FileStatus] = []
        fields = proc.stdout.split("\0")
        i = 0
        while i < len(fields):
            entry = fields[i]
            i += 1
            if not entry:
                continue
            xy, path = entry[:2], entry[3:]
            orig = None
            if xy[0] in "RC":  # rename/copy: original path follows as its own field
                orig = fields[i] if i < len(fields) else None
                i += 1
            out.append(FileStatus(xy=xy, path=path, orig_path=orig))
        return out

    def stage(self, path: str) -> None:
        self._run("add", "--", path)

    def unstage(self, path: str) -> None:
        self._run("reset", "-q", "HEAD", "--", path)

    def stage_all(self) -> None:
        self._run("add", "-A")

    def unstage_all(self) -> None:
        self._run("reset", "-q")

    def has_staged_changes(self) -> bool:
        proc = self._run("diff", "--cached", "--quiet", check=False)
        if proc.returncode not in (0, 1):
            raise GitError(proc.stderr.strip() or proc.stdout.strip() or "git error")
        return proc.returncode == 1

    def commit(self, message: str) -> tuple[bool, str]:
        proc = self._run("commit", "-m", message, check=False)
        return proc.returncode == 0, (proc.stdout + proc.stderr).strip()

    # ----------------------------------------------------------------- branches
    def branches(self, remote: str | None = None) -> list[Branch]:
        proc = self._run(
            "for-each-ref",
            "refs/heads",
            "--format=%(refname:short)%09%(HEAD)",
        )
        result: list[Branch] = []
        for line in proc.stdout.splitlines():
            if not line.strip():
                continue
            name, _, head = line.partition("\t")
            branch = Branch(name=name, current=head.strip() == "*")
            if remote:
                branch.ahead, branch.behind = self.ahead_behind(name, remote)
            result.append(branch)
        return result

    # ----------------------------------------------------------------- remotes
    def remotes(self) -> list[str]:
        return [r for r in self._run("remote").stdout.splitlines() if r.strip()]

    def has_remote(self, name: str) -> bool:
        return name in self.remotes()

    def fetch(self, remote: str) -> tuple[bool, str]:
        proc = self._run("fetch", remote, check=False)
        return proc.returncode == 0, (proc.stdout + proc.stderr).strip()

    def ahead_behind(self, branch: str, remote: str) -> tuple[int | None, int | None]:
        """(ahead, behind) of a local branch vs refs/remotes/<remote>/<branch>;
        (None, None) if the remote ref does not exist."""
        ref = f"refs/remotes/{remote}/{branch}"
        if self._run("rev-parse", "--verify", "--quiet", ref, check=False).returncode != 0:
            return None, None
        proc = self._run(
            "rev-list", "--left-right", "--count", f"{branch}...{ref}", check=False
        )
        if proc.returncode != 0:
            return None, None
        left, _, right = proc.stdout.strip().partition("\t")
        return int(left or 0), int(right or 0)

    def push(self, remote: str, branch: str) -> tuple[bool, str]:
        proc = self._run("push", "-u", remote, branch, check=False)
        return proc.returncode == 0, (proc.stdout + proc.stderr).strip()

    def pull(self, remote: str, branch: str) -> tuple[bool, str]:
        proc = self._run("pull", remote, branch, check=False)
        return proc.returncode == 0, (proc.stdout + proc.stderr).strip()

    def ref_exists(self, ref: str) -> bool:
        return (
            self._run("rev-parse", "--verify", "--quiet", ref, check=False).returncode == 0
        )

    def branch_exists(self, name: str) -> bool:
        return self.ref_exists(f"refs/heads/{name}")

    def resolve_default_ref(self, name: str, remote: str | None = None) -> str | None:
        """Resolve the configured default branch to a ref usable in diffs:
        the local branch if present, else the remote-tracking ref
        (``<remote>/<name>``); None if it exists nowhere."""
        if self.ref_exists(f"refs/heads/{name}"):
            return name
        if remote and self.ref_exists(f"refs/remotes/{remote}/{name}"):
            return f"{remote}/{name}"
        return None

    def upstream_ref(self, branch: str) -> str | None:
        """The configured upstream of a local branch (e.g. ``origin/feature``)
        if that ref exists locally; None when no upstream is configured, the
        upstream ref has not been fetched, or `branch` is not a local branch."""
        if not self.branch_exists(branch):
            return None
        proc = self._run(
            "for-each-ref",
            f"refs/heads/{branch}",
            "--format=%(upstream:short)",
            check=False,
        )
        upstream = proc.stdout.strip() if proc.returncode == 0 else ""
        if not upstream:
            return None
        # %(upstream:short) reflects the configuration even when the
        # remote-tracking ref was never fetched; require it to exist locally
        return upstream if self.ref_exists(upstream) else None

    def create_branch(self, name: str, base: str = "HEAD") -> None:
        self._run("branch", name, base)

    def checkout(self, branch: str) -> None:
        self._run("checkout", branch)

    def delete_branch(self, name: str, force: bool = False) -> tuple[bool, str]:
        """-d is safe (fails on unmerged branches); -D forces."""
        proc = self._run("branch", "-D" if force else "-d", name, check=False)
        return proc.returncode == 0, (proc.stdout + proc.stderr).strip()

    # ------------------------------------------------------------------ commits
    def commits(self, ref: str = "HEAD", limit: int = 500) -> list[Commit]:
        if not self.has_commits():
            return []
        proc = self._run(
            "log",
            f"-n{limit}",
            "--pretty=format:%H%x1f%h%x1f%an%x1f%ar%x1f%s",
            ref,
            check=False,
        )
        if proc.returncode != 0:
            return []
        result: list[Commit] = []
        for line in proc.stdout.splitlines():
            if not line.strip():
                continue
            parts = line.split("\x1f")
            if len(parts) < 5:
                continue
            sha, short, author, relative, subject = parts[:5]
            result.append(
                Commit(sha=sha, short=short, author=author, relative=relative, subject=subject)
            )
        return result

    def unique_commits(self, ref: str, base: str) -> set[str]:
        """Full SHAs of commits reachable from `ref` but not from `base`
        (the ``base..ref`` range that ``git log base..ref`` lists)."""
        if not self.has_commits():
            return set()
        proc = self._run("rev-list", f"{base}..{ref}", check=False)
        if proc.returncode != 0:
            return set()
        return {line.strip() for line in proc.stdout.splitlines() if line.strip()}

    def log_graph(self, ref: str = "HEAD", limit: int = 500) -> str:
        """ASCII commit graph of a ref (lazygit-style log view)."""
        proc = self._run(
            "log", "--graph", "--oneline", "--decorate", f"-n{limit}", ref, check=False
        )
        return proc.stdout if proc.returncode == 0 else proc.stderr

    # --------------------------------------------------------------------- diff
    def diff_branch_vs_current(self, branch: str) -> str:
        """Three-dot diff: changes on `branch` since it diverged from HEAD (GitHub-style compare)."""
        proc = self._run("diff", f"HEAD...{branch}", check=False)
        return proc.stdout if proc.returncode == 0 else proc.stderr

    def diff_current_vs_default(self, default: str) -> str:
        """Three-dot diff of the current branch against the default branch."""
        proc = self._run("diff", f"{default}...HEAD", check=False)
        return proc.stdout if proc.returncode == 0 else proc.stderr

    def diff_branch_vs_default(self, branch: str, default: str) -> str:
        """Three-dot diff of `branch` against the default branch."""
        proc = self._run("diff", f"{default}...{branch}", check=False)
        return proc.stdout if proc.returncode == 0 else proc.stderr

    def diff_commit(self, sha: str) -> str:
        """Commit message plus the diff against its parent(s)."""
        color_flag = "--color=always" if self.color else "--no-color"
        proc = self._run("show", color_flag, sha, check=False)
        return proc.stdout if proc.returncode == 0 else proc.stderr

    def diff_commit_vs_head(self, sha: str) -> str:
        proc = self._run("diff", sha, "HEAD", check=False)
        return proc.stdout if proc.returncode == 0 else proc.stderr

    def diff_file(self, path: str) -> str:
        proc = self._run("diff", "HEAD", "--", path, check=False)
        return proc.stdout if proc.returncode == 0 else proc.stderr

    # --------------------------------------------------------------------- merge
    def is_merging(self) -> bool:
        return self._run("rev-parse", "-q", "--verify", "MERGE_HEAD", check=False).returncode == 0

    def merge(self, branch: str, no_ff: bool = False) -> tuple[bool, str]:
        args = ["merge", "--no-edit"]
        if no_ff:
            args.append("--no-ff")  # always create a merge commit (two parents)
        args.append(branch)
        proc = self._run(*args, check=False)
        return proc.returncode == 0, (proc.stdout + proc.stderr).strip()

    def merge_abort(self) -> tuple[bool, str]:
        proc = self._run("merge", "--abort", check=False)
        return proc.returncode == 0, (proc.stdout + proc.stderr).strip()
