"""Show format: everything that differs between podcasts lives in a YAML file under formats/.

A format is merged over DEFAULTS and checked when it loads, so a misspelled key or a bad value fails
before any audio is touched.
"""

from __future__ import annotations

import copy
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import prompts
from .config_lock import locked

DEFAULTS: dict = {
    "name": None,  # falls back to the file name
    "language": "pt",
    "max_duration": None,
    "vocabulary": "",
    "clip_pattern": r"^(?P<order>\d+(?:\.\d+)*)_(?P<speaker>[^.]+)$",
    "speakers": {},
    "speaker_rules": [],
    "chains": {"voice": ["highpass=f=80", "afftdn=nf=-25:tn=1", "loudnorm=I=-18:TP=-2:LRA=7"]},
    "edit": {"gap": 0.35, "max_pause": 0.9, "pad": 0.06, "autocut_phrases": None, "edge_window": 8, "auto_fix": True,
             "max_speedup": 1.0},
    "output": {
        "format": "mp3", "bitrate": "128k", "sample_rate": 44100, "channels": 1,
        "loudness": -16, "intro": None, "outro": None,
    },
    "transcription": {"model": "small", "compute_type": "int8"},
    "check": {"silence_db": -50, "silence_min": 1.5, "loudness_tolerance": 1.0, "clip_spread": 3.0,
              "lra_max": 10, "snr_min": 20,
              "fillers": None},
    "ai": {"prompts": {}},   # {feature: instruction} of this show, over the ones in Settings (prompts.DEFAULTS)
}
# None for edit.autocut_phrases and check.fillers: the format's language picks them (LANGUAGES).

# Per language: the hesitation words check counts when kept, and the spoken production talk autocut marks when it
# opens or closes a clip (regexes over the lowercased text with punctuation and apostrophes removed). The phrase
# lists are deliberately small: "ready?" right after another question, and "are we recording?" style questions
# that open a clip, which ordinary speech seldom starts with. Verb and object talk ("I'm going to start the
# audio") is left to a format's own list, since a built-in one cuts real speech a show never meant to lose.
LANGUAGES: dict[str, dict[str, list[str]]] = {
    "pt": {
        "fillers": ["hã", "ãh", "ã", "hum", "humm", "hmm", "eh", "ah", "uh", "éé", "ééé"],
        "autocut_phrases": [
            r"(?<=\? )(?<!\bpronto\? )pronto(?=\?)|^((oi|ol[aá]|al[oô]|ok|gente) ){0,2}(t[aá] gravando|t[aá] me ouvindo)(?=\?)",
        ],
    },
    "en": {
        "fillers": ["um", "umm", "uh", "uhh", "er", "erm", "hmm", "hm", "ah", "eh"],
        "autocut_phrases": [
            r"(?<=\? )(?<!\bready\? )ready(?=\?)|^((ok|okay|hi|hello|hey|so) ){0,2}(are we recording|is it recording|is this recording|can you hear me)(?=\?)",
        ],
    },
}


def language_defaults(language: str | None, key: str) -> list[str]:
    """What a format of this language gets for `key` ("fillers" or "autocut_phrases") when it does not set it. A
    regional code (pt-BR) counts as its language. For a language without a list, and for "auto" (Whisper detects it
    per clip, so the format has no one language), the fillers are only the sounds every list shares (hmm, eh,
    ah, uh): a word of one list can be a real word in another ("um" is Portuguese for "a"), and there are no
    phrases, since a wrong language's phrases could cut real speech."""
    known = LANGUAGES.get(str(language or "").lower().split("-")[0].split("_")[0])
    if known:
        return list(known[key])
    if key == "fillers":
        lists = [v[key] for v in LANGUAGES.values()]
        return [w for w in lists[0] if all(w in other for other in lists)]
    return []


