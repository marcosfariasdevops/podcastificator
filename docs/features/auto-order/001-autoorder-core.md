---
id: 001.1
title: Auto-order core - clues, speaker rules, alternation, the AutoOrder model
wave: 001
depends_on: []
---

## Goal

Add one pure module, `src/podcastifiator/autoorder.py`, that takes the raw files given to `podcastifiator new` and
works out a play order and a speaker for each one. It runs a fallback chain: numbered files keep their number,
then metadata clues order the rest, then alternation places files with no clue. It returns a single data model,
`AutoOrder`. That model holds each method's proposed order, the provenance of every clip, the warnings and an
"uncertain" flag, and it round-trips through `episode.yaml`. Later waves build on this model and nothing else: `new`
uses it to rename the copies (002.1), `prepare` adds the content orders (003.1), and the web editor shows it (003.2).

Also add the format key `speaker_rules` (`config.py`, `formats/bom-dia-cuite.yaml`) and a metadata probe in `audio.py`.

## Scope

In scope:
- `audio.probe(path) -> Probe`: codec, handler name and `creation_time` of the first audio stream.
- `Format.speaker_rules`: parsed and validated.
- `autoorder.py`: the clue parser, the speaker guess, numbering, alternation, `AutoOrder` with `to_yaml()` and
  `from_yaml()`, and per-clip heading comments.
- Tests that do not touch the network, using stub probes. One test synthesizes a tiny m4a with ffmpeg to check `probe`.

Not in scope: renaming files, `new`, `--dry-run` or `episode.yaml` writing (002.1); content ordering (002.2, 003.1);
`edit.md` (002.3); the UI (003.2); docs (003.3). Do not change `clips.discover` or `Episode`.

## Files

- `src/podcastifiator/autoorder.py`
- `src/podcastifiator/audio.py`
- `src/podcastifiator/config.py`
- `formats/bom-dia-cuite.yaml`
- `tests/test_autoorder.py`
- `tests/test_format.py`

## Steps

1. **`audio.probe`** (in `src/podcastifiator/audio.py`, after `duration`):
   ```python
   @dataclass(frozen=True)
   class Probe:
       codec: str | None          # stream codec_name, e.g. "aac", "mp3", "opus"
       handler: str | None        # stream (else format) tag handler_name, e.g. "Core Media Audio"
       creation_time: datetime | None   # format (else stream) tag creation_time, timezone-aware (UTC if no tz)

   def probe(path: Path) -> Probe:
   ```
   Run `ffprobe -v error -select_streams a:0 -show_entries stream=codec_name:stream_tags:format_tags -of json <path>`.
   Look up tag keys case-insensitively (ffprobe gives `creation_time`, sometimes `CREATION_TIME`). Parse `creation_time` with
   `datetime.fromisoformat(s.replace("Z", "+00:00"))`. A missing or unparseable value becomes `None`, and so does an
   ffprobe failure (`subprocess.CalledProcessError`, `KeyError`, `ValueError`, `IndexError`): `probe` never raises
   for a file it cannot read. Ignore mtime completely, because it is not a clue.

2. **`speaker_rules` in `config.py`**:
   - Add `"speaker_rules": []` to `DEFAULTS`. Lists are not merged by `_merge`; the format's list replaces the default.
   - Add `@dataclass(frozen=True) class SpeakerRule: speaker: str; codec: str | None = None; handler: str | None = None; default: bool = False`.
   - Add `speaker_rules: tuple[SpeakerRule, ...] = ()` to `Format`, as the last field with a default so the
     existing `Format(...)` call keeps working, and set it in `_build`.
   - Validate in `_build`. The value must be a list of mappings. Each item is either `{default: <speaker>}` alone,
     or has a `speaker` plus at least one of `codec` and `handler`. The only allowed keys are `codec`, `handler`,
     `speaker` and `default`. Every speaker must be a non-empty string. A `default` item must be the last one. Errors
     are `FormatError` with messages that start with `speaker_rules[<i>]: `: "unknown key 'x'", "needs a speaker",
     "needs codec or handler", "default must be the last rule", "must be a mapping". A top-level non-list gives
     `speaker_rules must be a list`.
   - Add `def guess_speaker(self, p) -> str | None` to `Format`. `p` has `.codec` and `.handler`. Go through the
     rules in order. A rule matches when every key it sets matches: `codec` is case-insensitive equality with
     `p.codec`, and `handler` is a case-insensitive substring of `p.handler`. A missing value never matches. A
     `default` rule always matches. Return the speaker of the first match, or `None` when nothing matches.

