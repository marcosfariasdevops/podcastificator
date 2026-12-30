<div align="center">
  <img src="src/podcastificator/app/icon.svg" alt="Podcastificator" width="96" height="96" />
  <h1>Podcastificator</h1>
  <p>
    Raw recorded clips in, edited podcast out.<br />
    Clean up the audio, transcribe it with Whisper and edit the episode by striking words in its transcript, not by cutting waveforms.<br />
    Free software for editing podcasts locally. Cloud AI is optional.
  </p>
  <p>
    <a href="https://github.com/marcosfariasdevops/podcastificator/releases"><img src="https://img.shields.io/github/v/release/marcosfariasdevops/podcastificator?include_prereleases&label=release" alt="Release" /></a>
    <a href="https://github.com/marcosfariasdevops/podcastificator/actions/workflows/ci.yml"><img src="https://github.com/marcosfariasdevops/podcastificator/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
    <img src="https://img.shields.io/badge/platform-Linux%20(Flatpak)-4A86CF" alt="Platform: Linux (Flatpak)" />
    <a href="LICENSE"><img src="https://img.shields.io/badge/license-GPL--3.0--or--later-blue" alt="License: GPL-3.0-or-later" /></a>
    <a href="https://discord.gg/6YwrdjWSfZ"><img src="https://img.shields.io/badge/chat-Discord-5865F2?logo=discord&logoColor=white" alt="Discord" /></a>
  </p>
  <p>
    English · <a href="README.pt-BR.md">Português (Brasil)</a>
  </p>
  <p>
    <a href="#how-it-works">How it works</a> ·
    <a href="#features">Features</a> ·
    <a href="#install">Install</a> ·
    <a href="#quick-start">Quick start</a> ·
    <a href="#ai-features">AI features</a> ·
    <a href="#documentation">Documentation</a>
  </p>
</div>

## How it works

You record the episode as separate clips (a host's questions, a guest's WhatsApp audios) and drop them in. Podcastificator cleans each clip with the show's own ffmpeg chain, transcribes it and writes the whole episode as one editable text, `edit.md`. You cut audio by deleting text, then render a loudness-mastered file that is checked and scored.

```mermaid
flowchart LR
    raw["raw clips<br/>001_Host.m4a, 004_Guest.mp3, ..."] --> order["order and name<br/>numbers, WhatsApp clues, AI"]
    order --> enhance["enhance<br/>denoise, EQ, compress, level"]
    enhance --> transcribe["transcribe<br/>Whisper, word timestamps"]
    transcribe --> edit["edit.md<br/>suggested cuts struck through"]
    edit --> you(["you edit the text<br/>in the page or any editor"])
    you --> render["render<br/>auto fix, speed to fit, master"]
    render --> out["out/episode-v1.mp3<br/>checked and scored 0-100"]
    out -. "not right yet" .-> you
```

Every render is a new version beside the cuts it was made from, so going back to an earlier cut is one click.

## Features

