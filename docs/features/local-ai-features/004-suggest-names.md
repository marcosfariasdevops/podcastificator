---
id: 004.1
title: Suggest proper names for the episode.yaml vocabulary
wave: 004
depends_on: [001.1]   # reuses aiassist.answer_json, Editor._ai and the page's aiButton/aiOff; after 003.1 only because all edit webui.py/webui.html
---

## Goal

A **Suggest names** button in the web editor's Prepare step asks the local model, one clip at a time, for the proper
names in the transcripts (people, places, organisations, brands). The new ones (not already in the format's or the
episode's vocabulary) are listed with checkboxes, all checked; **Add to vocabulary** appends the checked ones to
`vocabulary` in episode.yaml. The page then says Whisper uses them only from the next prepare and offers the existing
**Prepare again…** dialog; prepare is never started automatically.

## Scope

In: `aiassist.names`, `aiassist.new_names`, `Editor.suggest_names` (job), `Editor.add_vocabulary` (sync), two HTTP
routes, the page button and checkbox panel, tests, README.
Not in: starting prepare; editing or removing existing vocabulary; any CLI command.

## Files

- `src/podcastificator/aiassist.py`
- `src/podcastificator/webui.py`
- `src/podcastificator/webui.html`
- `tests/test_aiassist.py`
- `tests/test_webui.py`
- `README.md`

## Steps

Read first: `src/podcastificator/aiassist.py` (`answer_json`), `Editor._ai`, `Editor.prepare` (how it saves
`vocabulary` to `episode.meta` with `save_meta()`), `Editor.state` (`vocabulary`), `Busy`, and `_handler.do_POST`
in `src/podcastificator/webui.py`; `Episode.prepared` in `src/podcastificator/episode.py` (vocabulary = the format's
`fmt.vocabulary` plus `meta["vocabulary"]`, comma-separated); in `src/podcastificator/webui.html` `steps` (the
Prepare step's `go`), `openPrepare`, `aiButton`, `aiOff`, `propsPanel` (for the panel's look), `VERB`, `jobBody`,
`jobDone`, `plain`, the click and change handlers. `tests/conftest.py` has no local model: tests pass `ask`.

1. **aiassist.py**
   - `names(text: str, ask) -> list[str]`: `[]` without asking for blank text. Prompt: "List the proper names in this
     podcast transcript: people, places, organisations, brands and show names, spelled as they are normally written.
     Answer with a JSON array of strings and nothing else; [] if there are none." + blank line + text. Parse with
     `answer_json`; not a list -> `Unavailable("llm: answer was not a list of names")`. Keep str entries, each
     `.strip()`ped with commas replaced by spaces (the vocabulary is comma-separated), 2 to 60 chars, containing a letter.
   - `new_names(found: list[str], vocabulary: str) -> list[str]`: `found` without repeats and without names already in
     `vocabulary` (split on commas), both compared case-insensitively (`str.casefold`), first spelling kept, order kept.
2. **webui.py**
   - `Editor.suggest_names(self, ask=None) -> dict`, job kind `"names"`. work: for every clip in `self.sources` (all
     clips, dropped too: they are all transcribed), `log(f"{cid}: asking {contentorder.MODEL}")`,
     `found += aiassist.names(" ".join(w.text.strip() for w in words), ask)`; `contentorder.Unavailable as e` ->
     note `f"{cid}: not read ({e})"`, go on. Return
     `{"names": aiassist.new_names(found, self._vocabulary()), "notes": notes}`.
   - `_vocabulary()`: `", ".join(v for v in (self.episode.fmt.vocabulary, self.episode.meta.get("vocabulary")) if v)`.
   - `Editor.add_vocabulary(self, names: list) -> dict`: `ValueError` without an episode; `TypeError("names must be a list of strings")`
     unless a list of str. Take the lock without waiting (`if not self._busy.acquire(blocking=False): raise Busy("a job is running; wait for it")`,
     release in `finally`), so it never writes episode.yaml under a running prepare. `added = aiassist.new_names([n.replace(",", " ").strip() for n in names if n.strip()], self._vocabulary())`;
     if any, `meta["vocabulary"] = ", ".join(v for v in ((meta.get("vocabulary") or "").strip(), *added) if v)` and
     `save_meta()`. Return `{"vocabulary": meta.get("vocabulary") or "", "added": added}`.
   - `do_POST`, before `sel = _load(...)` (these bodies carry no selection):
     `if self.path == "/api/names": return self._json(editor.suggest_names())` and
     `if self.path == "/api/vocabulary": return self._json(editor.add_vocabulary(body.get("names")))`.
     `Busy` already maps to 409 and `TypeError` to 400.
3. **webui.html**
   - `S.names = null`; `load()` resets it. Shapes: `{ items:[...], on:Set(of indices) }` after the job,
     `{ added:[...] }` after adding.
   - Prepare step `go`: after the Prepare again… button, `aiButton('data-ai-names', 'Suggest names', 'names', 'Finding names…', 'Ask the local AI for proper names in the transcripts, to add to the vocabulary Whisper uses to spell them')`
     and `aiOff()` when `S.canRun && S.aiUnavailable`.
   - `namesPanel()`, placed in `steps()` right after `propsPanel()`, styled like it:
     `''` when `!S.names`, or when `S.names.items` is empty (the job strip already says none were found);
     with `added`: "Added {names} to the vocabulary in episode.yaml. Whisper uses it from the next prepare; it is not
     started for you." + `<button data-prepare>Prepare again…</button>` + Dismiss (`data-names-x`);
     else a header "Names for the vocabulary" with Dismiss, one `<label class="opt"><input type="checkbox" data-name="k" …><span>name</span></label>`
     per item, and `<button data-names-add ${on.size ? '' : 'disabled'}>Add ${on.size} to vocabulary</button>`.
   - Change handler: `data-name` toggles index `k` in `S.names.on`, then `render()`.
   - Click handler: `data-ai-names` -> `startJob('api/names', {})`; `data-names-x` -> `S.names = null; render();`;
     `data-prepare` -> `openPrepare()`; `data-names-add` -> POST `api/vocabulary` with
     `{ names:[...S.names.on].map(k => S.names.items[k]) }`; on error `S.msg = plain(j.error)`; on success
     `S.vocabulary = j.vocabulary; S.names = { added:j.added };` then `render()` (the Prepare dialog prefills from
     `S.vocabulary`, so it shows the new names).
   - `VERB.names = 'Finding names with AI'`; failed-name map `names:'Suggest names'`; `jobBody` branch for
     `j.kind === 'names'`: head `${r.names.length} new name${r.names.length === 1 ? '' : 's'} found` or
     `'No new names found'`, `notes:r.notes`; `jobDone`: `else if (j.kind === 'names') { if (j.result) S.names = { items:j.result.names, on:new Set(j.result.names.map((_, k) => k)) }; }`
     before the final `else`.
4. **Tests**
   - `tests/test_aiassist.py`: `names("x", ask=lambda p: '["Xique-Xique", "  Zé da Silva ", "Palmas,PB", 3, "a", ""]')` ==
     `["Xique-Xique", "Zé da Silva", "Palmas PB"]`, blank text never calls `ask`, `"nope"` raises `Unavailable`;
     `new_names(["Cuité", "palmas", "Palmas", "João"], "Cuité, Recife") == ["palmas", "João"]`.
   - `tests/test_webui.py` with `split_editor(tmp_path)` (format bom-dia-cuite, whose vocabulary already has
     "Cuité"): without `ask` the job error says "local AI not available"; with
     `ask=lambda p: '["Cuité", "Xique-Xique"]'` the result's `names == ["Xique-Xique"]` and `ed.transcriber.calls`
     did not grow. `ed.add_vocabulary(["Xique-Xique"])` -> `added == ["Xique-Xique"]`,
     `yaml.safe_load((ep.root / "episode.yaml").read_text())["vocabulary"]` contains it, `ed.state()["vocabulary"]`
     too; adding it again -> `added == []`; with `ed._busy` held -> `Busy`; `ed.add_vocabulary("x")` -> `TypeError`.
     Page test: `'data-ai-names'` and `'data-names-add'` in the page.
5. **README.md**: in "Editing in the browser", one sentence: **Suggest names** (Prepare step) lists proper names the
   local model finds in the transcripts with checkboxes; checked ones are appended to `vocabulary` in episode.yaml,
   and Whisper uses them from the next **Prepare…**, which is not started for you. Extend the Code map row of
   `aiassist.py` with "vocabulary names".

Commit after each step. Run `uv run pytest -q` before finishing.

## Acceptance

```sh
uv run pytest -q tests/test_aiassist.py tests/test_webui.py
uv run pytest -q
grep -q 'data-ai-names' src/podcastificator/webui.html
grep -q 'def add_vocabulary' src/podcastificator/webui.py
grep -q 'def new_names' src/podcastificator/aiassist.py
```

## Risks

- Whisper's own misspellings become the model's input, so a suggested name may carry the misspelling; the user picks
  with the checkboxes, and can fix spelling in the Prepare dialog's vocabulary box before preparing.
- A small model also lists common words as names; unchecked by the user, never added on their own.
- Changing the vocabulary makes the next prepare transcribe every clip again (slow); the panel says so via
  "Whisper uses it from the next prepare".
