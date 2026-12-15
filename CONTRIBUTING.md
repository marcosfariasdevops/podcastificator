# Contributing

Thanks for helping with podcastificator. Bugs and ideas go in the [issues](https://github.com/marcosfariasdevops/podcastificator/issues); security problems go through [SECURITY.md](SECURITY.md). Everyone taking part follows the [Code of Conduct](CODE_OF_CONDUCT.md).

## Before you start

For anything beyond a small fix, open an issue first and say what you plan, so we can agree on the approach before you spend time on it. Read [docs/](docs/README.md) for what each command does and the [code map](docs/code-map.md) for where a change goes, and use the words of the [glossary](GLOSSARY.md). Everything a show needs differently belongs in its format in `formats/`, not in the code. [AGENTS.md](AGENTS.md) holds the full rules; this page is the short version.

## Building and checking

The host needs [uv](https://docs.astral.sh/uv/); it brings Python 3.14 (the GNOME runtime's) and, through the dev group, a static ffmpeg. The window itself (`podcastificator app`) needs GTK 4, libadwaita and WebKitGTK 6.0, so check it in the Flatpak; `uv run podcastificator web` serves the same pages to a browser. Ollama is optional (the local AI features).

```sh
uv sync                                    # the dependencies and a bundled ffmpeg
uv run podcastificator web                  # the web UI on http://localhost:8765/
uv run pytest -n auto                      # the tests CI runs, over all cores
python3 scripts/status.py                  # is the web UI up, and the local model
```

The tests live in `tests/`; `cutlist.plan()` is pure and the main test surface. A change to what the user hears or sees gets a test, and a try on a real episode. [docs/testing.md](docs/testing.md) says what CI runs.

## Commits and pull requests

From issue to merge, with what each step runs:

```mermaid
flowchart TD
    issue["issue<br/>gh issue create"] --> start["sh scripts/dev/start.sh n<br/>worktree type-n-slug from origin/dev"]
    start --> commit["commit<br/>Conventional Commits, Refs #n"]
    commit --> test["uv run pytest tests/test_x.py<br/>only the tests you changed"]
    test --> commit
    commit --> pr["sh scripts/dev/pr.sh --body-file f<br/>draft pull request into dev"]
    pr --> label["review-tier.yml labels it<br/>review:skip, light, standard or deep"]
    pr --> ci["CI: uv run pytest -n auto<br/>the required test check"]
    label --> review["review at that tier<br/>none for skip"]
    review --> fixes["apply every finding, one push"]
    ci --> fixes
    fixes --> ready["gh pr ready n"]
    ready --> finish["sh scripts/dev/finish.sh n<br/>auto-merge into dev once test passes"]
    finish --> cleanup["finish.sh again: removes the worktree<br/>and branch, closes the issue"]
```

- Branch from `dev` as `<type>/<n>-<slug>` (`fix/12-split-gaps`), and open the pull request into `dev`, not `main`. `start.sh` makes the worktree and `pr.sh` opens the draft with `Closes #12`.
- Commit headers follow [Conventional Commits](https://www.conventionalcommits.org/): `fix(split): number pieces past the last clip`. Each commit ends with `Refs #12`.
- Keep a pull request to one change, and say in its description which issue it closes (`Closes #12`).
- CI runs on the pull request and has to pass before it is merged; run only the tests you changed before you push. Don't rebase a branch after review starts; to catch up with `dev`, merge `dev` into it.
- Every pull request gets a `review:<tier>` label from the paths it touches: `skip` for docs, `light` for tests, dev scripts and agent rules, `standard` for code, `deep` for the workflows, packaging, dependencies, `SECURITY.md` and the code that guards paths, the web server and the AI keys. A `skip` pull request merges once CI is green; the others wait for a review at their tier. The scripts and the rules are in [scripts/README.md](scripts/README.md) and [docs/testing.md](docs/testing.md).

The scripts need `gh` (logged in), `jq` and `git`. You can do every step by hand with `git` and `gh`: the scripts only save the typing. If you work from a fork, push your branch there and open the pull request into `dev` of this repository with `gh pr create --base dev`; the label is added for you, and a maintainer takes it from the review on.

## Licence

By contributing you agree that your contribution is licensed under the [GPL v3 or later](LICENSE), like the rest of the project.
