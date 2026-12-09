---
id: 001.1
title: Find retakes and production talk mid-clip (plus the shared local-AI helpers and proposed-cut UI)
wave: 001
depends_on: []
---

## Goal

A **Find retakes** button in the web editor asks the local model (contentorder.MODEL via Ollama), one clip at a time,
for lines that are false starts the speaker says again, or production talk ("vou gravar de novo", "pode cortar")
anywhere in a clip. The answer comes back as **proposals**: highlighted lines in the transcript plus a list with
**Cut** per item and **Cut all**. Nothing is struck until the user accepts; accepting is one undoable change, and Save
writes it to edit.md as usual.

This plan also builds the pieces the later plans in this batch reuse, so build them generically:
- `src/podcastificator/aiassist.py`: a new module for every local-model suggestion on an edit (later: fit cuts,
  episode text, vocabulary names). Pure apart from the injectable `ask(prompt) -> str` seam, like `contentorder.llm`.
- `Editor._ai(kind, work, ask)` in webui.py: starts a model job, failing with a setup hint when there is no model.
- In webui.html: `aiButton()` / `aiOff()` helpers and the shared proposed-cut panel (`S.props`, `propsPanel()`,
  `acceptProps()`), which plan 002.1 (fit-to-length cuts) reuses unchanged.

## Scope

In: the module, the Editor job, the HTTP route, the page button, highlighting, proposal panel, tests, README.
Not in: any CLI command; running at prepare (autocut's regex keeps running at prepare as today); word-level (partial
line) proposals; saving proposals across page reloads (they live in the page until accepted or dismissed).

## Files

- `src/podcastificator/aiassist.py` (new)
- `src/podcastificator/webui.py`
- `src/podcastificator/webui.html`
- `tests/test_aiassist.py` (new)
- `tests/test_webui.py`
- `README.md`

## Steps

Read first: `src/podcastificator/contentorder.py` (`Unavailable`, `llm_unavailable`, `_ollama_ask`, the `llm()` prompt
and parse pattern), `src/podcastificator/webui.py` (`Editor._start`, `Editor.check_order`, `_load`, `_handler.do_POST`),
`src/podcastificator/webui.html` (`sortSelect`, `steps`, `jobBody`, `jobDone`, `VERB`, `startJob`, `body()`, `change()`,
the click handler near the end, `load()`), `tests/conftest.py` (autouse `no_local_model`: `llm_unavailable` always
returns "ollama not running (ollama serve)", so tests must pass `ask`).

