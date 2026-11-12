"""One episode on disk:

    episodes/<name>/
      episode.yaml     format + title (+ extra vocabulary for this episode's guests)
      raw/             files as received (001_Host.m4a, ...)
      work/            prepared clips: enhanced WAVs and transcripts (cache, rebuilt when stale)
      edit.md          the editable transcript
      out/             rendered episode
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

import yaml

from . import audio, autocut, editdoc, render
from .clips import Clip, discover
from .config import Format, load_format
from .cutlist import CutList, Source, plan
from .prepared import PreparedClips
from .transcribe import Transcriber, Whisper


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

    def prepared(self, transcriber: Transcriber | None = None) -> PreparedClips:
        vocab = ", ".join(v for v in (self.fmt.vocabulary, self.meta.get("vocabulary")) if v) or None
        t = self.fmt.transcription
        return PreparedClips(self.work, self.fmt.chain_for,
                             transcriber or Whisper(self.fmt.language, t.model, t.compute_type), vocab)

    def prepare(self, log=print, rebuild: bool = False, reset_edit: bool = False,
                transcriber: Transcriber | None = None) -> list[str]:
        """Bring every prepared clip up to date, then write edit.md if missing (or when reset_edit)."""
        clips, warnings = self.clips()
        store = self.prepared(transcriber)
        ready = [store.get(c, build=True, rebuild=rebuild, log=log) for c in clips]
        if self.edit_md.exists() and not reset_edit:
            warnings.append("edit.md already exists, left untouched (use --reset-edit to regenerate)")
        else:
            ed = self.fmt.edit
            rows = [(p.clip.id, p.clip.speaker, p.words, autocut.suggest(p.words, list(ed.autocut_phrases), ed.edge_window))
                    for p in ready]
            self.edit_md.write_text(editdoc.write(self.title, rows))
        return warnings

    def plan(self, transcriber: Transcriber | None = None) -> CutList:
        """What render would produce, without decoding any audio. Raises StaleClip if prepare is due."""
        store = self.prepared(transcriber)
        clips = {}
        for c in self.clips()[0]:
            p = store.get(c, build=False)
            clips[c.id] = Source(p.wav, p.duration, p.words)
        o = self.fmt.output
        bookend = lambda path: Source(path, audio.duration(path)) if path else None  # noqa: E731
        return plan(self.edit_md.read_text(), clips, self.fmt.edit, intro=bookend(o.intro),
                    outro=bookend(o.outro), max_duration=self.fmt.max_duration)

    def render(self, out: Path | None = None, log=print) -> tuple[Path, float, list[str]]:
        cut = self.plan()
        out = out or self.root / "out" / f"{self.root.name}.{self.fmt.output.format}"
        dur = render.realise(cut, out, self.fmt.output, self.work / "_mix.wav", log=log)
        return out, dur, list(cut.notes)