3. **`formats/bom-dia-cuite.yaml`**: add this after `speakers:`, with a comment:
   ```yaml
   # Speaker of a raw file whose name has no NNN_Speaker (see `new`): first matching rule wins.
   # codec = ffprobe codec_name, handler = substring of the stream's handler_name tag. iPhone voice memos are aac/Core Media.
   speaker_rules:
     - {codec: aac, handler: Core Media, speaker: Host}
     - {default: Guest}
   ```

4. **`autoorder.py`**: the module docstring explains the chain in 5 to 10 lines. It contains:
   ```python
   UNKNOWN = "Unknown"
   WHATSAPP_RE = re.compile(r"(?:PTT|AUD)-(\d{8})-WA(\d+)", re.I)
   # provenance: how a clip got its place. Guesses are shown in a warning colour.
   NUMBERED, TIMESTAMP, ALTERNATION, RECEIVED, CONTENT = "numbered", "timestamp", "alternation", "received", "content"
   # order methods: keys of AutoOrder.orders, in the order the UI lists them
   ORDER_METHODS = ("received", "timestamp", "alternation", "heuristic", "claude")
   METHOD_LABELS = {"received": "Off (as received)", "timestamp": "Timestamps", "alternation": "Alternation",
                    "heuristic": "Content (heuristic)", "claude": "Content (Claude)"}

   @dataclass
   class Placement:
       original: str        # source file name as received, e.g. "PTT-20261106-WA0012.opus"
       clip_id: str         # "005"
       speaker: str         # "Guest" or UNKNOWN
       method: str          # NUMBERED | TIMESTAMP | ALTERNATION | RECEIVED | CONTENT
       guess: bool          # True for ALTERNATION / RECEIVED / CONTENT and for any guessed speaker
       clue: str | None = None   # "WhatsApp 2026-11-06 #12", "creation_time 2026-11-06 09:12:03", None

       @property
       def label(self) -> str: return f"{self.clip_id}_{self.speaker}"
       def target_name(self) -> str: # label + original suffix, e.g. "005_Guest.mp3"
       def describe(self) -> str:
           # one line for edit.md headings and UI tooltips, e.g.
           # "timestamp: PTT-20261106-WA0012.opus (WhatsApp 2026-11-06 #12)"
           # "alternation (guess): guest-a.mp3"     "numbered: 004_Guest.mp3"

   @dataclass
   class AutoOrder:
       placements: list[Placement]                 # in final play order (= clip id order)
       orders: dict[str, list[str]]                # method -> every clip id, in the order that method proposes
       unavailable: dict[str, str]                 # method -> why it has no order, e.g. {"claude": "no API key"}
       uncertain: bool                             # True -> prepare runs content ordering (step 4)
       warnings: list[str]

       def by_id(self) -> dict[str, Placement]
       def comments(self) -> dict[str, str]        # clip id -> Placement.describe()
       def to_yaml(self) -> dict
       @classmethod
       def from_yaml(cls, d: dict) -> "AutoOrder"

   def plan(files: list[Path], fmt: Format, probe=audio.probe) -> AutoOrder
   ```

