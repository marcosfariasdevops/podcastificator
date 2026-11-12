# podcastifiator

Raw recorded clips in, edited podcast out. You edit **text**, not waveforms.

```
raw/001_Host.m4a  ─┐   enhance (denoise, EQ, compress, level)
raw/003.1_Host.m4a ├─► transcribe (Whisper, word timestamps) ─► edit.md ─► render ─► out/<episode>.mp3
raw/004_Guest.mp3 ─┘   suggest cuts ("vou começar o primeiro áudio agora")      (you edit)    (loudness-mastered)
```

## Setup

```bash
uv sync            # Python deps + a bundled static ffmpeg (no system install needed)
```

The first `prepare` downloads the Whisper model (~500 MB for `small`). Everything runs on CPU.

## Making an episode

```bash
uv run podcastifiator new episodes/bdc-2026-11-06 ~/Downloads/0*_* -f bom-dia-cuite \
    --title "Bom dia Cuité — Palmas Paraíba (06/11/2026)"
# optional: add guest names to episodes/bdc-2026-11-06/episode.yaml → vocabulary: so Whisper spells them right
uv run podcastifiator prepare episodes/bdc-2026-11-06     # enhance + transcribe + edit.md
$EDITOR episodes/bdc-2026-11-06/edit.md                  # cut by deleting text
uv run podcastifiator render episodes/bdc-2026-11-06      # → out/bdc-2026-11-06.mp3, warns if over max duration
```

Re-run `render` as often as you like; only `prepare` is slow (and it caches in `work/`).

### Editing `edit.md`

| You do | Result |
|---|---|
| delete words or whole lines | that audio is cut |
| leave `~~text~~` | cut. Auto-suggested cuts come pre-struck; remove the `~~` to keep them |
| fix a misheard word (`quiter` → `Cuité`) | audio kept, text just corrected |
| move a `## 004 · Guest` section | clips play in section order |
| delete a whole section | clip dropped |

Pauses longer than `edit.max_pause` are shortened automatically, and every clip is trimmed to its first and last word.

## Show formats

Each show is one YAML file in `formats/`. See `formats/bom-dia-cuite.yaml`. It sets the file-name pattern,
the per-speaker filter chains (plain ffmpeg filters), cut phrases, pause handling, max duration, output
encoding and loudness, plus optional intro and outro music. To add a show, copy that file and change it.
Keys you leave out fall back to `DEFAULTS` in `src/podcastifiator/config.py`.

Clips are ordered by the number in the file name (`001`, `003.1`, `003.2`, `004`…). Gaps in the numbering are flagged.

## Code map

| module | job |
|---|---|
| `config.py` | load a format YAML over defaults |
| `clips.py` | find raw files, parse `NNN[.n]_Speaker`, order, flag gaps |
| `audio.py` | all ffmpeg calls: enhance chain, decode, two-pass loudness master |
| `transcribe.py` | faster-whisper → word timestamps (`work/*.words.json`) |
| `autocut.py` | regex suggestions for production talk at clip edges |
| `editdoc.py` | write `edit.md`, diff your edits back to word indices |
| `render.py` | kept words → time spans → spliced track |
| `episode.py` | the folder layout and the prepare/render pipeline |

```bash
uv run pytest
```
