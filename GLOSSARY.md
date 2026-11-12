# Glossary

**Clip**: one raw recording, named `NNN[.n]_Speaker`. Clips play in number order unless edit.md reorders them.

**Show format**: the YAML in `formats/` holding everything that differs between podcasts.

**Chain**: the ffmpeg filter list a speaker's clips go through when enhanced.

**Prepared clip**: a clip after enhancement and transcription: its WAV, duration and words, plus a record of the
inputs it was built from. Stale when any of those inputs change.

**edit.md** (the edit doc): the editable transcript. It records which transcript each section was written from.

**Suggested cut**: production talk at a clip edge ("vou começar o áudio"), struck through in a fresh edit.md.

**Cut list**: what edit.md means in seconds: the ordered pieces of the episode (intro, kept spans of each clip,
outro), the gap between pieces, total duration, and notes for the user. Rendering plays a cut list.

**Master**: the final two-pass loudness normalisation and encode.
