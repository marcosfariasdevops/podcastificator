"""Speech-to-text with word timestamps.

A transcriber is anything with a `key` (a string that changes whenever its output would) and
`__call__(wav, prompt) -> list[Word]`. Tests can pass a fake.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from . import audio, tinymodels


@dataclass(frozen=True)
class Word:
    start: float
    end: float
    text: str        # as spoken, with leading space / punctuation from Whisper
    line: int        # Whisper segment index: used to break the edit doc into readable lines


class Transcriber(Protocol):
    key: str

    def __call__(self, wav: Path, prompt: str | None) -> list[Word]: ...


@lru_cache(maxsize=1)
def _model(name: str, compute_type: str):
    from faster_whisper import WhisperModel  # heavy import, only when needed
    return WhisperModel(name, device="cpu", compute_type=compute_type)


class Whisper:
    """faster-whisper on CPU."""

    def __init__(self, language: str, model: str, compute_type: str):
        self.language, self.model, self.compute_type = language, model, compute_type
        self.key = f"faster-whisper:{model}:{compute_type}:{language}"   # "auto": detected per clip

    def __call__(self, wav: Path, prompt: str | None) -> list[Word]:
        x = audio.load(wav, 16000)
        segments, _ = _model(self.model, self.compute_type).transcribe(
            x, language=None if self.language == "auto" else self.language, word_timestamps=True, initial_prompt=prompt,
            vad_filter=True, vad_parameters={"min_silence_duration_ms": 400},
        )
        return [Word(w.start, w.end, w.word, i) for i, s in enumerate(segments) for w in s.words]


def make_transcriber(language: str, model: str, compute_type: str) -> Transcriber:
    if model == "tinyasr":
        return TinyASR(language)
    return Whisper(language, model, compute_type)


@lru_cache(maxsize=1)
def _tiny_model(pack):
    from tinyasr import Model
    return Model(tinymodels.fetch(pack), vad=tinymodels.fetch(tinymodels.VAD), offline=True)


class TinyASR:
    """Experimental local recognizer. The binding has no vocabulary prompt."""

    def __init__(self, language: str):
        self.pack, self.language = tinymodels.resolve(language)
        self.key = f"tinyasr:0.2.0:{tinymodels.REVISION}:{self.pack}:{self.language}"

    def __call__(self, wav: Path, prompt: str | None) -> list[Word]:
        # The pinned binding's public file decoder needs PyAV, absent in Flatpak.
        # Use the same native file API with our own mono float32 PCM iterator.
        tinymodels.require_available()
        model = _tiny_model(self.pack)
        pcm = audio.load(wav, 16000)
        chunks = (pcm[i:i + 16000].tobytes() for i in range(0, len(pcm), 16000))
        languages = ["pt", "en"] if self.language == "auto" else [self.language]
        pieces = model._native.transcribe(chunks, languages)
        return [Word(start, end, text if join else " " + text, line)
                for line, (_, words) in enumerate(pieces)
                for text, start, end, join in words]
