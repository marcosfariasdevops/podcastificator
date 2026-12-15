# Flatpak

podcastificator ships only as this Flatpak, for Linux. `packaging/flatpak/` packages `podcastificator app` as `io.github.marcosfariasdevops.Podcastificator`, with Python, the dependencies and the
window in one install; ffmpeg is the runtime's. Each release attaches `podcastificator.flatpak`:

```bash
flatpak install --user podcastificator.flatpak      # pulls org.gnome.Platform//51 from Flathub if needed
flatpak run io.github.marcosfariasdevops.Podcastificator                                  # the window
flatpak run --command=podcastificator io.github.marcosfariasdevops.Podcastificator --help # the CLI
```

It is not on Flathub yet. That needs screenshots in the metainfo.

## What is inside

- **Runtime:** org.gnome.Platform 51, the newest branch (Python 3.14, PyGObject, GTK 4, libadwaita and
  WebKitGTK 6.0, which the window uses). Move to each new GNOME branch when Flathub publishes it.
- **Python packages:** `python-deps.json`, every package a pinned file with its sha256, since flatpak-builder
  builds offline. `scripts/flatpak_deps.py` writes it: uv resolves `pyproject.toml`'s dependencies
  for Python 3.14 on x86_64, and each pin takes its best wheel from PyPI. static-ffmpeg is a dev dependency, so it is left out.
  Rerun it when the dependencies change:
  `uv run --with packaging python scripts/flatpak_deps.py`.
- **ffmpeg:** the runtime's `/usr/bin/ffmpeg` and `ffprobe` (freedesktop-sdk's build, shared libraries, with
  aac, libmp3lame, opus, vorbis, flac and the filters the formats use); with ffmpeg on PATH, `audio.py` never
  imports static-ffmpeg. `packaging/flatpak/smoke-audio.sh` checks each input format and the filters in CI.
- **PyAV:** a stub (`packaging/flatpak/av_stub.py`): faster-whisper imports `av`, but podcastificator decodes
  the audio itself, so the real one (~127 MB) is left out.
- **Ollama:** not shipped. On yes to the local AI (first run or Settings), podcastificator downloads the official
  `ollama-linux-<arch>.tar.zst` (~1.7 GB) into `~/.var/app/io.github.marcosfariasdevops.Podcastificator/data/ollama`, unpacking as it streams,
  keeps the models there, and runs its own `ollama serve` on a free port, as Alpaca does. The system's Ollama or one
  elsewhere is chosen under **Settings → AI → Local AI → Ollama instance**, no environment variable needed (`PODCASTIFICATOR_OLLAMA`
  still overrides it: `flatpak override --user --env=PODCASTIFICATOR_OLLAMA=http://127.0.0.1:11434 io.github.marcosfariasdevops.Podcastificator`).
- **Whisper models** download into the sandbox's cache on the first `prepare`.

## Permissions

| finish-arg | why |
|---|---|
| `--socket=wayland`, `--socket=fallback-x11`, `--share=ipc`, `--device=dri` | the window |
| `--socket=pulseaudio` | the page plays the audio previews |
| `--share=network` | Whisper and Ollama downloads, and the local servers on 127.0.0.1 |
| `--filesystem=xdg-music/Podcastificator:create` | the default episodes folder, Music/Podcastificator, and nothing else of the home folder |

How the app reaches files outside its sandbox:

```mermaid
flowchart TD
    app["Podcastificator in the sandbox"] --> music["Music/Podcastificator<br/>xdg-music, created on first use"]
    app --> own["its own config, data and cache<br/>~/.var/app/io.github.marcosfariasdevops.Podcastificator"]
    app -- "Add audio" --> chooser["page's file chooser<br/>the files you pick"]
    app -- "Settings → General → Library → Choose folder…" --> fc["FileChooser portal, portal.py"]
    fc --> doc["document portal path<br/>/run/user/uid/doc/id/folder"]
    doc --> kept["kept across restarts,<br/>revoked in GNOME Settings or flatpak permission-reset"]
    app -- "Export" --> save["save dialog, the file chooser portal"]
    app -- "a job ends in the background" --> notif["Notification portal"]
```

Everything else comes in through portals, so the app needs no wider `--filesystem`: audio files through the page's
file chooser, and another episodes folder through **Settings → General → Library → Choose folder…**, the FileChooser portal
(`portal.py`). The portal hands back a document portal path (`/run/user/<uid>/doc/<id>/<folder>`) that the app
keeps access to across restarts; Settings shows the folder's real path next to it. Revoke the access in GNOME
Settings → Apps → Podcastificator, or with `flatpak permission-reset io.github.marcosfariasdevops.Podcastificator`;
the app then falls back to Music/Podcastificator.

The configuration (`settings.json`, `ai.yaml`) and formats are in `~/.var/app/io.github.marcosfariasdevops.Podcastificator/config/podcastificator`, not in `~/.config`.
Ollama runs on the CPU: GPU access would need `--device=all`.

## Build

```mermaid
flowchart LR
    pr["pull request touching packaging/"] --> wf["flatpak.yml<br/>gnome-51 image"]
    manual["gh workflow run flatpak.yml"] --> wf
    tag["release.yml on a v* tag"] --> wf
    wf --> build["flatpak-builder<br/>offline, python-deps.json"]
    build --> smoke["install and check:<br/>CLI, ffmpeg formats,<br/>a transcription, GTK imports"]
    smoke --> art["flatpak artifact<br/>podcastificator.flatpak"]
    art -. "on a tag" .-> rel["attached to the GitHub release"]
```

Only in CI: `.github/workflows/flatpak.yml` builds the app in the `gnome-51` image from flathub-infra, installs
it and checks that the CLI runs, the runtime's ffmpeg handles every input format, a clip transcribes and GTK 4,
libadwaita and WebKitGTK 6.0 import. It runs on pull requests
that touch the packaging, on demand (`gh workflow run flatpak.yml`), and from `release.yml` on a tag, which
attaches the bundle to the GitHub release. The bundle is the `flatpak` artifact of the run.