def defaults() -> dict:
    """DEFAULTS with the app-wide transcription settings (Settings → Transcription) over them: what the New project
    form starts from. A format already made is not affected: load_format reads DEFAULTS, so changing the setting
    never makes an existing episode outdated."""
    from . import settings   # settings.json lives beside the formats; imported here to keep config's import light
    saved, d = settings.load(), copy.deepcopy(DEFAULTS)
    for key, check in (("language", settings.CHECKS["language"]), ("whisper_model", settings.CHECKS["whisper_model"])):
        try:
            v = check(saved[key])   # a hand-edited file may hold what save() would refuse
        except ValueError:
            continue
        if v and key == "language":
            d["language"] = v
        elif v:
            d["transcription"]["model"] = v
    return d


FREE_FORM = {"speakers", "chains", "ai.prompts"}  # user-named keys inside these maps (_build checks the prompts')

# ffmpeg encoder arguments per output format.
CODECS = {
    "mp3": lambda o: ["-c:a", "libmp3lame", "-b:a", o.bitrate],
    "m4a": lambda o: ["-c:a", "aac", "-b:a", o.bitrate],
    "wav": lambda o: ["-c:a", "pcm_s16le"],
}

# The formats shipped in the package, copied to FORMATS_DIR the first time it is used.
BUNDLED_FORMATS = Path(__file__).with_name("formats")
# The user's formats, where the web UI writes new ones: $PODCASTIFICATOR_FORMATS, or the XDG config dir.
FORMATS_DIR = Path(os.environ.get("PODCASTIFICATOR_FORMATS")
                   or Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "podcastificator" / "formats")


def formats_dir() -> Path:
    """FORMATS_DIR, created with a copy of the bundled formats when it does not exist yet."""
    if not FORMATS_DIR.exists():
        # Two first-run CLIs must not race while seeding the directory.
        with locked(FORMATS_DIR.parent / ("." + FORMATS_DIR.name + ".seed.lock")):
            if not FORMATS_DIR.exists():
                # Seed out of sight and publish the completed directory atomically.
                # A caller that sees FORMATS_DIR now knows every starter exists.
                with tempfile.TemporaryDirectory(dir=FORMATS_DIR.parent, prefix=".formats-seed-") as tmp:
                    staged = Path(tmp) / "formats"
                    shutil.copytree(BUNDLED_FORMATS, staged)
                    os.rename(staged, FORMATS_DIR)
    return FORMATS_DIR


def formats_write_lock():
    """Serialize format creation and edits, including the web editor's duplicate-name checks."""
    return locked(formats_dir() / ".formats.lock")


def publish_format(path: Path, text: str, *, replace: bool) -> None:
    """Publish complete UTF-8 YAML; callers hold formats_write_lock()."""
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".format-", delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(text.encode("utf-8"))
        except BaseException:
            stream.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        if replace:
            os.replace(tmp, path)
        elif os.name == "nt":
            os.rename(tmp, path)  # never replaces an existing destination on Windows
        else:
            os.link(tmp, path)  # exclusive creation without a partially visible file
    finally:
        tmp.unlink(missing_ok=True)


def decode_yaml(raw: bytes) -> str:
    """New YAML uses UTF-8. Preserve readable files written by older locale-based clients."""
    import locale
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode(locale.getpreferredencoding(False))



class FormatError(ValueError):
    pass


@dataclass(frozen=True)
class EditSettings:
    gap: float               # silence between clips (s)
    max_pause: float         # longer pauses inside a clip are shortened to this
    pad: float               # breathing room around every cut (s)
    autocut_phrases: tuple[str, ...]
    edge_window: float       # suggested cuts only within this many seconds of a clip edge
    auto_fix: bool = True    # render moves cut edges to quiet moments and shortens hidden pauses (fix.py)
    max_speedup: float = 1.0 # speed to fit, when turned on, plays clips up to this many times as fast (1: never)


@dataclass(frozen=True)
class OutputSettings:
    format: str
    bitrate: str
    sample_rate: int
    channels: int
    loudness: float          # LUFS
    intro: Path | None
    outro: Path | None

    @property
    def codec_args(self) -> list[str]:
        return CODECS[self.format](self)


