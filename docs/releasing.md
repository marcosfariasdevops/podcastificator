# Releasing

Releases are cut from `main`. A `v*` tag runs `.github/workflows/release.yml`: the tests, a check that the
tag matches the version in `pyproject.toml` and that `CHANGELOG.md` has its section, the [GTK Flatpak](flatpak.md), two browser-launcher desktop builds, the [KDE Flatpak](kde.md) and the [Windows native preview](windows.md).
All must pass before publication. The GitHub release includes the notes, `podcastificator.flatpak`,
`Podcastificator-Windows-x64.zip`, `Podcastificator-macOS-arm64.zip`, `podcastificator-kde.flatpak` and `Podcastificator-Windows-native-x64.zip`.
The WinUI portable ZIP is an unsigned preview: extract it in full and launch `Podcastificator.exe`. The MSIX candidate remains a CI-only artifact until production signing is available. The release tests the extracted native ZIP's bundled CLI and project library, the KDE Flatpak bundle, and the MSIX install/upgrade with runner-only signing.

The desktop workflow runs on Windows x64 and macOS arm64 runners. It can also be dispatched without publishing.
Each runner installs the locked production dependencies, bundles a SHA-256 checked build of
[Jellyfin FFmpeg](https://github.com/jellyfin/jellyfin-ffmpeg/releases/tag/v8.1.4-1)
and freezes the local browser launcher using PyInstaller. The executable imports Whisper, round-trips
an MP3 and requests the home page and formats over loopback before archiving. This test does not download
Whisper weights. Before a stable rollout, test a full transcription on both systems, arrange code signing
and Apple notarization, and review distribution notices for the bundled dependencies.

To preflight the release workflows without publishing, run the release workflow manually on the candidate branch. The same preflight runs on pull requests modifying the release workflow, including release promotion. The read-only staging job downloads all five packages and the notes, rejects missing or empty files, and records their SHA-256 hashes. The publishing job runs for version-tag pushes (and the explicitly scoped RC promotion below) and verifies those hashes before creating the release. Inspect all package artifacts before tagging.

For this specific release candidate, the reviewed main promotion changing the package version to
`0.9.0rc1` also triggers the same full pipeline. Only after all jobs pass, it creates the
`v0.9.0rc1` tag on that exact commit and publishes a GitHub prerelease (not Latest). It refuses
to reuse a tag pointing elsewhere and never overwrites an existing release. Stable releases
continue to require a matching version tag. The prerelease retains the explicit manual acceptance
gate for stable 0.9.0; see [native acceptance](native-acceptance.md). The release also publishes
`SHA256SUMS` for the five packages.

Release numbers follow the [SemVer](https://semver.org/) core; Python release candidates use PEP 440 spelling (e.g. 0.9.0rc1). Before 1.0, a minor version (0.x.0) may break formats,
commands or files, and a patch (0.x.y) only fixes.

## Stable/tag-driven steps

```mermaid
flowchart TD
    branch["branch off dev<br/>uv version, CHANGELOG, metainfo"] --> pr1["pull request into dev"]
    pr1 --> pr2["pull request dev → main"]
    pr2 --> tag["tag vX.Y.Z on main, push it"]
    rel --> desktop["Windows x64 and macOS arm64 ZIPs"]
    tag --> rel["release.yml"]
    rel --> tests["tests"]
    rel --> ver["tag matches pyproject.toml,<br/>CHANGELOG has its section"]
    rel --> fp["GTK Flatpak bundle"]
    rel --> kde["KDE Flatpak bundle"]
    rel --> win["WinUI portable ZIP"]
    desktop --> stage["stage: verify five assets and notes"]
    tests --> stage
    ver --> stage
    fp --> stage
    kde --> stage
    win --> stage
    stage --> gh["GitHub release: five assets and notes<br/>tag push only"]
```

1. On a branch off `dev`, set the version: `uv version 0.3.0` (or `uv version --bump minor`). It updates
   `pyproject.toml` and `uv.lock`; `podcastificator --version` reads it from there.
2. In `CHANGELOG.md`, rename `## [Unreleased]` to `## [0.3.0] - <date>`, add a new empty
   `## [Unreleased]` above it, and update the link references at the bottom. The entries come from the
   Conventional Commits since the last tag: `git log --oneline v0.2.0..dev --no-merges`.
   Add the release to `packaging/flatpak/io.github.marcosfariasdevops.Podcastificator.metainfo.xml` (newest first; a test checks it), and
   when the dependencies changed, rerun `uv run --with packaging python scripts/flatpak_deps.py`.
3. Pull request into `dev`, then a pull request from `dev` into `main`.
4. For the normal tag-driven flow, tag the merge on `main` and push the tag (the one-time RC promotion above does this automatically):

   ```bash
   git fetch origin && git tag -a v0.3.0 -m v0.3.0 origin/main && git push origin v0.3.0
   ```

5. Watch the `release` run (`gh run watch`); the release shows up under Releases.

If the run fails, fix it, delete the tag (`git push --delete origin v0.3.0 && git tag -d v0.3.0`)
and tag again. `python3 scripts/release_notes.py v0.3.0` prints the notes the release will get.
