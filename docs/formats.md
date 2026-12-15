# Show formats

Each show is one YAML file in `~/.config/podcastificator/formats/` (or `$PODCASTIFICATOR_FORMATS`). The first run copies the bundled formats there, from `src/podcastificator/formats/`; it starts with two neutral starters, `interview.yaml` (a host and guests) and `solo.yaml` (one voice), and `bom-dia-cuite.yaml`, the example of a real show. All three share one audio chain. A format sets the file-name pattern,
the per-speaker filter chains (plain ffmpeg filters; a step can apply only to clips whose raw recording is
noisy or clipped, e.g. `{filter: afftdn, when: snr < 35}`), cut phrases, pause handling, max duration, output
encoding and loudness, plus optional intro and outro music. To add a show, copy a starter and change it (or use New project, which does the same from the page). Only a folder that does not exist yet gets the bundled formats, so formats already in your folder are never touched.
Keys you leave out fall back to `DEFAULTS` in `src/podcastificator/config.py`. A misspelled key or a bad value
is an error when the format loads.

`speaker_rules` maps a file's codec and handler to its speaker when the name has none, first match wins, e.g.
`{codec: aac, handler: Core Media, speaker: Host}` then `{default: Guest}` in `bom-dia-cuite`.

Clips are ordered by the number in the file name (`001`, `003.1`, `003.2`, `004`…). Gaps in the numbering are flagged.
Files without numbers: see [Ordering and splitting clips](ordering.md).

## Language: fillers and production talk

`check.fillers` (the hesitation words counted when kept in the episode) and `edit.autocut_phrases` (the spoken production talk, such as "I'm going to start the first audio", that is marked for cutting when it opens or closes a clip) come from the format's `language` when the format does not set them. `pt` and `en` have lists (`LANGUAGES` in `config.py`); a regional code such as `en-US` counts as `en`. A list you write in the format replaces the language's (an empty list turns it off).

For a language without a list, and for `auto` (Whisper detects the language per clip, so the format has no one language), the fillers are only the sounds every list shares (hmm, eh, ah, uh), because a word of one list can be a real word in another ("um" is Portuguese for "a"), and no phrases are cut: another language's phrases could cut real speech. Phrases are regexes over the lowercased text without punctuation or apostrophes (`im`, `lets`). The built-in phrases (pt and en) are kept narrow: they need an object such as audio, take or clip, or a question mark, and "ready?" or "pronto?" only count opening a clip or following another question, so ordinary speech such as "we should do this again", "how did that work?" or "vou começar uma empresa" stays; a missed cut is cheap, a wrong cut loses speech. The starters set `language: auto`; New project offers the Settings language when you start from one.
