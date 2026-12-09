---
id: 003.1
title: Generate episode text (title, description, topics) into out/<name>-notes.md
wave: 003
depends_on: [001.1]   # reuses aiassist.answer_json, Editor._ai and the page's aiButton/aiOff; after 002.1 only because both edit webui.py/webui.html
---

## Goal

A **Generate episode text** button in the web editor asks the local model for a title, a short description and a
bullet list of topics, from the text the edit keeps (struck words and dropped clips left out). The result is written
to `out/<name>-notes.md` (`<name>` = the episode folder name, as renders use) and shown in an "Episode text" panel
in a textarea the user can edit, with a **Copy** button. No timestamped chapters.

## Scope

In: `aiassist.kept_text` and `aiassist.episode_text`, `Episode.notes_file`, `Editor.episode_text`, the state field,
the HTTP route, the page panel, tests, README.
Not in: chapters/timestamps; saving the textarea's edits back to the file (the file itself is plain Markdown the user
may edit); any CLI command.

## Files

- `src/podcastificator/aiassist.py`
- `src/podcastificator/episode.py`
- `src/podcastificator/webui.py`
- `src/podcastificator/webui.html`
- `tests/test_aiassist.py`
- `tests/test_webui.py`
- `README.md`

## Steps

Read first: `src/podcastificator/aiassist.py` (`answer_json`, `lines`), `Editor._ai`, `Editor.state`, `Editor.retakes`
and `_handler.do_POST` in `src/podcastificator/webui.py`; `Episode.out`, `Episode.next_output` and `renders()` in
`src/podcastificator/episode.py` (renders only lists audio suffixes, so a `.md` in out/ is not a render); in
`src/podcastificator/webui.html` `steps`, `aiButton`, `aiOff`, `VERB`, `jobBody`, `jobDone`, `load`, the click handler.
`tests/conftest.py` has no local model: tests pass `ask`.

1. **aiassist.py**
   - `kept_text(clips: list[tuple[str, list[Word], set[int]]]) -> str`: clips = (speaker, words, kept indices) in play
     order, dropped clips left out; one line per clip `f"{speaker}: {kept words' .text.strip() joined by spaces}"`,
     clips with nothing kept skipped, lines joined by `"\n"`.
   - `episode_text(title: str, text: str, ask) -> str`: prompt "Below is the edited transcript of a podcast episode
     titled "{title}". In the language the episode is spoken in, write: a short title, a description of two or three
     sentences, and the topics discussed, in order. Answer with a JSON object {"title": "...", "description": "...",
     "topics": ["...", "..."]} and nothing else." + blank line + text.
     Parse with `answer_json`; it must be a dict with a non-empty str `title`, a str `description` and a list
     `topics`; otherwise raise `Unavailable("llm: answer was not the episode text asked for")`. Return
     `f"# {title}\n\n{description}\n\n" + "".join(f"- {t}\n" for t in topics if isinstance(t, str) and t.strip())`
     with every string `.strip()`ped.
2. **episode.py**: `notes_file = property(lambda s: s.out / f"{s.root.name}-notes.md")` next to `out`, with a
   one-line comment (the episode text the web editor generates). Add the file to the layout list in the module
   docstring.
3. **webui.py**
   - `Editor.episode_text(self, sel: Selection, ask=None) -> dict`, job kind `"eptext"`. Before starting:
     `ValueError` if `self.episode is None` is handled by `_start`; build
     `text = aiassist.kept_text([(self.speakers[c], self.sources[c].words, set(range(len(self.sources[c].words))) - sel.cut.get(c, set())) for c in sel.order if c not in sel.dropped])`
     and raise `ValueError("nothing kept to describe")` if empty. work: log `f"asking {contentorder.MODEL} for the episode text"`,
     `md = aiassist.episode_text(self.title, text, ask)`, `f = self.episode.notes_file`, `f.parent.mkdir(exist_ok=True)`,
     if `f` exists copy its text to `f.with_name(f.name + ".bak")` (hand edits survive one regeneration), write `md`,
     return `{"name": f.name, "text": md}`.
   - `state()`: add `"episodeText": f.read_text() if self.episode and (f := self.episode.notes_file).exists() else None`.
   - `do_POST`: after `sel = _load(...)`, `if self.path == "/api/episode-text": return self._json(editor.episode_text(sel))`.