@dataclass(frozen=True)
class TranscriptionSettings:
    model: str
    compute_type: str


@dataclass(frozen=True)
class CheckSettings:
    silence_db: float          # quieter than this (dBFS, 50 ms windows) counts as silence
    silence_min: float         # silences at least this long in the episode are flagged (s)
    loudness_tolerance: float  # episode may miss output.loudness by this many LU
    clip_spread: float         # a prepared clip this many LU off the median clip is flagged
    lra_max: float             # episode loudness range above this (LU) is flagged
    snr_min: float             # a prepared clip whose speech stands less than this (dB) above its noise is flagged
    fillers: tuple[str, ...]   # hesitation words ("hã", "hum") counted when kept in the episode


@dataclass(frozen=True)
class SpeakerRule:
    speaker: str
    codec: str | None = None
    handler: str | None = None
    default: bool = False


MEASURES = ("snr", "clipped")   # raw clip properties a chain step's `when` can test (see prepared.measure)
_WHEN = re.compile(r"^\s*(\w+)\s*(?:(<=|>=|<|>)\s*(-?\d+(?:\.\d+)?))?\s*$")
_OPS = {"<": float.__lt__, "<=": float.__le__, ">": float.__gt__, ">=": float.__ge__}


@dataclass(frozen=True)
class Step:
    """A chain filter applied only when the raw clip's `prop op value` holds; a bare `when: prop` means prop > 0."""
    filter: str
    prop: str
    op: str
    value: float

    def holds(self, props: dict[str, float]) -> bool:
        return _OPS[self.op](float(props[self.prop]), self.value)


def _step(s, where: str) -> str | Step:
    if isinstance(s, str) and s.strip():
        return s
    if not isinstance(s, dict) or set(s) != {"filter", "when"} or not isinstance(s["filter"], str):
        raise FormatError(f"{where}: a step is a filter string or {{filter: ..., when: ...}}, got {s!r}")
    m = _WHEN.match(str(s["when"]))
    if not m or m[1] not in MEASURES:
        raise FormatError(f"{where}: when {s['when']!r} must be a property ({', '.join(MEASURES)}), "
                          "optionally compared to a number, e.g. 'snr < 35'")
    return Step(s["filter"], m[1], m[2] or ">", float(m[3] or 0))


@dataclass(frozen=True)
class Format:
    path: Path
    name: str
    language: str
    max_duration: float | None
    vocabulary: str
    clip_re: re.Pattern
    chains: dict[str, list[str | Step]]
    speakers: dict[str, str]  # speaker -> chain name
    edit: EditSettings
    output: OutputSettings
    transcription: TranscriptionSettings
    check: CheckSettings
    speaker_rules: tuple[SpeakerRule, ...] = ()
    prompts: dict[str, str] = field(default_factory=dict)   # AI feature -> this show's instruction (prompts.py)

    def guess_speaker(self, p) -> str | None:
        """Speaker of the first speaker_rules entry that matches probe `p` (.codec, .handler), else None."""
        for r in self.speaker_rules:
            if r.default:
                return r.speaker
            if r.codec is not None and (p.codec is None or p.codec.lower() != r.codec.lower()):
                continue
            if r.handler is not None and (p.handler is None or r.handler.lower() not in p.handler.lower()):
                continue
            return r.speaker
        return None

    def chain_for(self, speaker: str, measure=None) -> list[str]:
        """The speaker's ffmpeg filters. Steps with a `when` are kept only if it holds on measure() -> raw clip
        properties, called only for a chain that has such steps."""
        steps = self.chains[self.speakers.get(speaker, "voice")]
        if all(isinstance(s, str) for s in steps):
            return list(steps)
        props = measure()
        return [s if isinstance(s, str) else s.filter for s in steps if isinstance(s, str) or s.holds(props)]


