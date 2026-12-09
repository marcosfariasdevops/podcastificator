Work in a worktree off `dev`: file an issue first if there is none (`tea issues create`), then `git worktree add -b <type>/<n>-<slug> ../podcastificator.worktrees/<type>-<n>-<slug> dev`. Never commit to `dev` or `main`.

Commands:
- dev: `uv run podcastifiator web --no-browser` (web UI on :8765; foreground, so agents run it in the background)
- status: `python3 scripts/status.py` (web UI answering, ollama instance and model up; exits 3 with a `next:` line if not)
- test: `uv run pytest`

No CI: run the gate, `uv run pytest`, before committing. Commit per step, Conventional Commits headers with `Refs #n`. Push and open a pull request into `dev` with `tea pulls create --base dev --head <branch> --title ... --description ...` (`Closes #n` in the body); the merge happens on Forgejo (`tea pulls merge --style merge <n>`), not locally. On a conflict, merge `dev` into the branch; do not rebase a pushed branch. `main` only via a PR from `dev`, when asked.
