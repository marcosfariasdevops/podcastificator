# scripts

The tools around the app: dev helpers for git and GitHub, and the release and packaging scripts. Each shell script runs from any directory (`sh scripts/dev/<name>.sh`) and its header says what it takes. They need `git`, `gh` (logged in) and `jq`.

| File | What |
| --- | --- |
| `scripts/dev/start.sh` | starts or continues the work on an issue: a worktree `../podcastificator.worktrees/<type>-<n>-<slug>` on `<type>/<n>-<slug>` from `origin/dev`; prints its path |
| `scripts/dev/pr.sh` | pushes the branch and opens its draft pull request into `dev` with `Closes #n`, then labels it with its review tier |
| `scripts/dev/review-tier.sh` | the review a pull request gets, from the paths it touches: `skip`, `light`, `standard` or `deep`; `--pr <n>` or `--label <n>` also labels the pull request `review:<tier>` |
| `scripts/dev/finish.sh` | queues auto-merge for a pull request whose tier is `skip` or that was approved at its tier, then removes its worktree and branch and fast-forwards `dev`; `--sweep` does the clean-up for every merged branch |
| `scripts/dev/tests/` | the tests of those scripts, with a fake `gh`; `tests/test_review_tier.py` runs the review-tier one in CI |
| `scripts/status.py` | is the web UI answering, and are the Ollama instance and the model up |
| `scripts/eval_order.py` | scores the clip orderers on edited episodes, against the section order in `edit.md` |
| `scripts/release_notes.py` | prints the `CHANGELOG.md` section of one version, for the GitHub release notes |
| `scripts/flatpak_deps.py` | writes `packaging/flatpak/python-deps.json`, the dependencies as pinned wheel sources for the Flatpak build |

[docs/testing.md](../docs/testing.md) says how the tiers and auto-merge work.
