"""Thin ffmpeg layer. All decoding/encoding goes through here."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np
import static_ffmpeg

static_ffmpeg.add_paths(weak=True)  # use system ffmpeg if present, else the bundled static build

SR = 44100  # internal working rate


def run(args: list[str]) -> subprocess.CompletedProcess:
    p = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", *args], capture_output=True)
    if p.returncode:
        raise RuntimeError(f"ffmpeg failed: {' '.join(args)}\n{p.stderr.decode(errors='replace')}")
    return p


def duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
        capture_output=True, check=True,
    ).stdout
    return float(json.loads(out)["format"]["duration"])


def enhance(src: Path, dst: Path, chain: list[str], sr: int = SR) -> None:
    """Apply a filter chain and write mono float WAV."""
    run(["-y", "-i", str(src), "-af", ",".join(chain), "-ac", "1", "-ar", str(sr), "-c:a", "pcm_f32le", str(dst)])


def load(path: Path, sr: int = SR) -> np.ndarray:
    raw = run(["-i", str(path), "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"]).stdout
    return np.frombuffer(raw, np.float32).copy()


def save_wav(x: np.ndarray, dst: Path, sr: int = SR) -> None:
    p = subprocess.run(
        ["ffmpeg", "-hide_banner", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "1",
         "-i", "-", "-c:a", "pcm_f32le", str(dst)],
        input=x.astype(np.float32).tobytes(), capture_output=True,
    )
    if p.returncode:
        raise RuntimeError(p.stderr.decode(errors="replace"))


def master(src: Path, dst: Path, out: dict) -> None:
    """Two-pass loudnorm to the target LUFS, then encode."""
    target = f"I={out['loudness']}:TP=-1.5:LRA=11"
    stats = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostdin", "-i", str(src), "-af", f"loudnorm={target}:print_format=json",
         "-f", "null", "-"], capture_output=True, text=True,
    ).stderr
    m = json.loads(stats[stats.rindex("{"): stats.rindex("}") + 1])
    second = (f"loudnorm={target}:measured_I={m['input_i']}:measured_TP={m['input_tp']}"
              f":measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}"
              f":offset={m['target_offset']}:linear=true")
    codec = {"mp3": ["-c:a", "libmp3lame", "-b:a", out["bitrate"]],
             "m4a": ["-c:a", "aac", "-b:a", out["bitrate"]],
             "wav": ["-c:a", "pcm_s16le"]}[out["format"]]
    run(["-y", "-i", str(src), "-af", second, "-ar", str(out["sample_rate"]), "-ac", str(out["channels"]),
         *codec, str(dst)])
