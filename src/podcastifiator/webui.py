"""`podcastifiator edit`: pick cuts in a web page instead of a text editor.

The page shows edit.md as a document: strike words by clicking or dragging across them, drop whole
clips, drag clips into a new order, listen to any clip as edited. Saving writes edit.md (struck words
come out as ~~text~~, dropped clips lose their section), keeping the previous file as edit.md.bak.

    Editor   the episode's edit.md as a Selection: preview it, save it (refuses if edit.md changed meanwhile)
    server() a local HTTP server for webui.html, the JSON API and the clips' enhanced audio
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import audio, editdoc
from .config import EditSettings
from .cutlist import Source, plan
from .editdoc import Selection

PAGE = Path(__file__).with_name("webui.html")


class Conflict(RuntimeError):
    pass


def _version(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


@dataclass
class Editor:
    edit_md: Path
    title: str
    speakers: dict[str, str]            # clip id -> speaker
    sources: dict[str, Source]          # clip id -> enhanced audio + transcript
    edit: EditSettings
    intro: Source | None = None
    outro: Source | None = None
    max_duration: float | None = None

    @classmethod
    def open(cls, ep) -> "Editor":
        """Raises StaleClip if a clip needs `prepare` first."""
        store = ep.prepared()
        ready = [store.get(c, build=False) for c in ep.clips()[0]]
        o = ep.fmt.output
        bookend = lambda p: Source(p, audio.duration(p)) if p else None  # noqa: E731
        return cls(ep.edit_md, ep.title, {p.clip.id: p.clip.speaker for p in ready},
                   {p.clip.id: Source(p.wav, p.duration, p.words) for p in ready}, ep.fmt.edit,
                   bookend(o.intro), bookend(o.outro), ep.fmt.max_duration)

    def _text(self) -> str:
        return self.edit_md.read_text() if self.edit_md.exists() else ""

    def _words(self) -> dict:
        return {cid: s.words for cid, s in self.sources.items()}

    def state(self) -> dict:
        """Everything the page starts from: clips with their words, the current selection, a version to save against."""
        text = self._text()
        if text:
            sel = editdoc.selection(text, self._words())
            edits, _ = editdoc.read(text, self._words())
            respelled = [e.clip_id for e in edits if e.respelled]
        else:
            sel, respelled = Selection(list(self.sources), set(), {cid: set() for cid in self.sources}), []
        return {
            "title": self.title, "maxDuration": self.max_duration, "version": _version(text),
            "respelled": respelled, **_dump(sel),
            "clips": {cid: {"speaker": self.speakers[cid], "duration": s.duration,
                            "words": [{"s": w.start, "e": w.end, "t": w.text.strip(), "line": w.line} for w in s.words]}
                      for cid, s in self.sources.items()},
        }

    def preview(self, sel: Selection) -> dict:
        """The edit.md this selection writes, and what `render` would make of it."""
        text = editdoc.write_selection(self.title, sel, {cid: (self.speakers[cid], s.words) for cid, s in self.sources.items()})
        cut = plan(text, self.sources, self.edit, intro=self.intro, outro=self.outro, max_duration=self.max_duration)
        by_path = {s.path: cid for cid, s in self.sources.items()}
        per_clip = {cid: 0.0 for cid in self.sources}
        for p in cut.pieces:
            if p.source in by_path:
                per_clip[by_path[p.source]] += p.duration
        return {"text": text, "duration": cut.duration, "notes": list(cut.notes), "perClip": per_clip}

    def save(self, sel: Selection, version: str) -> str:
        """Write edit.md, backing up the old one. Raises Conflict if edit.md changed since `version`."""
        old = self._text()
        if _version(old) != version:
            raise Conflict("edit.md changed on disk since the page loaded it; reload the page")
        text = self.preview(sel)["text"]
        if old:
            self.edit_md.with_name("edit.md.bak").write_text(old)
        self.edit_md.write_text(text)
        return _version(text)


def _dump(sel: Selection) -> dict:
    return {"order": sel.order, "dropped": sorted(sel.dropped), "cut": {k: sorted(v) for k, v in sel.cut.items()}}


def _load(body: dict, clips) -> Selection:
    order = [c for c in body["order"] if c in clips]
    if sorted(order) != sorted(clips):
        raise ValueError("order must list every clip once")
    return Selection(order, set(body["dropped"]) & set(clips),
                     {cid: {int(i) for i in body["cut"].get(cid, [])} for cid in clips})


def _handler(editor: Editor):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code: int, body: bytes, ctype: str, headers=()):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for h in headers:
                self.send_header(*h)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json")

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/":
                return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            if path == "/api/state":
                return self._json(editor.state())
            if path.startswith("/audio/") and (src := editor.sources.get(path[len("/audio/"):])):
                return self._audio(src.path)
            self._send(404, b"not found", "text/plain")

        def _audio(self, wav: Path):
            size = wav.stat().st_size
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
            a, b, code = 0, size - 1, 200
            if m and (m[1] or m[2]):
                a, b, code = (int(m[1]), min(int(m[2] or size - 1), size - 1), 206) if m[1] else (size - int(m[2]), size - 1, 206)
            with wav.open("rb") as f:   # the browser asks for ranges while seeking; never read the whole clip
                f.seek(a)
                data = f.read(b - a + 1)
            hdrs = [("Accept-Ranges", "bytes")] + ([("Content-Range", f"bytes {a}-{b}/{size}")] if code == 206 else [])
            self._send(code, data, "audio/wav", hdrs)

        def do_POST(self):
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or "{}")
                sel = _load(body, editor.sources)
                if self.path == "/api/preview":
                    return self._json(editor.preview(sel))
                if self.path == "/api/save":
                    return self._json({"version": editor.save(sel, body.get("version", ""))})
                self._json({"error": "not found"}, 404)
            except Conflict as e:
                self._json({"error": str(e)}, 409)
            except (ValueError, KeyError, TypeError) as e:
                self._json({"error": f"bad request: {e}"}, 400)

    return H


def server(editor: Editor, port: int = 8765) -> ThreadingHTTPServer:
    """Bound to localhost only: the page can rewrite edit.md. port=0 picks a free one."""
    return ThreadingHTTPServer(("127.0.0.1", port), _handler(editor))
