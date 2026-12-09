# podcastifiator

[![CI](https://github.com/marcosfariasdevops/podcastificator/actions/workflows/ci.yml/badge.svg)](https://github.com/marcosfariasdevops/podcastificator/actions/workflows/ci.yml)

Raw recorded clips in, edited podcast out. You edit **text**, not waveforms.

```
raw/001_Host.m4a  ─┐   enhance (denoise, EQ, compress, level)
raw/003.1_Host.m4a ├─► transcribe (Whisper, word timestamps) ─► edit.md ─► render ─► out/<episode>-v<N>.mp3
raw/004_Guest.mp3 ─┘   suggest cuts ("vou começar o primeiro áudio agora")      (you edit)    (loudness-mastered)
```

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

## Making an episode

```bash
uv run podcastifiator new episodes/bdc-2026-11-06 ~/Downloads/0*_* -f bom-dia-cuite \
    --title "Bom dia Cuité — Palmas Paraíba (06/11/2026)"
# optional: add guest names to episodes/bdc-2026-11-06/episode.yaml → vocabulary: so Whisper spells them right
uv run podcastifiator prepare episodes/bdc-2026-11-06     # enhance + transcribe + edit.md
$EDITOR episodes/bdc-2026-11-06/edit.md                  # cut by deleting text
uv run podcastifiator render episodes/bdc-2026-11-06      # → out/bdc-2026-11-06-v1.mp3, then -v2, ...; warns if over max duration
uv run podcastifiator check episodes/bdc-2026-11-06       # re-run every quality check without rendering
```

Or all of it in the browser:

```bash
uv run podcastifiator web                                # opens http://localhost:8765/ over episodes/
```

The page files every project in `episodes/` in folders by format, then year, then month, each episode with where it
stands. **New episode** asks for a title, a format and a date (kept as `date:` in `episode.yaml`; inside a folder it
starts in that folder's format and month) and makes an empty episode folder named after the title and date. Projects
made before the date field are filed by a dd/mm/yyyy in their title or folder name. **New project** makes a new show format in
`formats/`: a name, the format to start from (its audio cleanup, speaker rules and cut phrases are copied) and the
main settings (vocabulary, max duration, language, editing gaps and pauses, speed-up, output type, bitrate and
loudness). Anything else is edited in the YAML file. Each project shows four steps. **Add audio**: drop files or
pick them, and they are numbered in play order the way `new` does it; files added later go after the clips already
there, and a file already in `raw/` is skipped. **Prepare** runs `prepare`. **Open editor** opens the editor below at
`/p/<project>/`. **Export** renders the saved `edit.md` and lists every render to download, with its score.

### Files without numbers

`new` orders the copies in `raw/` and renames them to `NNN_Speaker.ext` through this chain:

1. Numbered files keep their number.
2. Clues: a WhatsApp counter in the name (`PTT-20261106-WA0012`), then the `creation_time` tag. The file's modified
   time is never used.
3. Alternation of Host and Guest around the clued files.
4. In `prepare`, content ordering. It always runs a heuristic (greeting first, goodbye last, an answer after a
   question). The local model (Ollama, `PODCASTIFIATOR_LLM` picks it, default `llama3.2:3b`) is used when its server runs, and only for a fresh `edit.md` when the order was
   uncertain.

Every guess prints a warning, for example `005_Guest.mp3 ← guest-a.mp3 (placed by alternation, check it)`.
`new --dry-run` previews and writes nothing. The result is recorded under `auto_order:` in `episode.yaml`.
The speaker comes from the format's `speaker_rules`; a file no rule matches is named `NNN_Unknown`, and `prepare`
refuses until it is renamed. Each `## ` heading in `edit.md` carries an `<!-- order: ... -->` comment saying how the
clip got its place.

A file that is byte-identical to one already given (a WhatsApp audio downloaded twice, `guest (1).mp3`) is skipped
with a warning before the chain runs, and the copy marked `(1)` is the one dropped. Two identical files already in
`raw/` draw a warning from `prepare`, and the second is not removed.

### One long file

When one speaker sends every answer in one long file, cut it into pieces named to fill the gaps between the other
clips. Say the host sent `001`, `003`, `005` and `007`, and the guest's file is `002_Guest.mp3`:

```bash
uv run podcastifiator split episodes/bdc-2026-11-06 002 --dry-run   # shows the pieces, writes nothing
uv run podcastifiator split episodes/bdc-2026-11-06 002             # asks first, then writes 002, 004 and 006
```

The pieces take the numbers missing between the other clips, and the source's own number can be reused. `--pieces N` with more pieces than gaps continues past the last clip. The `--fill`
and `--no-fill` flags skip the question. `--no-fill` numbers the pieces `002.1`, `002.2`, and so on instead. Cuts
fall in the longest pauses with speech on both sides. `--at 1:23 --at 3:45` cuts where you say. The original
moves to `raw/original/`, and nothing is deleted. Then run `prepare`. If `edit.md` already exists, run
`prepare --reset-edit`, because it still lists the old clip.

The web editor (`podcastifiator edit`) can split too: **Split…** under a clip opens a dialog with the clip's
transcript divided into the pieces. Click a word to cut just before it, click a ✂ to remove a cut, or set the number
of pieces to place the cuts at the longest pauses (marked ‖); each piece has a ▶ to hear it. Confirming writes the pieces, prepares them, and puts them in the clip's place in `edit.md`. Cuts in
the other clips are kept, and the split clip's struck words become auto-cut suggestions. Save your changes first.

### Quality checks

`prepare` and `render` check the audio and list what they find as warnings, with timestamps:

| stage | finds |
|---|---|
| raw files (`prepare`) | clipping (flat-topped or full-scale bursts), dropouts (short digital-zero holes mid-speech) |
| prepared clips (`prepare`) | silent clips, clips more than `check.clip_spread` LU off the median clip, noisy clips (estimated SNR below `check.snr_min` dB) |
| rendered episode (`render`) | dead air longer than `check.silence_min`, mapped back to the clip and second it came from (e.g. `004_Guest @ 2:09`); loudness off target by more than `check.loudness_tolerance`; true peak above −1 dBTP; loudness range above `check.lra_max` LU; cuts that land on speech; filler words kept (`check.fillers`) |

Dead air usually means Whisper stretched a word over a pause, so pause shortening never saw it. Cut or trim
that word in `edit.md`. A cut on speech usually means Whisper ended a word early: keep or strike one more word
there. Thresholds live under `check:` in the format. Echo/reverb isn't detected yet.

#### Auto fix

`render` fixes two problems from the audio itself, without touching `edit.md` (`edit.auto_fix: false` in the format
turns it off). Whisper's timestamps often end a word early or start it late, so a cut placed from them clips the
word: each cut edge moves to the nearest quiet moment, up to 0.4 s forward at an end and 0.25 s back at a start.
And a pause Whisper folded into a word, which pause shortening never sees, is cut to `edit.max_pause`. `check`
measures a render as it was played, auto-fixed or not. Filler words are your call: the web editor counts the
ones still kept and **Strike them** strikes them all as one change you can undo.

A render made without auto fix (before it existed, or with it off) can be fixed afterwards: **Fix** on it under
Renders, or `podcastifiator render --fix out/<name>-v2.mp3 <episode>`, plays that render's own cut list again,
auto-fixed, into the next version. The original stays, and edit.md is not read.

#### Speed to fit

When the edit runs over `max_duration`, `render` can speed clips up to fit, at the same pitch, up to
`edit.max_speedup` times as fast (`1.15` in `bom-dia-cuite`; `1`, the default, turns it off). It never happens on its
own: the web editor shows a **Speed up to fit** toggle in the Edit step once the edit crosses the limit, and from the
command line it is `render --speed-to-fit` (`--dry-run` too). A fix of a render keeps that render's speed and target. The slowest clips go
first: each clip's pace is the syllables it keeps per second, and a target pace rises until the episode fits, so a
slow answer speeds up to meet the brisker ones and a clip already faster than the target plays as recorded. Intro,
outro and the gaps between clips stay as they are. A note lists each clip sped up (`004_Guest ×1.12`), and when even
`max_speedup` is not enough, the OVER note says so: then cut more. With the toggle on, the web editor's length, the running order (`×1.08` by
each clip sped up) and `render --dry-run --speed-to-fit` show the fitted length, and `check` times its findings in the sped-up render.

By default the speed-up aims at `max_duration` exactly. To aim elsewhere, set a **target**: with the toggle on, the editor
shows a mm:ss field prefilled with the limit, and the command line takes `render --speed-to-fit --target 12:10` (`--dry-run`
too). It can be any time up to the edit's length as recorded, even above `max_duration` (a longer target speeds up less and ends over the limit; a target at or past the recorded length speeds nothing up), and `edit.max_speedup` still caps the speed-up: if the target is out of reach,
the note reads `OVER target 12:10 by 20s even at ×1.15`. Preview, render, export and a fix all use the same target.

When over the limit the web editor also offers **Suggest cuts to fit**: the local model's whole-line cuts (least essential first, adding up to the overage) as proposals to accept. With both on, the cuts shorten the edit and the speed-up covers the rest.

#### Score

`render` and `check` also score the render 0–100, kept beside it as `out/<name>-vN.score.json` and shown on each
render in the web editor's Renders drawer with the
warnings it found. Every place in a clip a warning names (`003_Host @ 0:22.3`) is a link there: it scrolls to that
word, outlines it and plays the moment as edited. Each metric scores 100 when good and falls linearly to 0 when bad;
**audio** averages loudness on target, headroom, loudness range, clip match and background noise, **edit**
averages dead air, cuts on speech, fillers per minute and fit to `max_duration`, and the score is the mean of the
two (90+ great, 75+ good, 50+ fair). The score compares renders of the same show; the notes say where to fix.

Re-run `render` as often as you like; only `prepare` is slow. It caches each clip in `work/` with a record of what
it was built from, so after you change a raw file, a speaker chain, the vocabulary or the Whisper model, the next
`prepare` redoes just the affected clips and leaves `edit.md` alone (`render` refuses until you do).
`prepare --reset-edit` regenerates `edit.md` (losing your edits); `prepare --rebuild` redoes every clip regardless.
`render --dry-run` prints what `edit.md` keeps and the episode length without touching audio.

Renders never overwrite each other: each one is a new version in `out/` (`<episode>-v1.mp3`, `-v2`, ...) with the
`edit.md` it was made from saved beside it (`<episode>-v1.edit.md`). To go back to an earlier cut, copy that file over
`edit.md`, or use **Load these cuts** in the web editor. `--out` writes to a file you name instead (overwriting it). `check` checks the newest render.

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

**Find retakes** (Edit step) asks the local model for false starts and production talk inside clips, shown underlined
and listed with **Cut** / **Cut all**; nothing is cut until you accept, and the button is greyed with the reason when
the local AI is not set up.

**Suggest names** (Prepare step) lists proper names the local model finds in the transcripts with checkboxes; checked
ones are appended to `vocabulary` in episode.yaml, and Whisper uses them from the next **Prepare…**, which is not
started for you.

**Generate episode text** (Steps tab) asks the local model for a title, a short description and topic bullets from the
text you kept, writes them to `out/<name>-notes.md` and shows them in an editable box with **Copy**; generating again
keeps the previous file as `.bak`.

The same `edit.md`, as a page: click a word or drag across words to cut them (click again to restore), **Cut line**
on hover, **Drop clip** per clip, drag ⠿ to reorder, and **Listen as edited** or click a timestamp to hear a clip
with its cuts skipped. The header shows the episode length against the format's max as you go. **Save** (Ctrl+S)
writes `edit.md` with cuts as `~~text~~` and the old file kept as `edit.md.bak`; Ctrl+Z undoes. Saving refuses if
`edit.md` changed on disk since the page loaded. Words you corrected by hand in `edit.md` are flagged on load,
because saving from the page writes the transcript's spelling back. **Renders** opens a drawer listing every file
in `out/`, newest first, to play in the page, each with the cut list it was made from. **Load these cuts** brings
a render's cuts back into the page as unsaved changes (Ctrl+Z undoes); Save writes them to `edit.md`.

The page runs the other steps too, one at a time, with progress and results in a strip under the length:
**Render** (in the header and the Renders drawer) writes the saved `edit.md` as the next version in `out/` and
lists what its checks found, with its score; **Check** on a render re-runs every quality check against it and scores it again; **Prepare…** sets
the episode's vocabulary (saved to `episode.yaml`) and redoes out-of-date clips, optionally every clip or a fresh
`edit.md` (the old one kept as `edit.md.bak`). Each asks you to save first. `edit` still needs a `prepare` first
when a clip is out of date; `podcastifiator web` creates episodes and prepares them from the browser.

The **Sorting** selector offers "Off (as received)" plus one entry per method; methods that could not run are greyed
with the reason. Choosing one reorders the page only: Save writes it, Ctrl+Z undoes. Each clip has a badge for how it
got its place, in the warning colour for guesses.

## Show formats

Each show is one YAML file in `formats/`. See `formats/bom-dia-cuite.yaml`. It sets the file-name pattern,
the per-speaker filter chains (plain ffmpeg filters; a step can apply only to clips whose raw recording is
noisy or clipped, e.g. `{filter: afftdn, when: snr < 35}`), cut phrases, pause handling, max duration, output
encoding and loudness, plus optional intro and outro music. To add a show, copy that file and change it.
Keys you leave out fall back to `DEFAULTS` in `src/podcastifiator/config.py`. A misspelled key or a bad value
is an error when the format loads.

`speaker_rules` maps a file's codec and handler to its speaker when the name has none, first match wins, e.g.
`{codec: aac, handler: Core Media, speaker: Host}` then `{default: Guest}` in `bom-dia-cuite`.

Clips are ordered by the number in the file name (`001`, `003.1`, `003.2`, `004`…). Gaps in the numbering are flagged.
Files without numbers: see "Files without numbers".

## Code map

| module | job |
|---|---|
| `config.py` | load and validate a format YAML over defaults, as typed settings |
| `clips.py` | find raw files, parse `NNN[.n]_Speaker`, order, flag gaps and identical copies |
| `autoorder.py` | order and name raw files with no number: clues, speaker_rules, alternation; the auto_order record |
| `contentorder.py` | propose a play order from transcripts: heuristic, optional local model |
| `aiassist.py` | the local model's suggestions on an edit: retakes to cut, cuts to fit max_duration, episode text, vocabulary names (more in later features) |
| `audio.py` | all ffmpeg calls: enhance chain, decode, loudness measurement, two-pass master |
| `transcribe.py` | the transcriber interface and its faster-whisper adapter |
| `prepared.py` | the `work/` cache: enhanced WAV, transcript and per-clip check results, rebuilt when its inputs change |
| `autocut.py` | regex suggestions for production talk at clip edges |
| `editdoc.py` | write `edit.md`, diff your edits back to word indices |
| `webui.py` | `podcastifiator edit`: `edit.md` as a web page (`webui.html`), saved back as a selection; `podcastifiator web`: every project (`projects.html`), created, given audio, prepared and exported |
| `cutlist.py` | `plan()`: `edit.md` + transcripts → the episode's pieces in seconds (pure, the main test surface) |
| `render.py` | play a cut list: decode, splice, master |
| `fix.py` | auto fix: cut edges moved to quiet moments, hidden pauses shortened, before render and check |
| `check.py` | quality checks on raw files, prepared clips and the rendered episode, as notes with timestamps |
| `score.py` | the checks' measurements rated 0–100: audio, edit, overall |
| `split.py` | `split`: cut one long clip into pieces, name them to fill the gaps (pure planning, pauses, ffmpeg writes) |
| `episode.py` | the folder layout, wiring prepare/plan/render |

```bash
uv run pytest
```

## Status

Before 1.0 and without releases: run it from a checkout of `main`. It is made for one show's workflow (Portuguese speech, WhatsApp audios), and the formats, commands and files still change. What is planned is in the [issues](https://github.com/marcosfariasdevops/podcastificator/issues).

## Contributing and security

See [CONTRIBUTING.md](CONTRIBUTING.md) and the [Code of Conduct](CODE_OF_CONDUCT.md). Report a vulnerability privately, as [SECURITY.md](SECURITY.md) says.

## Licence

GPL-3.0-or-later: see [LICENSE](LICENSE).

podcastifiator stands on [ffmpeg](https://ffmpeg.org/), [faster-whisper](https://github.com/SYSTRAN/faster-whisper) and, for the local AI features, [Ollama](https://ollama.com/).