def _merge(base: dict, over: dict, where: str) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if k not in base and where.rstrip(".") not in FREE_FORM:
            raise FormatError(f"unknown key {where}{k!s} (known: {', '.join(base)})")
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v, f"{where}{k}.")
        else:
            out[k] = v
    return out


def _speaker_rules(raw) -> tuple[SpeakerRule, ...]:
    if not isinstance(raw, list):
        raise FormatError("speaker_rules must be a list")
    rules = []
    for i, item in enumerate(raw):
        w = f"speaker_rules[{i}]: "
        if not isinstance(item, dict):
            raise FormatError(w + "must be a mapping")
        for k in item:
            if k not in ("codec", "handler", "speaker", "default"):
                raise FormatError(w + f"unknown key {k!r}")
        for k, v in item.items():
            if not isinstance(v, str) or not v.strip():
                raise FormatError(w + f"{k} must be a non-empty string")
        if "default" in item:
            if len(item) > 1:
                raise FormatError(w + "default must stand alone")
            if i != len(raw) - 1:
                raise FormatError(w + "default must be the last rule")
            rules.append(SpeakerRule(item["default"], default=True))
            continue
        if "speaker" not in item:
            raise FormatError(w + "needs a speaker")
        if "codec" not in item and "handler" not in item:
            raise FormatError(w + "needs codec or handler")
        rules.append(SpeakerRule(item["speaker"], item.get("codec"), item.get("handler")))
    return tuple(rules)


