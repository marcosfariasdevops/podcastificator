"""Prepared clips: the enhanced WAV and word transcript of each raw clip, cached in work/.

Each clip's cache records what it was built from, so a changed raw file, speaker chain, vocabulary or
transcription model rebuilds just that clip on the next `prepare`, and `render` refuses stale ones.

    work/<label>.wav          enhanced mono float WAV
    work/<label>.words.json   {"enhance_key", "duration", "transcript_key", "words": [...]}
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path

from . import audio
from .clips import Clip
from .transcribe import Transcriber, Word


class StaleClip(RuntimeError):
    pass


@dataclass(frozen=True)
class PreparedClip:
    clip: Clip
    wav: Path
    duration: float          # seconds
    words: list[Word]


def _sha(*parts: str) -> str:
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()[:16]


def _file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()[:16]


class PreparedClips:
    def __init__(self, work: Path, chain_for, transcriber: Transcriber, vocabulary: str | None):
        """chain_for(speaker) -> ffmpeg filter chain; vocabulary biases transcription."""
        self.work, self.chain_for, self.transcriber, self.vocabulary = work, chain_for, transcriber, vocabulary

    def get(self, clip: Clip, *, build: bool, rebuild: bool = False, log=print) -> PreparedClip:
        """The prepared clip, (re)building whatever is stale when `build`; otherwise StaleClip if stale."""
        wav, meta_path = self.work / f"{clip.label}.wav", self.work / f"{clip.label}.words.json"
        ekey = _sha(_file_sha(clip.src), *self.chain_for(clip.speaker), str(audio.SR))
        tkey = _sha(ekey, self.transcriber.key, self.vocabulary or "")
        meta = self._read(meta_path, wav, ekey, tkey, clip, log)
        need_enhance = rebuild or not wav.exists() or meta.get("enhance_key") != ekey
        need_transcribe = need_enhance or meta.get("transcript_key") != tkey

        if (need_enhance or need_transcribe) and not build:
            what = "audio" if need_enhance else "transcript"
            raise StaleClip(f"clip {clip.label}: {what} is out of date with its inputs; run `prepare` first")
        if need_enhance:
            log(f"enhance    {clip.src.name}")
            self.work.mkdir(parents=True, exist_ok=True)
            audio.enhance(clip.src, wav, self.chain_for(clip.speaker))
            meta = {"enhance_key": ekey, "duration": audio.duration(wav)}
            self._write(meta_path, meta)  # a crash before transcription still records the WAV
        if need_transcribe:
            log(f"transcribe {clip.label}")
            meta |= {"transcript_key": tkey, "words": [asdict(w) for w in self.transcriber(wav, self.vocabulary)]}
            self._write(meta_path, meta)
        return PreparedClip(clip, wav, meta["duration"], [Word(**w) for w in meta["words"]])

    def _read(self, path: Path, wav: Path, ekey: str, tkey: str, clip: Clip, log) -> dict:
        if not path.exists():
            return {}
        data = json.loads(path.read_text())
        if isinstance(data, list) and wav.exists():
            # Cache written before keys were recorded: adopt it as built from the current inputs.
            log(f"adopting existing cache for {clip.label}")
            data = {"enhance_key": ekey, "duration": audio.duration(wav), "transcript_key": tkey, "words": data}
            self._write(path, data)
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _write(path: Path, data: dict) -> None:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=0))
        tmp.replace(path)