4. **webui.html**
   - `S.episodeText` from `load()` (`episodeText:d.episodeText`).
   - `textPanel()`: `''` unless `S.canRun`; else `<div class="eptext"><p class="lbl">Episode text</p>` + `aiButton('data-ai-text', S.episodeText != null ? 'Generate again' : 'Generate episode text', 'eptext', 'Writing…', 'Ask the local AI for a title, a short description and the topics, from the text you kept. Written to out/<name>-notes.md')`
     + `aiOff()` when `S.aiUnavailable` + (when `S.episodeText != null`) `<textarea id="ep-text" rows="10" aria-label="Episode text">${esc(S.episodeText)}</textarea><button class="quiet" data-copy-text>Copy</button>`.
     Append it after the `<ol class="steps">` in the Steps tab body of `steps()`. Minimal CSS: textarea full width,
     the page's fonts (`font:13px/1.5 var(--ui)`), a margin.
   - `document.addEventListener('input', e => { if (e.target.id === 'ep-text') S.episodeText = e.target.value; });`
     (the page re-renders on other changes; this keeps typed edits).
   - Click: `data-ai-text` -> `startJob('api/episode-text', JSON.parse(body()))`; `data-copy-text` ->
     `navigator.clipboard.writeText(S.episodeText ?? '').then(() => { t.textContent = 'Copied'; });`.
   - `VERB.eptext = 'Writing the episode text with AI'`; failed-name map `eptext:'Episode text'`; `jobBody` branch for
     `j.kind === 'eptext'`: `{ cls:'', head:`Wrote out/${r.name}`, msg:'Shown under Episode text: edit it there, then Copy.', notes:[] }`;
     `jobDone`: `else if (j.kind === 'eptext') { if (j.result) S.episodeText = j.result.text; }` before the final `else`.
5. **Tests**
   - `tests/test_aiassist.py`: `kept_text` leaves out struck words and skips a clip with nothing kept;
     `episode_text("T", "Host: oi", ask=lambda p: '{"title": " Ep ", "description": "D.", "topics": ["a", " ", 3, "b"]}')`
     == `"# Ep\n\nD.\n\n- a\n- b\n"`, and the prompt it got contains `"Host: oi"`. `'{"title": ""}'` and `"[]"` raise `Unavailable`.
   - `tests/test_webui.py` with `split_editor(tmp_path)`, `sel = ed._selection(ed._text())`: without `ask` the job
     error says "local AI not available" and no notes file exists; with a fake `ask` returning the JSON above the
     result's `name` is `"ep-notes.md"`, `(ep.out / "ep-notes.md").read_text()` equals the result's `text` and
     `ed.state()["episodeText"]`; running it again leaves the first text in `ep-notes.md.bak`; `ed.renders()` still
     lists no `.md`. All clips dropped -> `ValueError`. Page test: `'data-ai-text'` and `'data-copy-text'` in the page.
6. **README.md**: in "Editing in the browser", one sentence on **Generate episode text** (title, description, topic
   bullets from the kept text, written to `out/<name>-notes.md`, editable and copyable in the panel; regenerating
   keeps the previous file as `.bak`). Add `<name>-notes.md` to the out/ layout if the README lists it. Extend the
   Code map row of `aiassist.py` with "episode text".

Commit after each step. Run `uv run pytest -q` before finishing.

## Acceptance

```sh
uv run pytest -q tests/test_aiassist.py tests/test_webui.py
uv run pytest -q
grep -q 'data-ai-text' src/podcastificator/webui.html
grep -q 'def episode_text' src/podcastificator/aiassist.py
grep -q 'notes_file' src/podcastificator/episode.py
```

## Risks

- Edits typed in the textarea are not written to the file and are lost on reload; say so in the panel's tooltip or
  leave a `shortcut: textarea edits stay in the page, add a save if users ask` comment.
- The whole kept text goes in one prompt; a long episode may exceed a 3B model's useful context. Add a `shortcut:`
  comment on `episode_text`.
- The model may answer in English for a Portuguese episode despite the prompt; acceptable, the text is editable.