def _build(path: Path, d: dict) -> Format:
    try:
        clip_re = re.compile(d["clip_pattern"])
    except re.error as e:
        raise FormatError(f"clip_pattern is not a valid regex: {e}") from None
    if not {"order", "speaker"} <= set(clip_re.groupindex):
        raise FormatError("clip_pattern needs named groups (?P<order>...) and (?P<speaker>...)")

    speakers = {}
    for spk, cfg in (d["speakers"] or {}).items():
        chain = (cfg or {}).get("chain", "voice")
        if chain not in d["chains"]:
            raise FormatError(f"speakers.{spk}.chain: no chain named {chain!r} (chains: {', '.join(d['chains'])})")
        speakers[spk] = chain
    if "voice" not in d["chains"]:
        raise FormatError("chains needs a 'voice' chain (used for speakers not listed under speakers)")
    chains = {}
    for name, steps in d["chains"].items():
        if not isinstance(steps, list) or not steps:
            raise FormatError(f"chains.{name} must be a list of filters")
        chains[name] = [_step(s, f"chains.{name}[{i}]") for i, s in enumerate(steps)]

    o = d["output"]
    if o["format"] not in CODECS:
        raise FormatError(f"output.format {o['format']!r} not supported (use {', '.join(CODECS)})")
    resolve = lambda rel: (path.parent / rel).resolve() if rel else None  # noqa: E731
    output = OutputSettings(o["format"], str(o["bitrate"]), int(o["sample_rate"]), int(o["channels"]),
                            float(o["loudness"]), resolve(o["intro"]), resolve(o["outro"]))
    for which, p in (("intro", output.intro), ("outro", output.outro)):
        if p and not p.exists():
            raise FormatError(f"output.{which}: {p} does not exist")

    e = d["edit"]
    for k in ("gap", "max_pause", "pad", "edge_window"):
        if not isinstance(e[k], (int, float)) or e[k] < 0:
            raise FormatError(f"edit.{k} must be a number >= 0, got {e[k]!r}")
    phrases = e["autocut_phrases"]
    if phrases is None:
        phrases = language_defaults(d["language"], "autocut_phrases")
    if not isinstance(phrases, list):
        raise FormatError(f"edit.autocut_phrases must be a list of regexes, got {phrases!r}")
    for pat in phrases:
        try:
            re.compile(pat)
        except re.error as err:
            raise FormatError(f"edit.autocut_phrases: {pat!r} is not a valid regex: {err}") from None
    if not isinstance(e["auto_fix"], bool):
        raise FormatError(f"edit.auto_fix must be true or false, got {e['auto_fix']!r}")
    if not isinstance(e["max_speedup"], (int, float)) or not 1 <= e["max_speedup"] <= 2:
        raise FormatError(f"edit.max_speedup must be a number from 1 (off) to 2, got {e['max_speedup']!r}")
    edit = EditSettings(float(e["gap"]), float(e["max_pause"]), float(e["pad"]),
                        tuple(phrases), float(e["edge_window"]), e["auto_fix"], float(e["max_speedup"]))

    c = d["check"]
    nums = ("silence_db", "silence_min", "loudness_tolerance", "clip_spread", "lra_max", "snr_min")
    for k in nums:
        if not isinstance(c[k], (int, float)):
            raise FormatError(f"check.{k} must be a number, got {c[k]!r}")
    if c["silence_db"] >= 0:
        raise FormatError(f"check.silence_db must be below 0 dBFS, got {c['silence_db']!r}")
    for k in ("silence_min", "loudness_tolerance", "clip_spread", "lra_max"):
        if c[k] <= 0:
            raise FormatError(f"check.{k} must be > 0, got {c[k]!r}")
    fillers = c["fillers"] if c["fillers"] is not None else language_defaults(d["language"], "fillers")
    if not isinstance(fillers, list) or not all(isinstance(f, str) and f.strip() for f in fillers):
        raise FormatError(f"check.fillers must be a list of words, got {fillers!r}")
    check = CheckSettings(*(float(c[k]) for k in nums), tuple(f.strip() for f in fillers))

    if not isinstance(d["ai"] or {}, dict):
        raise FormatError("ai must be a mapping, with the instructions under prompts")
    own = (d["ai"] or {}).get("prompts") or {}
    if not isinstance(own, dict):
        raise FormatError("ai.prompts must map an AI feature to its instruction")
    for k, v in own.items():
        if why := prompts.problem(k, v):
            raise FormatError(f"ai.prompts.{k}: " + {
                "unknown": f"unknown AI feature (known: {', '.join(prompts.DEFAULTS)})",
                "empty": "must be a text; leave the key out to use the one in Settings",
                "long": f"longer than {prompts.MAX_LENGTH} characters"}[why])

    if d["transcription"]["model"] == "tinyasr":
        from . import tinymodels
        tinymodels.resolve(d["language"])
    return Format(
        path=path, name=d["name"] or path.stem, language=d["language"], max_duration=d["max_duration"],
        vocabulary=d["vocabulary"] or "", clip_re=clip_re, chains=chains, speakers=speakers,
        edit=edit, output=output,
        transcription=TranscriptionSettings(d["transcription"]["model"], d["transcription"]["compute_type"]),
        check=check, speaker_rules=_speaker_rules(d["speaker_rules"]),
        prompts={k: v.strip() for k, v in own.items()},
    )


def safe_join(root: str | Path, name: str, suffix: str = "") -> Path:
    """root/<name><suffix>, normalised. ValueError if the result is not strictly inside root, so a name taken from a
    request or a file cannot reach a path outside it."""
    base = os.path.join(os.path.realpath(root), "")
    full = os.path.realpath(os.path.join(base, name + suffix))
    if not full.startswith(base):
        raise ValueError(f"{name!r} is not inside {root}")
    return Path(full)


def load_format(name_or_path: str | Path) -> Format:
    p = Path(name_or_path)
    if not p.suffix:
        try:
            p = safe_join(formats_dir(), str(name_or_path), ".yaml")
        except ValueError:
            raise FileNotFoundError(f"format {name_or_path!r} not found") from None
    if not p.exists():
        known = ", ".join(f.stem for f in formats_dir().glob("*.yaml"))
        raise FileNotFoundError(f"format {name_or_path!r} not found (known: {known})")
    try:
        return _build(p.resolve(), _merge(DEFAULTS, yaml.safe_load(decode_yaml(p.read_bytes())), ""))
    except FormatError as e:
        raise FormatError(f"format {p.name}: {e}") from None
