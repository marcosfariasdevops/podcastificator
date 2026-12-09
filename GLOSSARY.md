# Glossary

**Clip**: one raw recording, named `NNN[.n]_Speaker`. Unnumbered files get their number from `new`. Clips play in number order unless edit.md reorders them.

**Show format**: the YAML in `formats/` holding everything that differs between podcasts.

**Chain**: the ffmpeg filter list a speaker's clips go through when enhanced.

**Prepared clip**: a clip after enhancement and transcription: its WAV, duration and words, plus a record of the
inputs it was built from. Stale when any of those inputs change.

**edit.md** (the edit doc): the editable transcript. It records which transcript each section was written from.

**Suggested cut**: production talk at a clip edge ("vou começar o áudio"), struck through in a fresh edit.md.

**Cut list**: what edit.md means in seconds: the ordered pieces of the episode (intro, kept spans of each clip,
outro), the gap between pieces, total duration, and notes for the user. Rendering plays a cut list.

**Master**: the final two-pass loudness normalisation and encode.

**Auto order**: the record, under `auto_order:` in episode.yaml, of how `new` ordered and named unnumbered files.

**Clue**: evidence of recording order in a file: a WhatsApp counter in the name, then the `creation_time` tag.
The modified time is never one.

**Split**: cutting one long clip into pieces with `podcastificator split`. The pieces take the free numbers around the
other clips, or sub-numbers of the source (`002.1`). The original moves to `raw/original/`.

**Speaker rule**: a `speaker_rules` entry in the show format that maps a file's codec and handler to Host or Guest.

**Alternation**: placing unclued files so Host and Guest take turns around the clued ones.

**Content order**: a play order proposed from the transcripts: a heuristic (greeting first, goodbye last, an answer
after a question), optionally refined by a local model.

**Provenance**: how a clip got its place, shown as a badge in the web editor and as an `<!-- order: ... -->` comment
on its heading in edit.md.

**Uncertain order**: an order that rests on guesses (alternation or content) rather than numbers or clues. It
triggers a warning and allows the local model to reorder a fresh edit.md.

**Score**: a render rated 0–100, the mean of an audio half (loudness, headroom, loudness range, clip match, noise)
and an edit half (dead air, cuts on speech, fillers, length). Kept beside the render as `.score.json`.

**Cut on speech** (hard cut): a cut whose kept edge is nearly as loud as the clip's speech, so it chops a word or
breath that no fade hides.

**Auto fix**: what render does to a cut list before playing it, measured from the audio: cut edges moved to the
nearest quiet moment, pauses hidden inside words shortened. edit.md is left as it is.

**Pace**: the syllables a clip keeps per second of kept audio (vowel groups in its kept words).

**Speed to fit**: speeding clips up (tempo, not pitch) so the episode fits `max_duration`, slowest pace first, never
past `edit.max_speedup`. Never automatic: the user turns it on per render.

**Target**: the length speed to fit aims for, mm:ss, any positive time, up to the edit's recorded length, even above `max_duration` (default: `max_duration`).
