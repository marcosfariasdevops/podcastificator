# podcastifiator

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
- A browser UI for all of it, and optional local AI (Ollama) for retakes, cuts to fit, names and episode text.

## Setup

The host needs [uv](https://docs.astral.sh/uv/); it brings Python 3.12 and a static ffmpeg.

```bash
git clone https://github.com/marcosfariasdevops/podcastificator.git && cd podcastificator
uv sync            # Python deps + a bundled static ffmpeg (no system install needed)
sudo dnf install ollama   # optional local AI; the first run (or Settings in podcastifiator web) pulls the model into its own ollama serve on a free port, stopped on exit
```

On the first interactive run, `podcastifiator` asks whether to use the local AI features and, on yes,
installs Ollama (dnf, or the official script elsewhere), starts it and pulls `llama3.2:3b`. To run that setup again, open **Settings** in
`podcastifiator web`.

The first `prepare` downloads the Whisper model (~500 MB for `small`). Everything runs on CPU.

## Quick start

```bash
uv run podcastifiator web          # http://localhost:8765/ over episodes/: create, add audio, prepare, edit, export
```

Or from the command line:

```bash
uv run podcastifiator new episodes/my-show-2026-11-06 ~/Downloads/0*_* -f bom-dia-cuite --title "My show"
uv run podcastifiator prepare episodes/my-show-2026-11-06    # enhance + transcribe + edit.md
$EDITOR episodes/my-show-2026-11-06/edit.md                 # cut by deleting text
uv run podcastifiator render episodes/my-show-2026-11-06     # → out/my-show-2026-11-06-v1.mp3
```

## Documentation

How each step works is in [docs/](docs/README.md): [making an episode](docs/episodes.md), [the web UI](docs/web-ui.md),
[ordering and splitting clips](docs/ordering.md), [quality checks](docs/quality.md), [show formats](docs/formats.md)
and the [code map](docs/code-map.md).

## Status

Before 1.0 and without releases: run it from a checkout of `main`. It is made for one show's workflow (Portuguese speech, WhatsApp audios), and the formats, commands and files still change. What is planned is in the [issues](https://github.com/marcosfariasdevops/podcastificator/issues).

## Contributing and security

See [CONTRIBUTING.md](CONTRIBUTING.md) and the [Code of Conduct](CODE_OF_CONDUCT.md). Report a vulnerability privately, as [SECURITY.md](SECURITY.md) says.

## Licence

GPL-3.0-or-later: see [LICENSE](LICENSE).

podcastifiator stands on [ffmpeg](https://ffmpeg.org/), [faster-whisper](https://github.com/SYSTRAN/faster-whisper) and, for the local AI features, [Ollama](https://ollama.com/).