| | What you get |
|---|---|
| **Edit by text** | Click or drag across words to cut them, drop or reorder whole clips, hear a clip as edited, undo, and see the episode length against the show's limit as you go. |
| **Clean audio** | Each speaker gets the show's ffmpeg filter chain (denoise, EQ, compression, levelling), with steps that apply only to noisy or clipped recordings. |
| **Transcription** | [faster-whisper](https://github.com/SYSTRAN/faster-whisper) on the CPU, with word timestamps and a vocabulary of names so it spells your guests right. |
| **Suggested cuts** | Production talk at the edges of a clip ("are we recording?", "tá gravando?") comes pre-struck, and you keep it by removing the strike. |
| **Clip ordering** | Unnumbered WhatsApp audios are ordered from their file names and tags, by alternating speakers, and from what they say; one long answer can be split into pieces. |
| **Quality checks** | Dead air, cuts on speech, filler words, clipping, dropouts, noisy clips and loudness, each with a timestamp that jumps to the word. |
| **Score** | Each render is rated 0-100 for audio and edit, so you can compare versions of the same show. |
| **Fit to length** | Auto fix moves cut edges to quiet moments; speed to fit plays the slowest clips faster, at the same pitch, until the episode fits. |
| **Show formats** | Everything that differs between shows (speakers, chains, cut phrases, length, loudness, intro and outro) lives in one YAML file per show. |
| **Optional AI** | Order check, retakes, cuts to fit, proper names and episode notes, from a local [Ollama](https://ollama.com/) model or the Claude, OpenAI or OpenCode API. |
| **Native window** | GTK 4 and libadwaita, light and dark style, desktop notifications when a long job ends, English and Brazilian Portuguese. |

## Install

**Windows x64 and Apple Silicon Macs (experimental)** — Extract the entire ZIP before opening `Podcastificator.exe` on Windows or `Podcastificator.app` on macOS. Keep the supporting files beside the executable. The app opens the editor in your default browser on this computer. Use Quit in the editor to stop the local server. Whisper downloads its model on first use. TinyASR is Linux-only. These preview builds lack publisher signatures and Apple notarization, so your system may block them.

**Linux** — Download `podcastificator.flatpak` from the [latest release](https://github.com/marcosfariasdevops/podcastificator/releases) and install it:

```bash
flatpak install --user podcastificator.flatpak
flatpak run io.github.marcosfariasdevops.Podcastificator                                  # the window
flatpak run --command=podcastificator io.github.marcosfariasdevops.Podcastificator --help # the command line
```

It needs the GNOME 51 runtime, which `flatpak install` pulls from Flathub. What is inside and which permissions it asks for: [Flatpak](docs/flatpak.md).

> [!NOTE]
> The first **Prepare** downloads the Whisper model (about 500 MB for `small`). Everything runs on the CPU, so a long episode takes a few minutes to prepare; rendering is quick.

On Linux x86-64, choose **TinyASR (experimental)** under **New project → Transcription model**. Auto detects Portuguese or English. Spanish and Italian share the same 34.1 MB download, including the shared voice detector. Choose another language to download its pack on the first Prepare. Files are verified against a pinned [TinyASR revision](https://huggingface.co/TelegramMessenger/TinyASR/tree/0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239/models) and reused offline. Custom vocabulary requires Whisper. Check word boundaries before cutting.

## Quick start

Open **Podcastificator** from the app launcher: create a project, add its audio, **Prepare**, edit in the page and **Export**.

Or from the command line (`podcastificator` here stands for `flatpak run --command=podcastificator io.github.marcosfariasdevops.Podcastificator`):

```bash
podcastificator new ~/Music/Podcastificator/my-show ~/Downloads/0*_* -f interview --title "My show"
podcastificator prepare ~/Music/Podcastificator/my-show    # enhance, transcribe, write edit.md
$EDITOR ~/Music/Podcastificator/my-show/edit.md           # cut by deleting text
podcastificator render ~/Music/Podcastificator/my-show     # out/my-show-v1.mp3, checked and scored
```

`interview` (a host and guests) and `solo` (one voice) are the starter formats; copy one to make your show's own ([Show formats](docs/formats.md)).

## AI features

The AI is optional and every feature can be switched off. On the first run Podcastificator asks whether to use it; on yes it installs [Ollama](https://ollama.com/) into its own data folder, starts it and pulls `llama3.2:3b`, so nothing leaves your computer. **Settings → AI → Local AI** runs that setup again, or points at the system's Ollama, another URL or another model.

To use a cloud model instead, pick **Claude (Anthropic API)**, **OpenAI API** or **OpenCode API** under **Settings → AI → AI provider** and add an API key. With a cloud provider, the transcripts the AI features read are sent to it. Claude defaults to `claude-opus-5-5`; an OpenAI-compatible server works through **Base URL**; OpenCode lists the paid chat models your account has enabled (not OpenCode Go, which is for coding agents, nor the free ones, which only answer inside OpenCode). The keys are kept in `ai.yaml`, readable only by you; `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` or `OPENCODE_API_KEY` in the environment wins over a saved key, and `PODCASTIFICATOR_AI` (`ollama`, `anthropic`, `openai`, `opencode`) over the saved provider.

## Where things live

| What | Where |
|---|---|
| Episodes | **Settings → General → Library**, by default `~/Music/Podcastificator` (`$PODCASTIFICATOR_EPISODES` overrides it) |
| Show formats | `formats/` in the config folder (`$PODCASTIFICATOR_FORMATS` overrides it), seeded with the bundled ones |
| Settings | `settings.json` and `ai.yaml` in the config folder |
| Config folder | `~/.var/app/io.github.marcosfariasdevops.Podcastificator/config/podcastificator` in the Flatpak, `~/.config/podcastificator` from a checkout |

## Documentation

How each step works is in [docs/](docs/README.md), with diagrams of the main flows:

- [Making an episode](docs/episodes.md): the commands, the folder, the `prepare` cache and editing `edit.md`
- [The web UI and the app window](docs/web-ui.md): the projects page, the editor, settings and the AI buttons
- [Ordering and splitting clips](docs/ordering.md): files without numbers, one long file cut into pieces
- [Quality checks](docs/quality.md): the checks, auto fix, speed to fit and the score
- [Show formats](docs/formats.md): the YAML that describes a show
- [Code map](docs/code-map.md): which module does what
- [Glossary](GLOSSARY.md): the words the app and the docs use

## Status

Before 1.0. It grew out of one show's workflow (Portuguese speech, WhatsApp audios) and is being made general: formats, commands and files can still change between minor versions, as [CHANGELOG.md](CHANGELOG.md) records. Releases are on [GitHub](https://github.com/marcosfariasdevops/podcastificator/releases); it is not on Flathub yet. What is planned is in the [issues](https://github.com/marcosfariasdevops/podcastificator/issues).

## Community and contributing

Questions, ideas and show-and-tell are welcome on [Discord](https://discord.gg/6YwrdjWSfZ). Bug reports, ideas and pull requests are welcome too: [CONTRIBUTING.md](CONTRIBUTING.md) says how to set up a checkout (`uv sync`, `uv run podcastificator web`) and how a change lands, and the [Code of Conduct](CODE_OF_CONDUCT.md) applies to everyone taking part. Report a vulnerability privately, as [SECURITY.md](SECURITY.md) says.

## Licence

GPL-3.0-or-later: see [LICENSE](LICENSE).

Podcastificator stands on [ffmpeg](https://ffmpeg.org/), [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [GTK](https://gtk.org/) and [libadwaita](https://gnome.pages.gitlab.gnome.org/libadwaita/), and, for the local AI features, [Ollama](https://ollama.com/).
