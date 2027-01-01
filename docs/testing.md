# Testing and the gate

What CI runs, what to run before you push, and how a pull request gets reviewed and merged.

## Before you push

```sh
uv sync                              # once, and after pyproject.toml or uv.lock changes
uv run pytest tests/test_split.py    # the tests you changed
python3 scripts/status.py            # optional: is the web UI up, and the local model
```

CI is the gate, so run only the tests you changed; the whole suite takes a while, since some tests run ffmpeg. `uv run pytest -n auto` runs all of it over the cores, and a change to something many tests share (`cutlist.py`, `config.py`, `conftest.py`) is worth that run. A change to what the user hears or sees also gets a try on a real episode: the tests check the cut list and the files, not how it sounds. `cutlist.plan()` is pure and the main test surface; the rest use a throwaway workspace from `tests/conftest.py` and the static ffmpeg that `uv sync` brings. The shell scripts under `scripts/dev` have their own tests in `scripts/dev/tests`, which `tests/test_review_tier.py` runs, against a throwaway git repository and a fake `gh`.

## What CI runs

`.github/workflows/ci.yml`, job `test`: `uv sync --locked` and `uv run pytest -n auto`, on every pull request into `dev` or `main` and again on every push to `dev`. The release pull request from `dev` into `main` skips it, because `dev` already ran the same code and the `v*` tag runs it again in `release.yml`. `test` is the required check. `flatpak.yml` builds the Flatpak and `release.yml` makes a release; see [Flatpak](flatpak.md) and [Releasing](releasing.md). Builds run in CI, not on a dev machine.

`kde.yml` builds and tests the Kirigami frontend in Fedora. It validates the installed desktop entry and runs the window against CLI fixtures with the default Qt style, the KDE style and Union, including the fallback for a missing Union plugin. A second job builds and installs the exact downloadable KDE Flatpak bundle and exercises import, transcript preparation, preview, render and the episode page inside its sandbox.

`windows.yml` builds the bundled CLI and native WinUI app on Windows x64. It exercises the machine protocol, a real Whisper/FFmpeg episode, and MSIX install/upgrade with runner-only signing. The unsigned MSIX candidate is retained as a CI artifact. The portable WinUI ZIP is extracted and its bundled CLI and native project library are tested after the MSIX is removed. The installed window is activated and its project library checked via UI Automation. Full interactive UI testing needs a Windows desktop.

`site.yml` checks the bilingual static website in `site/` when its files, icon or workflow change. The checks run with read-only permissions on pull requests and on path changes to `dev`; only a validated build from `main` can deploy to GitHub Pages. With Pages disabled it builds without publishing. Run `python3 site/check_site.py` locally; see [site setup](../site/README.md) for enabling Pages and the first deployment.

## Review tiers and auto-merge

How much review a pull request needs follows from the paths it touches. `scripts/dev/review-tier.sh` (tested by `scripts/dev/tests/review-tier-test.sh`) prints `skip`, `light`, `standard` or `deep`; the highest tier of any path wins, and a path it does not know, or a diff it cannot read, counts as code (`standard`).

| Tier | Paths |
|---|---|
| `skip` | `docs/`, `*.md` except `SECURITY.md`, `.github/ISSUE_TEMPLATE/`: no review |
| `light` | `AGENTS.md`, `CLAUDE.md`, `.claude/`, `.serena/`, `scripts/dev/`, `tests/`, `.gitignore`, `LICENSE`, the other dev tools in `scripts/` |
| `standard` | everything else: the code in `src/podcastificator/` and its page and formats |
| `deep` | `.github/workflows/`, `.github/actions/`, `scripts/dev/{finish,pr,review-tier}.sh`, `scripts/release_notes.py`, `scripts/flatpak_deps.py`, `packaging/` (the Flatpak sandbox and its permissions), `pyproject.toml`, `uv.lock`, `SECURITY.md`, `.claude/settings.json` and hooks, and the code [SECURITY.md](../SECURITY.md) puts in scope: `config.py` (path checks), `webui.py` (host and origin guards), `portal.py`, `settings.py`, `localai.py` and `aiprovider.py` |

`pr.sh` prints the tier after each push and labels the pull request `review:<tier>`. One opened without it, from a fork for example, gets its label from a maintainer with `sh scripts/dev/review-tier.sh --pr <n>`. The label only informs: `finish.sh` recomputes the tier on the head, with the base's copy of the script (so a pull request that changes the script never decides its own review, and a base without it counts as `standard`), and queues GitHub auto-merge when:

- the pull request is ready, not a draft, and not in conflict with `dev`; and
- its tier is `skip`, or the latest review by the pull request author's account on its head starts with `Verdict: approve` at that tier or above (for example `Verdict: approve, tier standard, risk low`; a verdict without a tier counts as `standard`; `Verdict: request changes` stops it, and `risk high` only adds the `risk:high` label).

GitHub then merges it once the required `test` check passes, and `--match-head-commit` keeps a later push from merging unreviewed. A review by anyone else does not open the merge: for a pull request from another contributor, a maintainer reads it and merges it on GitHub (`gh pr merge --merge <n>`).

The review itself is outside the gate: a person or an agent reads the diff against the base (`git diff origin/dev...HEAD`) and the code around it, and posts it as a comment review (`gh pr review <n> --comment --body-file <file>`) whose first line is the verdict.
