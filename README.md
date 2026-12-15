# podcastificator

[![CI](https://github.com/marcosfariasdevops/podcastificator/actions/workflows/ci.yml/badge.svg)](https://github.com/marcosfariasdevops/podcastificator/actions/workflows/ci.yml)

Raw recorded clips in, edited podcast out. You edit **text**, not waveforms.

```
raw/001_Host.m4a  ─┐   enhance (denoise, EQ, compress, level)
raw/003.1_Host.m4a ├─► transcribe (Whisper, word timestamps) ─► edit.md ─► render ─► out/<episode>-v<N>.mp3
raw/004_Guest.mp3 ─┘   suggest cuts ("vou começar o primeiro áudio agora")      (you edit)    (loudness-mastered)
```

- Enhances each clip with the show's own ffmpeg chain, transcribes it with Whisper and writes `edit.md`: cut audio by deleting text.
- Renders loudness-mastered versions, checks them (dead air, cuts on speech, fillers, loudness) and scores them 0–100.
- Orders unnumbered WhatsApp audios, splits one long answer into pieces, speeds clips up to fit a length.
- A browser UI for all of it, and optional AI for the clip order, retakes, cuts to fit, names and episode text: local (Ollama), or the Claude (Anthropic) or OpenAI API.

## Setup

The host needs [uv](https://docs.astral.sh/uv/); it brings a Python podcastificator runs on and a static ffmpeg.

```bash
uv tool install podcastificator   # or: pipx install podcastificator
```

Or the app as a Flatpak: download `podcastificator.flatpak` from a release and `flatpak install --user podcastificator.flatpak`
([details](docs/flatpak.md)).

To run the latest code instead, from a checkout: `git clone https://github.com/marcosfariasdevops/podcastificator.git`,
`uv sync`, and `uv run podcastificator …` in it.

On the first interactive run, `podcastificator` asks whether to use the local AI features and, on yes,
installs Ollama (dnf, or the official script elsewhere), starts it and pulls `llama3.2:3b`. To run that setup again, open **Settings** in
`podcastificator web`.

To use a cloud model instead, pick **Claude (Anthropic API)** or **OpenAI API** under **AI provider** in **Settings**,
with an API key and a model (**List the models this key can use** fills the choices). The settings go to
`~/.config/podcastificator/ai.yaml`, readable only by you; `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` in the environment
wins over a saved key, and `PODCASTIFICATOR_AI` (`ollama`, `anthropic`, `openai`) over the saved provider. With a cloud
provider the transcripts the AI features read are sent to it. Claude defaults to `claude-opus-5-5`; an
OpenAI-compatible server works through **Base URL**.

The first `prepare` downloads the Whisper model (~500 MB for `small`). Everything runs on CPU.

Show formats live in `~/.config/podcastificator/formats` (`$PODCASTIFICATOR_FORMATS` to move them), which starts with a
copy of the bundled ones. `podcastificator web` keeps episodes in the folder chosen under **Settings → Library**, by default
`~/Music/Podcastificator` (your Music folder, whatever its name; `./episodes` in a checkout), or in
`$PODCASTIFICATOR_EPISODES`. App-wide settings are saved in `~/.config/podcastificator/settings.json`.

## Quick start

```bash
podcastificator web          # http://localhost:8765/ over ~/Music/Podcastificator: create, add audio, prepare, edit, export
```

To have the same page in its own window, with a launcher entry:
`uv tool install 'podcastificator[app]'`, then `podcastificator app --install` (or just `podcastificator app`).

Or from the command line:

```bash
podcastificator new ~/Music/Podcastificator/my-show-2026-11-06 ~/Downloads/0*_* -f bom-dia-cuite --title "My show"
podcastificator prepare ~/Music/Podcastificator/my-show-2026-11-06    # enhance + transcribe + edit.md
$EDITOR ~/Music/Podcastificator/my-show-2026-11-06/edit.md           # cut by deleting text
podcastificator render ~/Music/Podcastificator/my-show-2026-11-06     # → out/my-show-2026-11-06-v1.mp3
```

## Documentation

How each step works is in [docs/](docs/README.md): [making an episode](docs/episodes.md), [the web UI](docs/web-ui.md),
[ordering and splitting clips](docs/ordering.md), [quality checks](docs/quality.md), [show formats](docs/formats.md)
and the [code map](docs/code-map.md).

## Status

Before 1.0: releases are on [PyPI](https://pypi.org/project/podcastificator/) and [GitHub](https://github.com/marcosfariasdevops/podcastificator/releases), with what changed in [CHANGELOG.md](CHANGELOG.md). It is made for one show's workflow (Portuguese speech, WhatsApp audios), and the formats, commands and files still change between minor versions. What is planned is in the [issues](https://github.com/marcosfariasdevops/podcastificator/issues).

## Contributing and security

See [CONTRIBUTING.md](CONTRIBUTING.md) and the [Code of Conduct](CODE_OF_CONDUCT.md). Report a vulnerability privately, as [SECURITY.md](SECURITY.md) says.

## Licence

GPL-3.0-or-later: see [LICENSE](LICENSE).

podcastificator stands on [ffmpeg](https://ffmpeg.org/), [faster-whisper](https://github.com/SYSTRAN/faster-whisper) and, for the local AI features, [Ollama](https://ollama.com/).
