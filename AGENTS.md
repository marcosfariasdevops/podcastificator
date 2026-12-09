Work in a worktree off `dev`: `mstack branch <issue>`, or `git worktree add -b <type>/<n>-<slug> ../podcastificator.worktrees/<type>-<n>-<slug> dev`. Never commit to `dev` or `main`.

Commands:
- dev: `uv run podcastifiator web --no-browser` (web UI on :8765; foreground, so agents run it in the background)
- status: `python3 scripts/status.py` (web UI answering, ollama instance and model up; exits 3 with a `next:` line if not)
- test: `uv run pytest`

Gate before finishing: `uv run pytest` and `mstack check`. Then `mstack pr open` (draft PR into `dev`) and `mstack pr finish --push`; the merge into `dev` happens on Forgejo. `main` only via a PR from `dev`, when asked.
