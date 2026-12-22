Work in a worktree off `dev`: file an issue first if there is none (`gh issue create`), then `git worktree add -b <type>/<n>-<slug> ../podcastificator.worktrees/<type>-<n>-<slug> dev`. Never commit to `dev` or `main`.

Commands:
- dev: `uv run podcastificator web --no-browser` (web UI on :8765; foreground, so agents run it in the background)
- status: `python3 scripts/status.py` (web UI answering, ollama instance and model up; exits 3 with a `next:` line if not)
- test: `uv run pytest` (`-n auto` spreads the whole suite over the cores)

The forge is GitHub (marcosfariasdevops/podcastificator); use `gh`, not `tea`. The old Forgejo repo (remote `forgejo`) is an archive: issue and pull request numbers up to #13 were carried over, Forgejo pull requests as closed issues.

CI (`.github/workflows/ci.yml`, job `test`) runs `uv run pytest -n auto` on every pull request and is the gate: run only the tests you changed before committing. Commit per step, Conventional Commits headers with `Refs #n`. Push and open a pull request into `dev` with `gh pr create --base dev --title ... --body ...` (`Closes #n` in the body); it merges on GitHub (`gh pr merge --merge <n>`) once CI is green, not locally. On a conflict, merge `dev` into the branch; do not rebase a pushed branch. `main` only via a PR from `dev`, when asked.

Review and merge: `sh scripts/dev/start.sh <n>` makes the worktree and `sh scripts/dev/pr.sh --body-file <file>` pushes and opens the draft into `dev` (the scripts are in `scripts/README.md`). `pr.sh` also labels the pull request `review:skip|light|standard|deep`, on every push, from the paths it touches (`scripts/dev/review-tier.sh`, rules in `docs/testing.md`). A `skip` pull request needs no review; for the others the agent of its tier (`.claude/agents/`: `reviewer-light`, `reviewer`, `reviewer-deep`) posts a comment review, from the author's account, whose first line is `Verdict: approve|request changes, tier <tier>, risk low|high`. Apply every finding in one push, mark it ready (`gh pr ready <n>`), then `sh scripts/dev/finish.sh <n>` queues auto-merge (it merges once `test` passes) and, run again after the merge, removes the worktree and branch. Do not merge by hand; `--sweep` cleans every merged branch.
