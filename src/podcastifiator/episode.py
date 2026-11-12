"""One episode on disk:

    episodes/<name>/
      episode.yaml     format + title (+ extra vocabulary for this episode's guests)
      raw/             files as received (001_Host.m4a, ...)
      work/            enhanced WAVs and word-level transcripts (cache, safe to delete)
      edit.md          the editable transcript
      out/             rendered episode
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import yaml

from . import audio, autocut, editdoc, render, transcribe
from .clips import Clip, discover
from .config import Format, load_format


@dataclass
class Episode:
    root: Path
    meta: dict
    fmt: Format

    raw = property(lambda s: s.root / "raw")
    work = property(lambda s: s.root / "work")
    edit_md = property(lambda s: s.root / "edit.md")
    title = property(lambda s: s.meta.get("title") or s.root.name)

    @classmethod
    def open(cls, root: Path) -> "Episode":
        meta = yaml.safe_load((root / "episode.yaml").read_text())
        return cls(root, meta, load_format(meta["format"]))

    @classmethod
    def create(cls, root: Path, fmt_name: str, sources: list[Path], title: str | None) -> "Episode":
        fmt = load_format(fmt_name)
        (root / "raw").mkdir(parents=True, exist_ok=True)
        for src in sources:
            for f in (sorted(src.iterdir()) if src.is_dir() else [src]):
                if f.is_file():
                    shutil.copy2(f, root / "raw" / f.name)
        meta = {"format": fmt.path.stem, "title": title or f"{fmt.name} — {root.name}", "vocabulary": ""}
        (root / "episode.yaml").write_text(yaml.safe_dump(meta, allow_unicode=True, sort_keys=False))
        return cls(root, meta, fmt)

    def clips(self) -> tuple[list[Clip], list[str]]:
        return discover(self.raw, self.fmt)

    def wav(self, c: Clip) -> Path:
        return self.work / f"{c.label}.wav"

    def words_path(self, c: Clip) -> Path:
        return self.work / f"{c.label}.words.json"

    def prepare(self, log=print, force: bool = False) -> list[str]:
        """Enhance + transcribe every clip (cached), then write edit.md if it doesn't exist."""
        self.work.mkdir(exist_ok=True)
        clips, warnings = self.clips()
        tr = self.fmt["transcription"]
        prompt = ", ".join(v for v in (self.fmt["vocabulary"], self.meta.get("vocabulary")) if v) or None
        for c in clips:
            if force or not self.wav(c).exists():
                log(f"enhance   {c.src.name}")
                audio.enhance(c.src, self.wav(c), self.fmt.chain_for(c.speaker))
            if force or not self.words_path(c).exists():
                log(f"transcribe {c.label}")
                transcribe.save(transcribe.transcribe(self.wav(c), self.fmt["language"], tr["model"],
                                                      tr["compute_type"], prompt), self.words_path(c))
        if self.edit_md.exists() and not force:
            warnings.append("edit.md already exists, left untouched (use --force to regenerate)")
        else:
            ed = self.fmt["edit"]
            rows = []
            for c in clips:
                w = transcribe.read(self.words_path(c))
                rows.append((c.id, c.speaker, w, autocut.suggest(w, ed["autocut_phrases"], ed["edge_window"])))
            self.edit_md.write_text(editdoc.write(self.title, rows))
        return warnings

    def render(self, out: Path | None = None, log=print) -> tuple[Path, float, list[str]]:
        clips = {c.id: c for c in self.clips()[0]}
        words = {cid: transcribe.read(self.words_path(c)) for cid, c in clips.items()}
        edits = editdoc.read(self.edit_md.read_text(), words)
        ed, o = self.fmt["edit"], self.fmt["output"]
        notes = [n for e in edits for n in e.notes]
        pieces = []
        intro = self.fmt.resolve(o.get("intro"))
        if intro:
            pieces.append(audio.load(intro))
        for e in edits:
            x = audio.load(self.wav(clips[e.clip_id]))
            sp = render.spans(words[e.clip_id], e.keep, ed["pad"], ed["max_pause"], len(x) / audio.SR)
            if sp:
                pieces.append(render.cut(x, sp))
        outro = self.fmt.resolve(o.get("outro"))
        if outro:
            pieces.append(audio.load(outro))
        track = render.splice(pieces, ed["gap"])
        out = out or self.root / "out" / f"{self.root.name}.{o['format']}"
        out.parent.mkdir(exist_ok=True)
        tmp = self.work / "_mix.wav"
        audio.save_wav(track, tmp)
        log("mastering")
        audio.master(tmp, out, o)
        tmp.unlink()
        dur = len(track) / audio.SR
        cap = self.fmt["max_duration"]
        if cap and dur > cap:
            notes.append(f"OVER max duration by {dur - cap:.0f}s ({dur / 60:.1f} min > {cap / 60:.0f} min)")
        return out, dur, notes
