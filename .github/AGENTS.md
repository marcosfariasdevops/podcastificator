# .github

Rules for work on the workflows and actions; the root `AGENTS.md` still applies.

- Pin every action by its full commit SHA with the version in a comment (copy the style of `workflows/ci.yml`), start a workflow with `permissions: {}`, give each job only what it needs (`contents: read` for most), and check out with `persist-credentials: false`.
- The jobs run on `ubuntu-24.04`.
- Do not use the `pull_request_target` trigger: GitHub does not start it on a public repository unless an Actions policy allows it, and it gives pull requests from forks a write token. The review tier label comes from `scripts/dev/pr.sh` instead. Never put a title, branch name or body of a pull request into a shell command.
- What each workflow runs and why: [docs/testing.md](../docs/testing.md); the Flatpak and release ones: [docs/flatpak.md](../docs/flatpak.md) and [docs/releasing.md](../docs/releasing.md).
