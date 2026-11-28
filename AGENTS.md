# AGENTS.md — working conventions for this repository

- The agent may **commit and push at any time** (the `main` branch is pushed to
  `origin`, i.e. `git@github-mygit:proehlen/mygit.git`). No need to ask first.
- **Never rewrite history.** No force-push, no `rebase -i`, no `commit --amend`
  on pushed commits, no `reset --hard` on shared branches.
- If something needs to be undone, do it as a **subsequent commit** — e.g.
  `git revert <sha>` — so the history stays append-only.
