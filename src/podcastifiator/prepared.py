"""Prepared clips: the enhanced WAV and word transcript of each raw clip, cached in work/.

Each clip's cache records what it was built from, so a changed raw file, speaker chain, vocabulary or
transcription model rebuilds just that clip on the next `prepare`, and `render` refuses stale ones.

    work/<label>.wav          enhanced mono float WAV
    work/<label>.words.json   {"enhance_key", "duration", "transcript_key", "words": [...],
                               "checks_key", "lufs", "snr", "raw_notes": [...]}

The quality checks that read one clip (raw clipping and dropouts, prepared loudness) are cached the same way,
so a `prepare` with nothing to redo does not decode every file again.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path

from . import audio, check
from .clips import Clip, file_sha
from .transcribe import Transcriber, Word


class StaleClip(RuntimeError):
    pass


@dataclass(frozen=True)
class PreparedClip:
    clip: Clip
    wav: Path
    duration: float          # seconds
    words: list[Word]
    lufs: float              # integrated loudness of the enhanced WAV
    raw_notes: list[str]     # problems heard in the raw recording (check.raw_notes)
    snr: float = check.SNR_CAP   # estimated speech-to-noise ratio of the enhanced WAV, dB (check.snr)


CHECKS = "2"   # bump when the cached checks change, so every clip measures again once


def _sha(*parts: str) -> str:
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()[:16]


class PreparedClips:
    def __init__(self, work: Path, chain_for, transcriber: Transcriber, vocabulary: str | None):
        """chain_for(speaker) -> ffmpeg filter chain; vocabulary biases transcription."""
        self.work, self.chain_for, self.transcriber, self.vocabulary = work, chain_for, transcriber, vocabulary

    def get(self, clip: Clip, *, build: bool, rebuild: bool = False, log=print) -> PreparedClip:
        """The prepared clip, (re)building whatever is stale when `build`; otherwise StaleClip if stale."""
        wav, meta_path = self.work / f"{clip.label}.wav", self.work / f"{clip.label}.words.json"
        ekey = _sha(file_sha(clip.src), *self.chain_for(clip.speaker), str(audio.SR))
        tkey = _sha(ekey, self.transcriber.key, self.vocabulary or "")
        meta = self._read(meta_path)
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
        ckey = _sha(ekey, CHECKS)
        if meta.get("checks_key") != ckey:
            if build:
                log(f"check      {clip.label}")
            meta |= {"checks_key": ckey, "lufs": float(audio.measure(wav)["input_i"]),
                     "snr": check.snr(audio.load(wav), audio.SR), "raw_notes": check.raw_notes([clip])}
            self._write(meta_path, meta)
        return PreparedClip(clip, wav, meta["duration"], [Word(**w) for w in meta["words"]], meta["lufs"],
                            meta["raw_notes"], meta["snr"])

    @staticmethod
    def _read(path: Path) -> dict:
        """The cache record, or {} when there is none or it is not one (rebuilt as stale)."""
        data = json.loads(path.read_text()) if path.exists() else {}
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _write(path: Path, data: dict) -> None:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=0))
        tmp.replace(path)
