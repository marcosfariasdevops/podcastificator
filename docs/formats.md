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

`check.fillers` (the hesitation words counted when kept in the episode) and `edit.autocut_phrases` (the spoken production talk, such as "ready?" or "are we recording?", that is marked for cutting when it opens or closes a clip) come from the format's `language` when the format does not set them. `pt` and `en` have lists (`LANGUAGES` in `config.py`); a regional code such as `en-US` counts as `en`. A list you write in the format replaces the language's (an empty list turns it off).

For a language without a list, and for `auto` (Whisper detects the language per clip, so the format has no one language), the fillers are only the sounds every list shares (hmm, eh, ah, uh), because a word of one list can be a real word in another ("um" is Portuguese for "a"), and no phrases are cut: another language's phrases could cut real speech. Phrases are regexes over the lowercased text without punctuation or apostrophes (`im`, `lets`). The built-in phrase lists are deliberately small: only questions, "ready?" and "pronto?" only right after another question (not when that question ended in the same word: "Was I ready? Ready?" is an echo and stays), and "are we recording?", "is it recording?", "is this recording?", "can you hear me?", "tá gravando?", "tá me ouvindo?" (these only when they open the clip, after at most two greetings such as oi, hello, okay). A bare "ready?" or "pronto?" opening a clip is left alone, since a guest often echoes the host's question that way. Talk with a verb and an object ("I'm going to start the audio", "vou começar a gravação") is not cut by default: it is too close to ordinary speech ("vou começar uma empresa", "we should do this again"), and a missed cut is cheap while a wrong cut loses speech. A format adds its own phrases for more with `edit.autocut_phrases`, as `bom-dia-cuite` does. The starters set `language: auto`; New project offers the Settings language when you start from one.

## What the AI is asked

`ai.prompts` sets this show's instruction for an AI feature, over the one in **Settings → AI → Instructions** and the
default. The keys are `order`, `retakes`, `fitcuts`, `eptext`, `names`, `review`, `topics` and `fillers`; leave one out to use the one in Settings. Write
only what you want: the transcript and the answer format are always added. An unknown key, an empty text or one over
2,000 characters is an error when the format loads.

```yaml
ai:
  prompts:
    eptext: >-
      In Portuguese, write a playful title of up to 60 characters, a description of two sentences,
      and the topics discussed, in order.
```
