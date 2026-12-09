---
id: 002.1
title: Fit-to-length cut suggestions when the edit is over max_duration
wave: 002
depends_on: [001.1]   # reuses aiassist.lines/answer_json/Cut, Editor._ai and the page's proposed-cut panel
---

## Goal

When the edit runs over the format's `max_duration`, a **Suggest cuts to fit** button sits next to the existing
**Speed up to fit** toggle in the Edit step. It asks the local model for whole lines to cut, least essential first,
adding up to at least the overage. The answer is shown as proposals in the shared proposed-cut panel from 001.1
(highlighted lines, **Cut** / **Cut all**); nothing is struck until accepted. Cuts and speed-up combine: the
overage is the length as recorded (no speed-up), and after accepting cuts the preview recomputes, so Speed up to fit
covers whatever is still over.

## Scope

In: `aiassist.fit_cuts`, `Editor.fit_cuts`, the HTTP route, the page button, tests, README.
Not in: changing `cutlist.fit` or the speed toggle; partial-line cuts; any CLI command.

## Files

- `src/podcastificator/aiassist.py`
- `src/podcastificator/webui.py`
- `src/podcastificator/webui.html`
- `tests/test_aiassist.py`
- `tests/test_webui.py`
- `README.md`

## Steps

Read first: `src/podcastificator/aiassist.py` (`answer_json`, `lines`, `Cut`, `retakes`, made by 001.1),
`Editor._ai`, `Editor.retakes` and `Editor.preview` in `src/podcastificator/webui.py` (`preview(sel)["duration"]` with
`speed=False` is the length as recorded), and in `src/podcastificator/webui.html` `fitToggle`, `canFit`, `steps`,
`aiButton`, `PROPS_TITLE`, `jobBody`, `jobDone`, the click handler. `tests/conftest.py` has no local model: tests pass `ask`.

1. **`aiassist.fit_cuts(clips: list[tuple[str, list[Word], set[int]]], over: float, ask) -> tuple[list[Cut], float]`**
   `clips` = (clip id, words, kept indices) in play order, dropped clips left out. Number every kept line of every clip
   (`lines(words, keep)`) from 1 across the episode; a line's seconds = `words[l[-1]].end - words[l[0]].start`.
   Prompt: "This podcast episode is {over:.0f} seconds longer than allowed. Below is its transcript, one numbered
   line per sentence with its length in seconds. Pick whole lines to cut, least essential to the conversation first
   (asides, repetition, digressions); never the greetings at the start or the goodbye at the end. Their seconds must
   add up to at least {over:.0f}. Answer with a JSON array of line numbers, least essential first, and nothing
   else." then a blank line and `"{n}. ({secs:.0f}s) {text}"` per line.
   Parse with `answer_json`; not a list -> `Unavailable("llm: answer was not a list of lines")`. Walk the entries in
   order, skipping bools, non-ints, out-of-range and repeated numbers; take each line (`Cut(cid, tuple(idxs), f"{secs:.0f}s")`)
   until the seconds taken reach `over`, then stop. Return `(cuts, seconds_taken)`.
2. **`Editor.fit_cuts(self, sel: Selection, ask=None) -> dict`**, job kind `"fitcuts"`. Before starting (so the
   HTTP answer is a 400): `if not self.max_duration: raise ValueError("this format has no max_duration")`;
   `over = self.preview(sel)["duration"] - self.max_duration`; `if over <= 0: raise ValueError("the edit already fits max_duration")`.
   Then `return self._ai("fitcuts", work, ask)` where work logs `f"asking {contentorder.MODEL} for {over:.0f}s of cuts"`,
   builds clips as in `retakes` (non-dropped, play order, keep = all indices minus `sel.cut[cid]`), calls
   `aiassist.fit_cuts`, and returns `{"proposals": [c.dump() for c in cuts], "notes": notes, "over": over}` where
   `notes` has `f"the AI's cuts save {saved:.0f}s of the {over:.0f}s over; Speed up to fit or cut more by hand"`
   when `saved < over`. It never writes edit.md.
   `do_POST`: after `sel = _load(...)`, `if self.path == "/api/fit-cuts": return self._json(editor.fit_cuts(sel))`.
