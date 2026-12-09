# Contributing

Thanks for helping with podcastificator. Bugs and ideas go in the [issues](https://github.com/marcosfariasdevops/podcastificator/issues); security problems go through [SECURITY.md](SECURITY.md). Everyone taking part follows the [Code of Conduct](CODE_OF_CONDUCT.md).

## Before you start

For anything beyond a small fix, open an issue first and say what you plan, so we can agree on the approach before you spend time on it. Read [docs/](docs/README.md) for what each command does and the [code map](docs/code-map.md) for where a change goes, and use the words of the [glossary](GLOSSARY.md). Everything a show needs differently belongs in its format in `formats/`, not in the code. [AGENTS.md](AGENTS.md) holds the full rules; this page is the short version.

## Building and checking

The host needs [uv](https://docs.astral.sh/uv/); it brings Python 3.12 and a static ffmpeg. Ollama is optional (the local AI features).

```sh
uv sync                                    # the dependencies and a bundled ffmpeg
uv run podcastificator web                  # the web UI on http://localhost:8765/
uv run pytest -n auto                      # the tests CI runs, over all cores
python3 scripts/status.py                  # is the web UI up, and the local model
```

The tests live in `tests/`; `cutlist.plan()` is pure and the main test surface. A change to what the user hears or sees gets a test, and a try on a real episode.

## Commits and pull requests

- Branch from `dev` as `<type>/<n>-<slug>` (`fix/12-split-gaps`), and open the pull request into `dev`, not `main`.
- Commit headers follow [Conventional Commits](https://www.conventionalcommits.org/): `fix(split): number pieces past the last clip`.
- Keep a pull request to one change, and say in its description which issue it closes (`Closes #12`).
- CI runs on the pull request and has to pass before it is merged. Don't rebase a branch after review starts; to catch up with `dev`, merge `dev` into it.

## Licence

By contributing you agree that your contribution is licensed under the [GPL v3 or later](LICENSE), like the rest of the project.
