# Making an episode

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

## Editing `edit.md`

| You do | Result |
|---|---|
| delete words or whole lines | that audio is cut |
| leave `~~text~~` | cut. Auto-suggested cuts come pre-struck; remove the `~~` to keep them |
| fix a misheard word (`quiter` → `Cuité`) | audio kept, text just corrected |
| move a `## 004 · Guest` section | clips play in section order |
| delete a whole section | clip dropped |

Pauses longer than `edit.max_pause` are shortened automatically, and every clip is trimmed to its first and last word.