5. **The `plan` algorithm**. Only files whose suffix (lower-cased) is in `clips.AUDIO_EXT` count. Sort them by name,
   which is the "as received" order.
   - **Numbered**: if `fmt.clip_re.match(f.stem)` matches, the file keeps `order` and `speaker` from its name
     (`method=NUMBERED, guess=False`). Do not probe it.
   - **Unnumbered**: call `probe(f)`. The speaker is `fmt.guess_speaker(p)`, or `UNKNOWN` with the warning
     `"{name}: no speaker_rules entry matches (codec {codec}, handler {handler}); named {id}_Unknown, rename it before prepare"`.
   - **Clue** for each unnumbered file, in priority order:
     1. A `WHATSAPP_RE` search on the name gives the key `(date "YYYYMMDD", 0, counter int)`, with the clue text
        `"WhatsApp {YYYY-MM-DD} #{counter}"`.
     2. `probe.creation_time` gives the key `(date in UTC as "YYYYMMDD", 1, timestamp float)`, with the clue text
        `"creation_time {YYYY-MM-DD HH:MM:SS}"`.
     3. Otherwise there is no clue.
     When one date has both WhatsApp and creation_time clues, add the warning
     `"mixed WhatsApp and creation_time clues on {date}: WhatsApp files placed first"` and set `uncertain = True`.
   - **Step 1, clues**: if every unnumbered file has a clue, sort them by key. They get `method=TIMESTAMP`, and
     `guess` is False unless the speaker is UNKNOWN. Set `orders["timestamp"]` to the final order and set
     `unavailable["alternation"] = "not needed: every file had a clue"`.
   - **Step 2, alternation** runs when at least one unnumbered file has no clue. Set
     `unavailable["timestamp"] = "{n} file(s) have no clue: {names}"`. The clued files, in key order, are the anchors.
     The clue-less files of each speaker are queued in name order. Alternation is *impossible* when:
     - the unnumbered files do not have exactly two speakers (or have one speaker with a single file), or
     - either speaker is UNKNOWN, or
     - the counts differ by more than one.
     Otherwise build the slot pattern of length n. The majority speaker starts. On a tie, the speaker of the first
     anchor starts, and with no anchors the first speaker in name order starts and `uncertain = True`. Walk the
     slots. For a slot of speaker S: if the next anchor is S, take it. Otherwise, if a clue-less S file is queued,
     take it (`method=ALTERNATION, guess=True`). Otherwise alternation is impossible, because the anchors contradict
     the pattern. Alternation succeeds but is *ambiguous*, so `uncertain = True`, when any speaker had 2 or more
     clue-less files: their order among themselves is only name order. On success, set `orders["alternation"]` to
     the final order. If it is impossible, set
     `unavailable["alternation"] = "speakers cannot alternate ({h} {A}, {g} {B})"` or the matching reason. The order
     is then the anchors in key order, followed by the clue-less files in name order (`method=RECEIVED, guess=True`),
     and `uncertain = True`.
   - **Numbering**: the numbered files keep their ids. The unnumbered files, in their final order, take the
     top-level numbers that no numbered file uses: the lowest free ones counting from 1, then numbers past the
     highest. Format them as `f"{n:03d}"`. When every file is unnumbered, that gives 001..N. `placements` is sorted
     by `Clip.key`-style tuple of ints from the id.
   - `orders["received"]` lists the clip ids in source-name order. This is always present.
   - Add `unavailable["heuristic"]` and `unavailable["claude"]`. When `uncertain`, both are
     `"runs in prepare"`. Otherwise both are `"not needed: the order was certain"`. `prepare` (003.1) overwrites
     them later.
   - **Warnings**: every placement with `guess=True` gets a line in exactly this shape:
     `"{target_name} ← {original} (placed by {method}, check it)"`, for example
     `005_Guest.mp3 ← guest-a.mp3 (placed by alternation, check it)`. If any `ALTERNATION` or `RECEIVED` placement
     exists, add `"order is uncertain: prepare will try to order clips by content"` when `uncertain`.
   - If no file is unnumbered, return an `AutoOrder` with only `orders["received"]` and `uncertain=False`. 002.1
     uses `any(p.method != NUMBERED for p in placements)` to decide whether to write `auto_order:` at all.

6. **YAML shape** (`to_yaml`/`from_yaml` must round-trip exactly; use plain str/bool/list/dict only):
   ```yaml
   uncertain: true
   clips:
     "001": {original: IMG_0001.m4a, speaker: Host, method: timestamp, guess: false, clue: "creation_time 2026-11-06 09:12:03"}
   orders:
     received: ["002", "001"]
     alternation: ["001", "002"]
   unavailable: {timestamp: "1 file(s) have no clue: guest-a.mp3", heuristic: "runs in prepare", claude: "runs in prepare"}
   warnings: [...]
   ```
   Placements are rebuilt from `clips` in id order. `from_yaml` tolerates missing `orders`, `unavailable` and
   `warnings` keys.

