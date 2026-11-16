# Auto chain: measure each raw clip, apply only the treatments it needs

Status: plan, for review. No code yet.

## Problem

Every clip gets the same fixed chain for its speaker (`chains.voice`). A clean studio take still goes through
`afftdn` and `agate`, which can make it sound watery and clip word tails. A clipped WhatsApp voice note gets
no declipping at all. Today `check.raw_notes` only *warns* about clipping and dropouts.

## Proposal

A chain step can carry a condition. A plain string, as today, always applies:

```yaml
chains:
  voice:
    - highpass=f=80
    - {filter: "adeclip", when: clipped}                       # raw has clipping events
    - {filter: "afftdn=nf=-25:tn=1", when: "snr < 30"}          # noisy raw only
    - {filter: "agate=threshold=0.003:ratio=4:range=0.05:attack=5:release=250", when: "snr < 30"}
    - {filter: "bandreject=f=60:w=4", when: hum}                # mains hum (50/60 Hz, picks the one found)
    - acompressor=threshold=-21dB:ratio=3:attack=5:release=120:makeup=2
    - loudnorm=I=-18:TP=-2:LRA=7
```

Keeping the conditions inside the chain keeps the filter order explicit and changes nothing for formats that
don't use them.

### What gets measured (raw file, before any filter)

| Property  | How                                                          | Exists?             |
|-----------|--------------------------------------------------------------|---------------------|
| `snr`     | `check.snr` on the raw decode (dB)                           | yes, runs on enhanced WAV today |
| `clipped` | `len(check.clipped(...)) > 0`                                | yes                 |
| `hum`     | spectral peak at 50 or 60 Hz (and 2nd harmonic) above neighbours by > N dB | new, ~15 lines |

Conditions allowed: a bare property name (true or false), or `<property> <|>|<=|>= <number>`. Nothing else,
so no `eval`. Unknown names fail at `load_format` (a `FormatError`, like a bad chain name does today).

### Where it plugs in

- `config.Format.chain_for(speaker)` → `chain_for(speaker, props)` returns the resolved list of strings.
- `prepared.PreparedClips.get`: measure the raw file, resolve the chain, then use it for both the enhance key and
  `audio.enhance`. Since the enhance key already hashes the chain, a clip whose treatments change rebuilds by
  itself, and going back to an earlier treatment set reuses its cache.
- Raw measurements are cached by `src_sha` in `work/raw/<src_sha>.json`, so an up-to-date `prepare` doesn't
  decode every raw file again. `check.raw_notes` decodes the same file, so it reads from this cache too (one
  decode per clip instead of two).
- `prepare` logs the choice per clip: `treat 003_Guest: snr 18 dB, clipped → +afftdn +agate +adeclip`.
- The web UI shows the same line in the clip's notes (it reads `raw_notes` today, so add one note, no UI code).

### Tests

- Condition parser: each form, an unknown property, bad syntax.
- `chain_for` drops and keeps steps for given props.
- `PreparedClips.get` with a fake measure: changing props changes the enhance key; an unchanged clip doesn't
  measure again (cache hit).
- `hum` detector on a synthetic 60 Hz sine plus noise, and on noise alone.

## Open questions for you

1. **SNR threshold.** I'd start at 30 dB on the *raw* file. Do you have a clean clip and a noisy one I can
   measure to set it from real data?
2. **Declip.** `adeclip` is slow on long clips (it can take minutes). OK, or only flag clipping as now?
3. **Hum.** Is mains hum a real problem in your clips, or skip it for v1 (just `snr` and `clipped`)?
4. **Override.** Should an episode be able to force a treatment on or off for one clip (e.g. in `episode.yaml`)?
   I'd leave it out of v1.

## Not doing

- Learning thresholds automatically, or picking filter *parameters* (e.g. the `afftdn` noise floor) from
  measurements. Thresholds stay in the format YAML.
- Reverb/echo detection (the README already notes it isn't detected).
