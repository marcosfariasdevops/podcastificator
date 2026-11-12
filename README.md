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

Re-run `render` as often as you like; only `prepare` is slow. It caches each clip in `work/` with a record of what
it was built from, so after you change a raw file, a speaker chain, the vocabulary or the Whisper model, the next
`prepare` redoes just the affected clips and leaves `edit.md` alone (`render` refuses until you do).
`prepare --reset-edit` regenerates `edit.md` (losing your edits); `prepare --rebuild` redoes every clip regardless.
`render --dry-run` prints what `edit.md` keeps and the episode length without touching audio.

### Editing `edit.md`

| You do | Result |
|---|---|
| delete words or whole lines | that audio is cut |
| leave `~~text~~` | cut. Auto-suggested cuts come pre-struck; remove the `~~` to keep them |
| fix a misheard word (`quiter` → `Cuité`) | audio kept, text just corrected |
| move a `## 004 · Guest` section | clips play in section order |
| delete a whole section | clip dropped |

Pauses longer than `edit.max_pause` are shortened automatically, and every clip is trimmed to its first and last word.

### Editing in the browser

```bash
uv run podcastifiator edit episodes/bdc-2026-11-06       # opens http://localhost:8765/
```

The same `edit.md`, as a page: click a word or drag across words to cut them (click again to restore), **Cut line**
on hover, **Drop clip** per clip, drag ⠿ to reorder, and **Listen as edited** or click a timestamp to hear a clip
with its cuts skipped. The header shows the episode length against the format's max as you go. **Save** (Ctrl+S)
writes `edit.md` with cuts as `~~text~~` and the old file kept as `edit.md.bak`; Ctrl+Z undoes. Saving refuses if
`edit.md` changed on disk since the page loaded. Words you corrected by hand in `edit.md` are flagged on load,
because saving from the page writes the transcript's spelling back.

## Show formats

Each show is one YAML file in `formats/`. See `formats/bom-dia-cuite.yaml`. It sets the file-name pattern,
the per-speaker filter chains (plain ffmpeg filters), cut phrases, pause handling, max duration, output
encoding and loudness, plus optional intro and outro music. To add a show, copy that file and change it.
Keys you leave out fall back to `DEFAULTS` in `src/podcastifiator/config.py`. A misspelled key or a bad value
is an error when the format loads.

Clips are ordered by the number in the file name (`001`, `003.1`, `003.2`, `004`…). Gaps in the numbering are flagged.

## Code map

| module | job |
|---|---|
| `config.py` | load and validate a format YAML over defaults, as typed settings |
| `clips.py` | find raw files, parse `NNN[.n]_Speaker`, order, flag gaps |
| `audio.py` | all ffmpeg calls: enhance chain, decode, two-pass loudness master |
| `transcribe.py` | the transcriber interface and its faster-whisper adapter |
| `prepared.py` | the `work/` cache: enhanced WAV + transcript per clip, rebuilt when its inputs change |
| `autocut.py` | regex suggestions for production talk at clip edges |
| `editdoc.py` | write `edit.md`, diff your edits back to word indices |
| `webui.py` | `podcastifiator edit`: `edit.md` as a web page (`webui.html`), saved back as a selection |
| `cutlist.py` | `plan()`: `edit.md` + transcripts → the episode's pieces in seconds (pure, the main test surface) |
| `render.py` | play a cut list: decode, splice, master |
| `episode.py` | the folder layout, wiring prepare/plan/render |

```bash
uv run pytest
```