3. **webui.html**
   - `const overRecorded = p => S.max && (p?.natural ?? 0) > S.max;` (independent of `maxSpeedup`, unlike `canFit`).
   - `fitCuts(p)`: `''` unless `overRecorded(p)`; else `aiButton('data-ai-fit', 'Suggest cuts to fit', 'fitcuts', 'Picking cuts…', `Ask the local AI for whole lines to cut, least essential first, adding up to the ${fmt(p.natural - S.max)} over. Nothing is cut until you accept; works with Speed up to fit`)`,
     plus `aiOff()` when `S.canRun && S.aiUnavailable`, wrapped in `<div class="fitcuts">`.
   - In `steps()`: `const sub = fitToggle(p) + fitCuts(p);` (the Edit step already renders `sub` when non-empty).
   - `PROPS_TITLE.fitcuts = 'Cuts the AI would make to fit max duration'`; `VERB.fitcuts = 'Picking cuts to fit with AI'`;
     add `fitcuts:'Suggest cuts to fit'` to `jobBody`'s failed-name map. The generic proposals branch in `jobBody` and
     `jobDone` from 001.1 already handles the result; check that it does.
   - Click handler: `data-ai-fit` -> `startJob('api/fit-cuts', JSON.parse(body()))`.
4. **Tests**
   - `tests/test_aiassist.py`: `words("a b c d e f", line_every=2)` (from `test_editing`) gives 3 lines of 0.9 s;
     `fit_cuts([("001", w, set(range(6)))], 1.0, ask=lambda p: "[3, 1, 2]")` -> cuts for lines 3 then 1
     (`(4, 5)` and `(0, 1)`), seconds ≈ 1.8; the prompt contains `"1 seconds longer"` and `"3. (1s) e f"`.
     `"[99, true]"` -> `([], 0)`; `"no"` raises `Unavailable`.
   - `tests/test_webui.py` with `split_editor(tmp_path)`, `sel = ed._selection(ed._text())`:
     `ed.max_duration = None` -> `ValueError`; `ed.max_duration = 10_000` -> `ValueError` ("already fits");
     `ed.max_duration = 1` -> without `ask` the job error says "local AI not available"; with `ask=lambda p: "[1]"`
     the result has 1 proposal, `over > 0`, a "the AI's cuts save" note only if its seconds are under `over`, and
     edit.md is unchanged. Page test: `'data-ai-fit'` and `'function fitCuts'` in `webui.PAGE.read_text()`.
5. **README.md**: in "Speed to fit", one sentence: when over the limit the web editor also offers **Suggest cuts to fit**,
   the local model's whole-line cuts (least essential first, adding up to the overage) as proposals to accept; with
   both on, the cuts shorten the edit and the speed-up covers the rest. Extend the Code map row of `aiassist.py` with
   "cuts to fit max_duration".

Commit after each step. Run `uv run pytest -q` before finishing.

## Acceptance

```sh
uv run pytest -q tests/test_aiassist.py tests/test_webui.py
uv run pytest -q
grep -q 'data-ai-fit' src/podcastificator/webui.html
grep -q 'def fit_cuts' src/podcastificator/aiassist.py
```

## Risks

- Line seconds are approximate (cut padding, pauses and gaps differ); the preview after accepting shows the real
  length, and the note says when the picks fall short.
- The whole kept text goes in one prompt; a long episode may exceed what a 3B model handles well. Add
  `shortcut: one prompt for the whole episode, chunk it if long episodes give poor picks` on `fit_cuts`.
- The overage is measured when the job starts; edits made while it runs are not reflected (proposals stay valid
  word indices, so accepting is still safe).
