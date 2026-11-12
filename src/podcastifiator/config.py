"""Show format: everything that differs between podcasts lives in a YAML file under formats/."""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

DEFAULTS: dict = {
    "language": "pt",
    "max_duration": None,
    "vocabulary": "",
    "clip_pattern": r"^(?P<order>\d+(?:\.\d+)*)_(?P<speaker>[^.]+)$",
    "speakers": {},
    "chains": {"voice": ["highpass=f=80", "afftdn=nf=-25:tn=1", "loudnorm=I=-18:TP=-2:LRA=7"]},
    "edit": {"gap": 0.35, "max_pause": 0.9, "pad": 0.06, "autocut_phrases": [], "edge_window": 8},
    "output": {
        "format": "mp3", "bitrate": "128k", "sample_rate": 44100, "channels": 1,
        "loudness": -16, "intro": None, "outro": None,
    },
    "transcription": {"model": "small", "compute_type": "int8"},
}

FORMATS_DIR = Path(__file__).resolve().parents[2] / "formats"


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


@dataclass
class Format:
    path: Path
    data: dict

    @property
    def name(self) -> str:
        return self.data["name"]

    @property
    def clip_re(self) -> re.Pattern:
        return re.compile(self.data["clip_pattern"])

    def chain_for(self, speaker: str) -> list[str]:
        spk = self.data["speakers"].get(speaker) or {}
        return self.data["chains"][spk.get("chain", "voice")]

    def resolve(self, rel: str | None) -> Path | None:
        return None if not rel else (self.path.parent / rel).resolve()

    def __getitem__(self, key):
        return self.data[key]


def load_format(name_or_path: str | Path) -> Format:
    p = Path(name_or_path)
    if not p.suffix:
        p = FORMATS_DIR / f"{name_or_path}.yaml"
    if not p.exists():
        known = ", ".join(f.stem for f in FORMATS_DIR.glob("*.yaml"))
        raise FileNotFoundError(f"format {name_or_path!r} not found (known: {known})")
    return Format(p.resolve(), _merge(DEFAULTS, yaml.safe_load(p.read_text())))
