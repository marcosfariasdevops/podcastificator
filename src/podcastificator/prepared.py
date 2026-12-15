"""Prepared clips: the enhanced WAV and word transcript of each raw clip, cached in work/.

Each clip's cache records what it was built from, so a changed raw file, speaker chain, vocabulary or
transcription model rebuilds just that clip on the next `prepare`, and `render` refuses stale ones. A clip keeps
one cache per enhance key, so going back to an earlier speaker chain reuses what was built with it. With
allow_stale (the web page), a stale clip falls back to its newest cache of the same raw file, marked stale.

    work/<enhance_key>/<label>.wav          enhanced mono float WAV, named by label as notes name a clip by its stem
    work/<enhance_key>/<label>.words.json   {"enhance_key", "src_sha", "duration", "transcript_key", "words": [...],
                                             "checks_key", "lufs", "snr", "raw_notes": [...]}

The quality checks that read one clip (raw clipping and dropouts, prepared loudness) are cached the same way,
so a `prepare` with nothing to redo does not decode every file again.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path

from . import audio, check, i18n
from .clips import Clip, file_sha
from .transcribe import Transcriber, Word


class StaleClip(i18n.Failed):
    """A clip needs `prepare` first (a 409 in the web UI)."""


@dataclass(frozen=True)
class PreparedClip:
    clip: Clip
    wav: Path
    duration: float          # seconds
    words: list[Word]
    lufs: float              # integrated loudness of the enhanced WAV
    raw_notes: list[str]     # problems heard in the raw recording (check.raw_notes)
    snr: float = check.SNR_CAP   # estimated speech-to-noise ratio of the enhanced WAV, dB (check.snr)
    stale: bool = False          # an older cache of this raw file, given in place of a current one (allow_stale)


CHECKS = "3"   # bump when the cached checks change, so every clip measures again once


def _sha(*parts: str) -> str:
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()[:16]


class PreparedClips:
    def __init__(self, work: Path, chain_for, transcriber: Transcriber, vocabulary: str | None,
                 allow_stale: bool = False):
        """chain_for(speaker, measure) -> ffmpeg filter chain, calling measure() -> raw clip properties only when
        the chain has conditional steps; vocabulary biases transcription."""
        self.work, self.chain_for, self.transcriber, self.vocabulary = work, chain_for, transcriber, vocabulary
        self.allow_stale = allow_stale

    def get(self, clip: Clip, *, build: bool, rebuild: bool = False, log=print) -> PreparedClip:
        """The prepared clip, (re)building whatever is stale when `build`; otherwise StaleClip if stale."""
        src = file_sha(clip.src)
        props = {}
        chain = self.chain_for(clip.speaker, lambda: props.update(self._measure(clip, src)) or props)
        ekey = _sha(src, *chain, str(audio.SR))
        tkey = _sha(ekey, self.transcriber.key, self.vocabulary or "")
        self._migrate(clip.label, ekey, src)
        wav, meta_path = self._paths(clip.label, ekey)
        meta = self._read(meta_path)
        need_enhance = rebuild or not wav.exists() or meta.get("enhance_key") != ekey
        need_transcribe = need_enhance or meta.get("transcript_key") != tkey
        stale = False

        if (need_enhance or need_transcribe) and not build:
            if not (self.allow_stale and (old := self._latest(clip.label, src))):
                raise StaleClip("err.stale_clip." + ("audio" if need_enhance else "transcript"), label=clip.label)
            (wav, meta_path, meta), stale, need_enhance, need_transcribe = old, True, False, False
        if need_enhance:
            log(i18n.Note("log.enhance", name=clip.src.name))
            if props:
                log(i18n.Note("log.raw_snr", snr=f"{props['snr']:.0f}", clipped=props["clipped"],
                              chain=", ".join(f.split("=")[0] for f in chain)))
            wav.parent.mkdir(parents=True, exist_ok=True)
            audio.enhance(clip.src, wav, chain)
            meta = {"enhance_key": ekey, "src_sha": src, "duration": audio.duration(wav)}
            self._write(meta_path, meta)  # a crash before transcription still records the WAV
        if need_transcribe:
            log(i18n.Note("log.transcribe", label=clip.label))
            meta |= {"transcript_key": tkey, "words": [asdict(w) for w in self.transcriber(wav, self.vocabulary)]}
            self._write(meta_path, meta)
        ckey = _sha(meta["enhance_key"], CHECKS)
        if meta.get("checks_key") != ckey:
            if build:
                log(i18n.Note("log.check_clip", label=clip.label))
            meta |= {"checks_key": ckey, "lufs": float(audio.measure(wav)["input_i"]),
                     "snr": check.snr(audio.load(wav), audio.SR), "raw_notes": check.raw_notes([clip])}
            self._write(meta_path, meta)
        return PreparedClip(clip, wav, meta["duration"], [Word(**w) for w in meta["words"]], meta["lufs"],
                            meta["raw_notes"], meta["snr"], stale)

    def _measure(self, clip: Clip, src: str) -> dict:
        """Raw clip properties a chain step's `when` tests (config.MEASURES), cached by raw file hash."""
        path = self.work / "raw" / f"{src}.json"
        if (props := self._read(path)).get("checks") == CHECKS:
            return props
        x, sr = audio.decode(clip.src)
        props = {"checks": CHECKS, "snr": check.snr(x, sr), "clipped": len(check.clipped(x, sr))}
        path.parent.mkdir(parents=True, exist_ok=True)
        self._write(path, props)
        return props

    def _paths(self, label: str, ekey: str) -> tuple[Path, Path]:
        return self.work / ekey / f"{label}.wav", self.work / ekey / f"{label}.words.json"

    def _latest(self, label: str, src: str) -> tuple[Path, Path, dict] | None:
        """The newest complete cache of this raw file under any enhance key, or None."""
        found = []
        for ekey in {p.parent.name for p in self.work.glob(f"*/{label}.words.json")}:
            wav, meta_path = self._paths(label, ekey)
            meta = self._read(meta_path)
            if meta.get("enhance_key") == ekey and meta.get("src_sha") == src and "words" in meta and wav.exists():
                found.append((meta_path.stat().st_mtime, (wav, meta_path, meta)))
        return max(found, key=lambda f: f[0])[1] if found else None

    def _migrate(self, label: str, ekey: str, src: str) -> None:
        """Move a cache from before enhance keys were in file names to its keyed name. Only a current one can be
        tied to its raw file, so an outdated one is kept for `prepare` to return to but is no stale fallback."""
        old_meta = self.work / f"{label}.words.json"
        if not old_meta.exists():
            return
        meta, old_wav = self._read(old_meta), self.work / f"{label}.wav"
        if k := meta.get("enhance_key"):
            if k == ekey:
                meta["src_sha"] = src
            wav, meta_path = self._paths(label, k)
            wav.parent.mkdir(exist_ok=True)
            if old_wav.exists():
                old_wav.replace(wav)
            self._write(meta_path, meta)
        old_meta.unlink(missing_ok=True)   # a page poll may migrate it at the same time as a prepare job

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
