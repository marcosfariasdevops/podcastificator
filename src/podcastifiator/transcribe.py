"""Speech-to-text with word timestamps (faster-whisper, runs on CPU)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path

from . import audio


@dataclass
class Word:
    start: float
    end: float
    text: str        # as spoken, with leading space / punctuation from Whisper
    line: int        # Whisper segment index: used to break the edit doc into readable lines


@lru_cache(maxsize=1)
def _model(name: str, compute_type: str):
    from faster_whisper import WhisperModel  # heavy import, only when needed
    return WhisperModel(name, device="cpu", compute_type=compute_type)


def transcribe(wav: Path, language: str, model: str, compute_type: str, prompt: str | None = None) -> list[Word]:
    x = audio.load(wav, 16000)
    segments, _ = _model(model, compute_type).transcribe(
        x, language=language, word_timestamps=True, initial_prompt=prompt,
        vad_filter=True, vad_parameters={"min_silence_duration_ms": 400},
    )
    return [Word(w.start, w.end, w.word, i) for i, s in enumerate(segments) for w in s.words]


def save(words: list[Word], path: Path) -> None:
    path.write_text(json.dumps([asdict(w) for w in words], ensure_ascii=False, indent=0))


def read(path: Path) -> list[Word]:
    return [Word(**w) for w in json.loads(path.read_text())]
