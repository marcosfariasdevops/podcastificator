"""Thin ffmpeg layer. All decoding/encoding goes through here."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from importlib.util import find_spec
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryFile

import numpy as np

from .config import OutputSettings
from . import jobs

if (sys.argv[1:2] != ["doctor"] and not (shutil.which("ffmpeg") and shutil.which("ffprobe"))
        and find_spec("static_ffmpeg") is not None):
    # no system ffmpeg (a checkout, CI): static-ffmpeg from the dev group downloads one. The Flatpak uses its runtime's.
    import static_ffmpeg
    static_ffmpeg.add_paths(weak=True)

SR = 44100  # internal working rate


def run(args: list[str], input: bytes | None = None) -> subprocess.CompletedProcess:
    p = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", *args], input=input, capture_output=True)
    if p.returncode:
        raise RuntimeError(f"ffmpeg failed: {' '.join(args)}\n{p.stderr.decode(errors='replace')}")
    return p


def duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
        capture_output=True, check=True,
    ).stdout
    return float(json.loads(out)["format"]["duration"])


@dataclass(frozen=True)
class Probe:
    codec: str | None                 # stream codec_name, e.g. "aac", "mp3", "opus"
    handler: str | None               # stream (else format) tag handler_name, e.g. "Core Media Audio"
    creation_time: datetime | None    # format (else stream) tag creation_time, timezone-aware (UTC if no tz)


def _tag(tags: dict | None, key: str) -> str | None:
    for k, v in (tags or {}).items():
        if k.lower() == key and isinstance(v, str) and v.strip():
            return v.strip()
    return None


def probe(path: Path) -> Probe:
    """Metadata clues of a file's first audio stream. Never raises for a file it cannot read."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
             "stream=codec_name:stream_tags:format_tags", "-of", "json", str(path)],
            capture_output=True, check=True,
        ).stdout
        data = json.loads(out)
        stream = data["streams"][0]
        fmt_tags = (data.get("format") or {}).get("tags")
    except (subprocess.CalledProcessError, KeyError, ValueError, IndexError, FileNotFoundError):
        return Probe(None, None, None)
    handler = _tag(stream.get("tags"), "handler_name") or _tag(fmt_tags, "handler_name")
    raw = _tag(fmt_tags, "creation_time") or _tag(stream.get("tags"), "creation_time")
    created = None
    if raw:
        try:
            created = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
        except ValueError:
            created = None
    return Probe(stream.get("codec_name"), handler, created)


def enhance(src: Path, dst: Path, chain: list[str], sr: int = SR) -> None:
    """Apply a filter chain and write mono float WAV."""
    run(["-y", "-i", str(src), "-af", ",".join(chain), "-ac", "1", "-ar", str(sr), "-c:a", "pcm_f32le", str(dst)])


def load(path: Path, sr: int = SR) -> np.ndarray:
    raw = run(["-i", str(path), "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"]).stdout
    return np.frombuffer(raw, np.float32).copy()


def mono_blocks(path: Path, sr: int, frames: int):
    """Yield bounded blocks of mono float samples, checking cancel between reads.
    Close the generator early to stop and reap FFmpeg. No shell or temporary audio files.
    """
    if sr <= 0 or frames <= 0:
        raise ValueError("Invalid audio block size.")
    jobs.checkpoint()
    args = ["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-i", str(path),
            "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"]
    with TemporaryFile() as errors:
        process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=errors)
        try:
            while block := process.stdout.read(frames * 4):
                jobs.checkpoint()
                if len(block) % 4:
                    raise RuntimeError("Incomplete decoded audio sample.")
                yield np.frombuffer(block, dtype="<f4")
            if process.wait():
                raise RuntimeError("FFmpeg could not decode audio.")
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
            process.stdout.close()


def decode(path: Path) -> tuple[np.ndarray, int]:
    """Samples at the file's own rate and channel count, shape (n, channels). For inspecting raw files."""
    info = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=sample_rate,channels",
         "-of", "json", str(path)], capture_output=True, check=True,
    ).stdout)["streams"][0]
    ch, sr = int(info["channels"]), int(info["sample_rate"])
    raw = run(["-i", str(path), "-f", "f32le", "-"]).stdout
    return np.frombuffer(raw, np.float32).reshape(-1, ch).copy(), sr


def tempo(x: np.ndarray, speed: float, sr: int = SR) -> np.ndarray:
    """x played `speed` times as fast at the same pitch (ffmpeg atempo)."""
    if speed == 1.0 or not x.size:
        return x
    raw = run(["-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "-", "-af", f"atempo={speed:.4f}", "-f", "f32le", "-"],
              input=x.astype(np.float32).tobytes()).stdout
    return np.frombuffer(raw, np.float32).copy()


def save_wav(x: np.ndarray, dst: Path, sr: int = SR) -> None:
    run(["-y", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "-", "-c:a", "pcm_f32le", str(dst)],
        input=x.astype(np.float32).tobytes())


TRUE_PEAK = -1.5  # dBTP the master aims for


def measure(path: Path, target: str = "I=-16:TP=-1.5:LRA=11") -> dict[str, str]:
    """loudnorm's first-pass measurement: input_i (LUFS), input_tp (dBTP), input_lra, ... as strings."""
    stats = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostdin", "-i", str(path), "-af", f"loudnorm={target}:print_format=json",
         "-f", "null", "-"], capture_output=True, text=True,
    ).stderr
    return json.loads(stats[stats.rindex("{"): stats.rindex("}") + 1])


def master(src: Path, dst: Path, out: OutputSettings) -> None:
    """Two-pass loudnorm to the target LUFS, then encode."""
    target = f"I={out.loudness}:TP={TRUE_PEAK}:LRA=11"
    m = measure(src, target)
    second = (f"loudnorm={target}:measured_I={m['input_i']}:measured_TP={m['input_tp']}"
              f":measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}"
              f":offset={m['target_offset']}:linear=true")
    run(["-y", "-i", str(src), "-af", second, "-ar", str(out.sample_rate), "-ac", str(out.channels),
         *out.codec_args, str(dst)])
