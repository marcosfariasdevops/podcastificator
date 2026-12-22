# Quality checks

`prepare` and `render` check the audio and list what they find as warnings, with timestamps:

| stage | finds |
|---|---|
| raw files (`prepare`) | clipping (flat-topped or full-scale bursts), dropouts (short digital-zero holes mid-speech) |
| prepared clips (`prepare`) | silent clips, clips more than `check.clip_spread` LU off the median clip, noisy clips (estimated SNR below `check.snr_min` dB) |
| rendered episode (`render`) | dead air longer than `check.silence_min`, mapped back to the clip and second it came from (e.g. `004_Guest @ 2:09`); loudness off target by more than `check.loudness_tolerance`; true peak above −1 dBTP; loudness range above `check.lra_max` LU; cuts that land on speech; filler words kept (`check.fillers`) |

Dead air usually means Whisper stretched a word over a pause, so pause shortening never saw it. Cut or trim
that word in `edit.md`. A cut on speech usually means Whisper ended a word early: keep or strike one more word
there. Thresholds live under `check:` in the format. Echo/reverb isn't detected yet.

What one `render` does, from `edit.md` to a scored file:

```mermaid
flowchart TD
    edit["edit.md<br/>or a render's cut list, for Fix"] --> plan["cutlist.plan<br/>kept words to seconds, pauses shortened,<br/>intro and outro"]
    plan --> fix{"edit.auto_fix on,<br/>or a Fix?"}
    fix -- yes --> tidy["fix.tidy<br/>cut edges to quiet moments,<br/>hidden pauses cut"]
    fix -- no --> fit
    tidy --> fit{"speed to fit on?"}
    fit -- yes --> speed["cutlist.fit<br/>slowest clips sped up,<br/>up to edit.max_speedup"]
    fit -- no --> realise
    speed --> realise["render.realise<br/>decode, splice the pieces with gaps"]
    realise --> master["audio.master<br/>two-pass loudness, encode"]
    master --> out["out/episode-vN.mp3<br/>and vN.edit.md"]
    out --> check["check.episode<br/>dead air, cuts on speech, fillers, loudness"]
    check --> score["score.json<br/>notes, audio, edit, overall"]
```

## Auto fix

`render` fixes two problems from the audio itself, without touching `edit.md` (`edit.auto_fix: false` in the format
turns it off). Whisper's timestamps often end a word early or start it late, so a cut placed from them clips the
word: each cut edge moves to the nearest quiet moment, up to 0.4 s forward at an end and 0.25 s back at a start.
And a pause Whisper folded into a word, which pause shortening never sees, is cut to `edit.max_pause`. `check`
measures a render as it was played, auto-fixed or not. Filler words are your call: the web editor counts the
ones still kept and **Strike them** strikes them all as one change you can undo.

A render made without auto fix (before it existed, or with it off) can be fixed afterwards: **Fix** on it under
Renders, or `podcastificator render --fix out/<name>-v2.mp3 <episode>`, plays that render's own cut list again,
auto-fixed, into the next version. The original stays, and edit.md is not read.

## Speed to fit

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

When over the limit the web editor also offers **Suggest cuts to fit**: the local model's whole-sentence cuts (least essential first, adding up to the overage) as proposals to accept. With both on, the cuts shorten the edit and the speed-up covers the rest.

## Score

`render` and `check` also score the render 0–100, kept beside it as `out/<name>-vN.score.json` and shown on each
render in the web editor's Renders drawer with the
warnings it found. Every place in a clip a warning names (`003_Host @ 0:22.3`) is a link there: it scrolls to that
word, outlines it and plays the moment as edited. What the edit can fix is listed first. Several findings of one kind
about the recordings (clipping, dropouts, noise, silence, clips louder or quieter than the rest) show and count as one
item that opens to each clip; `check` on the command line still lists them one per line. Each metric scores 100 when good and falls linearly to 0 when bad;
**audio** averages loudness on target, headroom, loudness range, clip match and background noise, **edit**
averages dead air, cuts on speech, fillers per minute and fit to `max_duration`, and the score is the mean of the
two (90+ great, 75+ good, 50+ fair). The score compares renders of the same show; the notes say where to fix.

```mermaid
flowchart LR
    loud["loudness on target"] --> audio["audio"]
    head["headroom"] --> audio
    lra["loudness range"] --> audio
    match["clip match"] --> audio
    noise["background noise"] --> audio
    dead["dead air"] --> ed["edit"]
    cuts["cuts on speech"] --> ed
    fill["fillers per minute"] --> ed
    len["fit to max_duration"] --> ed
    audio --> overall["score<br/>mean of the two"]
    ed --> overall
```
