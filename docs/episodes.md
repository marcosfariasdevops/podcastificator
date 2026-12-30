# Making an episode

## Find projects

Run `podcastificator project list` to see the folder name, stage and title of each project.
Use `--root PATH` to override the episodes folder from `PODCASTIFICATOR_EPISODES` or Settings.
The CLI includes folders with spaces or accented letters. The web editor only accepts folder names
matching `[A-Za-z0-9][A-Za-z0-9._-]{0,99}`. Projects appear in order of most recently modified `episode.yaml`. A missing folder gives an empty list.

```bash
podcastificator project list --root ./episodes --json
```

The command skips AI setup and prints one JSON document on success. An empty library returns
`{"version": 1, "projects": []}`. Each project has a folder `name`, a `title`, an ISO `date`, a show
`format`, a `stage`, an `outdated` flag for stale prepared audio, and lists of `clips`, `warnings` and
`renders`. Stages are `audio` (no clips), `prepare`, `edit` and `done` (has an export). A broken
episode can have just `name`, `title` and `error`. This snapshot reads files on disk. Only the
running web server knows about its active jobs.

## The command line

```bash
uv run podcastificator new episodes/bdc-2026-11-06 ~/Downloads/0*_* -f bom-dia-cuite \
    --title "Bom dia Cuité — Palmas Paraíba (06/11/2026)"
# optional: add guest names to episodes/bdc-2026-11-06/episode.yaml → vocabulary: so Whisper spells them right
uv run podcastificator prepare episodes/bdc-2026-11-06     # enhance + transcribe + edit.md
$EDITOR episodes/bdc-2026-11-06/edit.md                  # cut by deleting text
uv run podcastificator render episodes/bdc-2026-11-06      # → out/bdc-2026-11-06-v1.mp3, then -v2, ...; warns if over max duration
uv run podcastificator check episodes/bdc-2026-11-06       # re-run every quality check without rendering
```

`new` numbers and names clips that came without numbers, and `split` cuts one long file into pieces: see
[Ordering and splitting clips](ordering.md). What `render` and `check` look for is in [Quality checks](quality.md).

Re-run `render` as often as you like; only `prepare` is slow. It caches each clip in `work/` with a record of what
it was built from, so after you change a raw file, a speaker chain, the vocabulary or the Whisper model, the next
`prepare` redoes just the affected clips and leaves `edit.md` alone (`render` refuses until you do).
`prepare --reset-edit` regenerates `edit.md` (losing your edits); `prepare --rebuild` redoes every clip regardless.
`render --dry-run` prints what `edit.md` keeps and the episode length without touching audio.

Renders never overwrite each other: each one is a new version in `out/` (`<episode>-v1.mp3`, `-v2`, ...) with the
`edit.md` it was made from saved beside it (`<episode>-v1.edit.md`). To go back to an earlier cut, copy that file over
`edit.md`, or use **Load these cuts** in the web editor. `--out` writes to a file you name instead (overwriting it). `check` checks the newest render.

## The episode folder

What each command reads and writes in an episode's folder:

```mermaid
flowchart TD
    src["your audio files"] -- "new, Add audio" --> raw["raw/<br/>NNN_Speaker.ext"]
    src -. "auto_order record" .-> meta["episode.yaml<br/>title, date, vocabulary, auto_order"]
    raw -- "split" --> orig["raw/original/<br/>the file that was split"]
    raw -- "prepare: enhance" --> wav["work/enhance_key/label.wav"]
    wav -- "prepare: transcribe" --> words["work/enhance_key/label.words.json"]
    meta -. "vocabulary" .-> words
    words -- "prepare, only when missing<br/>or --reset-edit" --> edit["edit.md"]
    edit -- "you, or Save in the page" --> edit
    edit -- "render" --> out["out/episode-vN.mp3"]
    out --- cuts["out/episode-vN.edit.md<br/>the cut list it was made from"]
    out --- score["out/episode-vN.score.json<br/>notes and score"]
```

Whether a clip in `work/` is still good, as `prepare` sees it: the enhanced WAV depends on the raw file and the speaker's chain, the transcript on the WAV, the Whisper model, the language and the vocabulary.

```mermaid
stateDiagram-v2
    [*] --> Missing
    Missing --> Ready: prepare enhances and transcribes
    Ready --> StaleAudio: raw file or speaker chain changed
    Ready --> StaleTranscript: Whisper model, language or vocabulary changed
    StaleAudio --> Ready: prepare enhances and transcribes again
    StaleTranscript --> Ready: prepare transcribes again
    Ready --> Ready: render and check read it
```

`render` and `check` refuse a stale clip until the next `prepare`; the web editor shows its older cache, marked out of date. Going back to an earlier chain finds its cache again, since `work/` keeps one folder per chain.

## Editing `edit.md`

| You do | Result |
|---|---|
| delete words or whole lines | that audio is cut |
| leave `~~text~~` | cut. Auto-suggested cuts come pre-struck; remove the `~~` to keep them |
| fix a misheard word (`quiter` → `Cuité`) | audio kept, text just corrected; the page shows and keeps it |
| move a `## 004 · Guest` section | clips play in section order |
| delete a whole section | clip dropped |

Saving from the page writes a corrected word with the transcript's own beside it, `Cuité<!--was quiter-->`, or
`{New York}<!--was neuiorque-->` for several words. The note ties the text to its word, so a correction cannot move a
cut; you can edit the text before it, or delete the whole thing to cut the word. By hand, plain text is enough, but a
word replaced by several, or by one that looks nothing like it next to a cut, may not be matched to its audio: correct
those in the page.

Corrections stay through `prepare`. When a clip's transcript changed (new vocabulary, another Whisper model), only the
ones with a note are kept, since any other difference may be the old transcript's; the page lists such clips under
**Issues** until you save. When nothing else changed, the note has its own **Save**. Like cuts, corrections are lost for a
clip whose section is deleted (dropped and saved), a clip you split, and with `--reset-edit`.

Pauses longer than `edit.max_pause` are shortened automatically, and every clip is trimmed to its first and last word.
