"""Speech-to-text with word timestamps.

A transcriber is anything with a `key` (a string that changes whenever its output would) and
`__call__(wav, prompt) -> list[Word]`. `Whisper` is the real one; tests pass a fake.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from . import audio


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
