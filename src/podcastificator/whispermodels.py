"""The Whisper models: what Settings offers, which ones are downloaded and how much space they take.

faster-whisper downloads a model the first time it is used, from the Hugging Face hub into the hub's cache
(HF_HUB_CACHE, else HF_HOME/hub, else $XDG_CACHE_HOME/huggingface/hub; in the Flatpak that is under the app's own
cache folder). remove() deletes a model's folder there, so the next prepare downloads it again.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from . import i18n

# name: (download size in MB, how it runs on a CPU). The sizes are the faster-whisper repositories' (float16).
MODELS: dict[str, tuple[int, str]] = {
    "tiny": (75, "fastest, rough on names and accents"),
    "base": (145, "fast, fair"),
    "small": (484, "moderate, good for clear speech"),
    "medium": (1500, "slow, careful"),
    "large-v3": (3100, "very slow on a CPU, the most accurate"),
}
REPO = "Systran/faster-whisper-"
AUTO = "auto"   # the language setting that lets Whisper detect it
# The language codes Whisper knows.
LANGUAGES = frozenset("""en zh de es ru ko fr ja pt tr pl ca nl ar sv it id hi fi vi he uk el ms cs ro da hu ta no th ur hr
bg lt la mi ml cy sk te fa lv bn sr az sl kn et mk br eu is hy ne mn bs kk sq sw gl mr pa si km sn yo so af oc ka be tg sd gu
yue am yi lo uz fo ht ps tk nn mt sa lb my bo tl mg as tt haw ln ha ba jw su""".split())


def cache_dir() -> Path:
    """The Hugging Face hub cache faster-whisper downloads into."""
    if d := os.environ.get("HF_HUB_CACHE") or os.environ.get("HUGGINGFACE_HUB_CACHE"):
        return Path(d)
    if d := os.environ.get("HF_HOME"):
        return Path(d) / "hub"
    base = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(base) / "huggingface" / "hub"


def folder(name: str) -> Path:
    """Where model `name` is cached. ValueError for a name that is not one of MODELS."""
    for known in MODELS:   # the path is built from our own list's string, never from the request's
        if known == name:
            return cache_dir() / ("models--" + (REPO + known).replace("/", "--"))
    raise i18n.Invalid("err.no_whisper_model", value=repr(name), choices=", ".join(MODELS))


def _size(path: Path) -> int:
    total = 0
    for f in path.rglob("*"):
        try:
            if f.is_file() and not f.is_symlink():
                total += f.stat().st_size
        except FileNotFoundError:   # a download renamed or removed it meanwhile
            pass
    return total


def downloaded(name: str) -> int | None:
    """Bytes the model takes on disk, or None when it is not (completely) downloaded."""
    d = folder(name)
    if not any(d.glob("snapshots/*/model.bin")):
        return None
    return _size(d)


def status() -> dict:
    """Every model with its size, speed note and, when downloaded, its bytes on disk."""
    return {"cache": str(cache_dir()),
            "models": [{"name": n, "mb": mb, "speed": i18n.t(f"whisper.speed.{n}"), "bytes": downloaded(n)} for n, (mb, _) in MODELS.items()]}


def remove(name: str) -> int:
    """Delete the downloaded model; returns the bytes freed (0 when it was not there)."""
    d = folder(name)
    freed = _size(d) if d.is_dir() else 0
    if d.exists():
        shutil.rmtree(d)   # an OSError says what stayed
    from . import transcribe
    transcribe._model.cache_clear()   # a model loaded in memory would otherwise keep serving
    return freed