1. **`aiassist.py`** (module docstring: what the local model suggests for an edit; pure apart from `ask`; an answer
   that is not the JSON asked for raises `contentorder.Unavailable`; nothing is applied until the user accepts it):
   - `answer_json(answer: str)`: the first JSON array or object in the answer. Scan for each `[` or `{` and try
     `json.JSONDecoder().raw_decode(answer[i:])`; return the first success. None found: raise
     `Unavailable("llm: answer was not valid JSON")`. (The 3B model often wraps JSON in chatter.)
   - `lines(words: list[Word], keep: set[int]) -> list[list[int]]`: the kept word indices of one clip grouped by
     `Word.line` (consecutive words with the same `line`, as `editdoc.write` breaks edit.md lines), in order;
     lines with no kept word are left out; words whose `editdoc.tok(w.text)` is empty are left out too.
   - `@dataclass(frozen=True) class Cut: clip_id: str; words: tuple[int, ...]; why: str` with
     `dump() -> {"clip": clip_id, "words": list(words), "why": why}`.
   - `retakes(clip_id, words, keep, ask) -> list[Cut]`: `ls = lines(words, keep)`; empty -> `[]` without asking.
     Prompt (English, like contentorder): "This is the transcript of one audio clip of a podcast, one numbered line
     per sentence. List the lines to cut: (a) false starts and retakes: a sentence the speaker abandons or gets wrong
     and then says again; keep the last complete take and list the earlier ones; (b) production talk meant for the
     people recording, not for listeners (about the recording itself, e.g. 'vou gravar de novo', 'pode cortar
     essa parte', 'deixa eu começar de novo'). Answer with a JSON array of objects like
     [{"line": 3, "why": "retake"}] where why is "retake" or "production talk", and nothing else. Answer [] if
     nothing should be cut." then a blank line and `"{n}. {text}"` per line, n from 1, text = the line's kept
     words' `.text.strip()` joined by spaces.
     Parse with `answer_json`; not a list -> raise `Unavailable("llm: answer was not a list of lines")`. For each
     entry: take `line` from a dict (or the entry itself if it is an int); skip bools, non-ints, out-of-range and
     repeated lines; `why` = `str(entry.get("why") or "")` for dicts else `""`. Return `Cut(clip_id, tuple(ls[n-1]), why)`
     in answer order.
2. **webui.py**: `from . import aiassist`.
   - `Editor._ai(self, kind, work, ask=None) -> dict`: docstring "Start work(log, ask) as the one job, on the local
     model unless `ask` is given; the job fails with how to set it up when the local AI is not available."
     ```python
     def run(log):
         if ask is None and (reason := contentorder.llm_unavailable()):
             raise ValueError(f"local AI not available: {reason}. Set it up under Settings on the projects page")
         return work(log, ask or contentorder._ollama_ask)
     return self._start(kind, run)
     ```
     (Leave `check_order` as it is.)
   - `Editor.retakes(self, sel: Selection, ask=None) -> dict`: job kind `"retakes"`. work: for each `cid` in
     `sel.order` not in `sel.dropped`: `words = self.sources[cid].words`, `keep = set(range(len(words))) - sel.cut.get(cid, set())`,
     `log(f"{cid}: asking {contentorder.MODEL}")`, `cuts += aiassist.retakes(cid, words, keep, ask)`; on
     `contentorder.Unavailable as e` append note `f"{cid}: not checked ({e})"` and go on. Return
     `{"proposals": [c.dump() for c in cuts], "notes": notes}`. It never writes edit.md.
   - `_handler.do_POST`: after `sel = _load(body, editor.sources)` add
     `if self.path == "/api/retakes": return self._json(editor.retakes(sel))`.
   - Add `retakes` to the `Job.kind` comment.
3. **webui.html**
   - `S` gets `props:null` (`{ kind, items:[{clip, words, why}] }`); `load()` resets `props:null` in its `Object.assign`
     (a prepare may have changed the clips).
   - Helpers, next to `sortSelect`:
     `aiOff()` returns the `<p class="ai-off">Local AI not set up: … Open Settings …</p>` markup now inlined in
     `sortSelect` (move it, unchanged). `aiButton(attr, label, kind, busyLabel, title)` returns `''` unless `S.canRun`,
     else `<button class="quiet ai" ${attr} ${running() || S.aiUnavailable ? 'disabled' : ''} title="…">${running() && S.job.kind === kind ? busyLabel : label}</button>`.
     Rewrite `sortSelect` with them (same output as now). Make the `.ai-off` CSS apply in the right panel too
     (keep the `.wb-l .ai-off` margins; add a plain `.ai-off { font-size:12px; color:var(--mute); }`).
   - Highlight: in `render()`, build once `const pw = {}; for (const x of S.props?.items ?? []) for (const i of x.words) (pw[x.clip] ??= new Set()).add(i);`
     and add class `prop` to a `.w` span when `pw[cid]?.has(i)`. CSS: `.w.prop { text-decoration:underline wavy var(--warn); text-underline-offset:3px; }`.
   - `propsPanel()`: `''` when no items; else a `<div class="props">` with a header (`PROPS_TITLE[S.props.kind]`,
     a `Cut all N` button `data-accept-all`, a quiet `Dismiss` `data-props-x`) and a `<ul class="iss">` with one
     `<li class="warn">` per item: a link `<a href="#" class="spot" data-spot-cid=… data-spot-t=…>` showing
     `"{clip} @ m:ss"` (time = `S.clips[clip].words[words[0]].s`; the existing click handler's `spotCid` branch already
     scrolls and plays), the words' text, `<small>` why, and a `Cut` button `data-accept="k"`. Style `.props` like
     `.job` (reuse the classes; add at most a margin rule). `const PROPS_TITLE = { retakes:'Retakes and production talk the AI would cut' };`
   - `acceptProps(ks)`: take those items, remove them from `S.props.items` (set `S.props = null` when empty), then
     `change(() => { for (const x of taken) for (const i of x.words) S.cut[x.clip]?.add(i); })` — one undoable change.
   - `steps()`: return `${tabs}<div id="job"></div>${propsPanel()}${body}`. In the Edit step, `go` becomes
     `toIss(notes.length) + aiButton('data-ai-retakes', 'Find retakes', 'retakes', 'Finding retakes…', 'Ask the local AI for false starts said again and production talk inside the clips. Nothing is cut until you accept')`
     and, when `S.canRun && S.aiUnavailable`, `aiOff()` after it.
   - `VERB.retakes = 'Finding retakes with AI'`; in `jobBody` add `retakes:'Find retakes'` to the failed-name map and,
     before the render branch, a generic branch for any result with proposals:
     `if (r?.proposals) return { cls:r.notes.length ? 'warn' : '', head:r.proposals.length ? `The AI suggests ${r.proposals.length} cut${r.proposals.length > 1 ? 's' : ''}: accept them below` : 'The AI found nothing to cut', msg:'', notes:r.notes };`
   - `jobDone`: before the final `else await loadRenders()`, `else if (j.result?.proposals) S.props = { kind:j.kind, items:j.result.proposals };`
     (unsaved edits stay; failed jobs have no result).
   - Click handler: `data-ai-retakes` -> `startJob('api/retakes', JSON.parse(body()))`; `data-accept` ->
     `acceptProps([+t.dataset.accept])`; `data-accept-all` -> `acceptProps(S.props.items.map((_, k) => k))`;
     `data-props-x` -> `S.props = null; render();`.
4. **Tests**
   - `tests/test_aiassist.py`: `answer_json` finds `[1, 2]` in `'Sure! [1, 2] done'`, a nested
     `[{"line": 1}]`, an object, and raises `Unavailable` for `"no idea"`. `retakes` with
     `words("a b c d e f", line_every=2)` from `test_editing` (3 lines), keep = all but index 0, a fake `ask` that records
     its prompt and returns `'[{"line": 1, "why": "retake"}, {"line": 9}, {"line": 1}, true]'` -> exactly
     `[Cut("001", (1,), "retake")]`, and the prompt contains `"1. b"` and `"3. e f"`. A non-JSON answer raises
     `Unavailable`. No kept words -> `[]` and `ask` is never called.
   - `tests/test_webui.py`: with `split_editor(tmp_path)` and `sel = ed._selection(ed._text())`:
     `finish(ed, ed.retakes(sel))` has `"local AI not available"` in its error (conftest has no model); with
     `ask=lambda p: '[{"line": 1, "why": "retake"}]'` the result has one proposal per kept, non-dropped clip with a
     word, each `{"clip": cid, "words": [...], "why": "retake"}`, and edit.md is byte-for-byte unchanged. Over HTTP
     (`server(ed, 0)`, like `test_jobs_over_http`) POST `/api/retakes` with the state's order/dropped/cut -> 200 and
     `kind == "retakes"`; wait with `finish`. A page test: `'data-ai-retakes'`, `'data-accept-all'` and
     `'function propsPanel'` are in `webui.PAGE.read_text()`.
5. **README.md**: in "Editing in the browser", one or two sentences: **Find retakes** (Edit step) asks the local model
   for false starts and production talk inside clips, shown underlined and listed with **Cut** / **Cut all**; nothing
   is cut until you accept; greyed with the reason when the local AI is not set up. Add a Code map row:
   `| aiassist.py | the local model's suggestions on an edit: retakes to cut (more in later features) |`.

Commit after each step. Run `uv run pytest -q` before finishing.

## Acceptance

```sh
uv run pytest -q tests/test_aiassist.py tests/test_webui.py
uv run pytest -q
grep -q 'data-ai-retakes' src/podcastificator/webui.html
grep -q 'function acceptProps' src/podcastificator/webui.html
grep -q 'aiassist.py' README.md
```

## Risks

- A 3B model is weak at spotting retakes; proposals may be poor. They are only proposals, so the harm is noise.
- Whole-line granularity: a false start inside one Whisper segment proposes the whole line. Add a
  `shortcut: whole lines only, word spans when the model can quote them reliably` comment on `retakes`.
- One model call per clip on CPU can take minutes; the job logs each clip so the page shows progress.
- webui.html and webui.py are shared with every later plan in this batch; keep the helpers generic and named as above,
  because 002.1, 003.1 and 004.1 call them.
