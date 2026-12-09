# Show formats

Each show is one YAML file in `~/.config/podcastificator/formats/` (or `$PODCASTIFICATOR_FORMATS`). The first run copies the bundled formats there, from `src/podcastificator/formats/`; see `bom-dia-cuite.yaml`. It sets the file-name pattern,
the per-speaker filter chains (plain ffmpeg filters; a step can apply only to clips whose raw recording is
noisy or clipped, e.g. `{filter: afftdn, when: snr < 35}`), cut phrases, pause handling, max duration, output
encoding and loudness, plus optional intro and outro music. To add a show, copy that file and change it.
Keys you leave out fall back to `DEFAULTS` in `src/podcastificator/config.py`. A misspelled key or a bad value
is an error when the format loads.

`speaker_rules` maps a file's codec and handler to its speaker when the name has none, first match wins, e.g.
`{codec: aac, handler: Core Media, speaker: Host}` then `{default: Guest}` in `bom-dia-cuite`.

Clips are ordered by the number in the file name (`001`, `003.1`, `003.2`, `004`…). Gaps in the numbering are flagged.
Files without numbers: see [Ordering and splitting clips](ordering.md).
