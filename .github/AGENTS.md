# .github

Rules for work on the workflows and actions; the root `AGENTS.md` still applies.

- Pin every action by its full commit SHA with the version in a comment (copy the style of `workflows/ci.yml`), start a workflow with `permissions: {}`, give each job only what it needs (`contents: read`, and `pull-requests: write` only for the labelling job), and check out with `persist-credentials: false`.
- The jobs run on `ubuntu-24.04`.
- `workflows/review-tier.yml` runs on `pull_request_target`, so it has a write token on pull requests from forks. It must only check out the base, and run the base's `scripts/dev/review-tier.sh`, which reads the diff through the API. Never check out, build or run the pull request head in a workflow with that trigger, and never put a title, branch name or body of a pull request into a shell command.
- What each workflow runs and why: [docs/testing.md](../docs/testing.md); the Flatpak and release ones: [docs/flatpak.md](../docs/flatpak.md) and [docs/releasing.md](../docs/releasing.md).