7. **Tests** in `tests/test_autoorder.py`. Use a stub probe built from a dict, `name -> Probe(...)`. Create files with
   `Path.touch()` under `tmp_path`, so `plan` sees real paths and no audio is needed. Load the format with
   `load_format(FORMATS_DIR / "bom-dia-cuite.yaml")`. Write these tests:
   - `test_whatsapp_counter_orders_by_date_then_counter`: `PTT-20261106-WA0010.opus`, `PTT-20261106-WA0002.opus` and `PTT-20261105-WA0099.opus` come out as 0099, 0002, 0010.
   - `test_creation_time_orders_files`: the m4a files are ordered by their `creation_time` and not by name.
   - `test_mixed_clues_on_one_date_warn_and_are_uncertain`
   - `test_numbered_files_keep_their_number_and_others_fill_free_numbers`: `001_Host.m4a`, `004_Guest.mp3` and two clued unnumbered files get 002 and 003.
   - `test_speaker_rules_pick_host_for_aac_core_media_else_guest`
   - `test_no_matching_rule_gives_unknown_and_a_warning`: with a format whose `speaker_rules: []` (written to tmp_path).
   - `test_alternation_places_a_clueless_file_between_anchors`: hosts H1 and H2 have creation_time and one guest has no tags, which gives H1 G H2, `uncertain is False`, and `orders["alternation"]` present.
   - `test_several_clueless_files_of_one_speaker_make_the_order_uncertain`: this mirrors the sample, with 6 clued Host m4a files and 5 tagless Guest mp3 files alternating H G H G ..., and `uncertain is True`.
   - `test_speakers_that_cannot_alternate_fall_back_to_received_order`: 3 guests and 1 host with no clues give method `received` and `uncertain`, and `unavailable["alternation"]` holds the reason.
   - `test_every_guess_prints_a_check_it_warning`: asserts the exact string `"002_Guest.mp3 ← guest-a.mp3 (placed by alternation, check it)"`.
   - `test_auto_order_round_trips_through_yaml`: `AutoOrder.from_yaml(yaml.safe_load(yaml.safe_dump(a.to_yaml()))) == a`.
   - `test_probe_reads_codec_handler_and_creation_time`: use ffmpeg to synthesize a 0.2 s aac m4a, with
     `-metadata creation_time=2026-11-06T09:12:03Z -metadata:s:a:0 handler_name="Core Media Audio"`, plus a tagless
     wav. Assert the codec is "aac", "Core Media" is in the handler, the time is correct, and the wav's
     creation_time is None. Import `podcastifiator.audio` first, because that puts the bundled ffmpeg on PATH.
   In `tests/test_format.py`:
   - `test_shipped_format_has_speaker_rules`
   - extend the `test_bad_formats_fail_at_load` parametrize list with `("speaker_rules: [{codec: aac}]\n", "needs a speaker")`, `("speaker_rules: [{speaker: Host}]\n", "needs codec or handler")`, `("speaker_rules: [{default: Guest}, {codec: aac, speaker: Host}]\n", "default must be the last rule")` and `("speaker_rules: [{codc: aac, speaker: Host}]\n", "unknown key")`.

## Acceptance

```sh
uv run pytest -q tests/test_autoorder.py
uv run pytest -q tests/test_format.py
uv run pytest -q tests/test_autoorder.py::test_several_clueless_files_of_one_speaker_make_the_order_uncertain tests/test_autoorder.py::test_auto_order_round_trips_through_yaml tests/test_autoorder.py::test_probe_reads_codec_handler_and_creation_time
uv run pytest -q
```

## Risks

- The tags ffprobe reports vary. `handler_name` can sit on the stream or on the format, and the m4a muxer may write
  its own default handler. That is why the probe test sets the handler explicitly and checks only the substring.
- If a speaker is UNKNOWN, alternation is impossible. That is intended: the user has to rename such files anyway.
- `Format` is frozen and is built in only one place. Giving `speaker_rules` a default keeps other constructors safe.
