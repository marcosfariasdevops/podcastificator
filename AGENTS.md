Work in a worktree off `dev`: file an issue first if there is none (`gh issue create`), then `git worktree add -b <type>/<n>-<slug> ../podcastificator.worktrees/<type>-<n>-<slug> dev`. Never commit to `dev` or `main`.

Commands:
- dev: `uv run podcastificator web --no-browser` (web UI on :8765; foreground, so agents run it in the background)
- status: `python3 scripts/status.py` (web UI answering, ollama instance and model up; exits 3 with a `next:` line if not)
- test: `uv run pytest` (`-n auto` spreads the whole suite over the cores)

The forge is GitHub (marcosfariasdevops/podcastificator); use `gh`, not `tea`. The old Forgejo repo (remote `forgejo`) is an archive: issue and pull request numbers up to #13 were carried over, Forgejo pull requests as closed issues.

CI (`.github/workflows/ci.yml`, job `test`) runs `uv run pytest -n auto` on every pull request and is the gate: run only the tests you changed before committing. Commit per step, Conventional Commits headers with `Refs #n`. Push and open a pull request into `dev` with `gh pr create --base dev --title ... --body ...` (`Closes #n` in the body); it merges on GitHub (`gh pr merge --merge <n>`) once CI is green, not locally. On a conflict, merge `dev` into the branch; do not rebase a pushed branch. `main` only via a PR from `dev`, when asked.
