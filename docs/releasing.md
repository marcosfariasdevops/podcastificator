# Releasing

Releases are cut from `main`. A `v*` tag runs `.github/workflows/release.yml`: the tests, a check that the
tag matches the version in `pyproject.toml` and that `CHANGELOG.md` has its section, `uv build`, then a
PyPI upload with [trusted publishing](https://docs.pypi.org/trusted-publishers/) (no token), the Flatpak bundle
([flatpak.md](flatpak.md)), and last a GitHub release with the wheel, sdist and `podcastificator.flatpak` and that
section as its notes.

PyPI trusts the `release.yml` workflow in the `pypi` environment of this repository; that publisher is set up
once on pypi.org (Publishing → add a pending publisher, project `podcastificator`, workflow `release.yml`,
environment `pypi`). Without it the `pypi` job fails and no GitHub release is made.

Versions follow [SemVer](https://semver.org/). Before 1.0, a minor version (0.x.0) may break formats,
commands or files, and a patch (0.x.y) only fixes.

## Steps

1. On a branch off `dev`, set the version: `uv version 0.2.0` (or `uv version --bump minor`). It updates
   `pyproject.toml` and `uv.lock`; `podcastificator --version` reads it from there.
2. In `CHANGELOG.md`, rename `## [Unreleased]` to `## [0.2.0] - <date>`, add a new empty
   `## [Unreleased]` above it, and update the link references at the bottom. The entries come from the
   Conventional Commits since the last tag: `git log --oneline v0.1.0..dev --no-merges`.
   Add the release to `packaging/flatpak/io.github.marcosfariasdevops.Podcastificator.metainfo.xml` (newest first; a test checks it), and
   when the dependencies changed, rerun `uv run --with packaging python scripts/flatpak_deps.py`.
3. Pull request into `dev`, then a pull request from `dev` into `main`.
4. Tag the merge on `main` and push the tag:

   ```bash
   git fetch origin && git tag -a v0.2.0 -m v0.2.0 origin/main && git push origin v0.2.0
   ```

5. Watch the `release` run (`gh run watch`); the release shows up under Releases.

If the run fails before `pypi`, fix it, delete the tag (`git push --delete origin v0.2.0 && git tag -d v0.2.0`)
and tag again. `python3 scripts/release_notes.py v0.2.0` prints the notes the release will get.
