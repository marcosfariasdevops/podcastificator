"""App-wide settings: one JSON file in the XDG config folder, beside formats/ and ai.yaml.

Every key has a default, so a missing or partial file reads as the defaults. An environment variable named in ENV
wins over the saved value. save() checks a change the way formats are checked: an unknown key or a bad value raises
ValueError with a message, and nothing is written. The Settings page reads and writes the file through
GET/PUT /api/settings (webui).

The answer to "use the local AI?" (localai.first_run) used to live in its own marker file, local-ai; load() moves it
into the file the first time it runs.

ai_on turns the AI features off as a whole (and webui stops the app's own ollama serve); ai_features switches single
ones off (AI_FEATURES), whatever the provider.

The AI provider and its API keys stay in ai.yaml (aiprovider), which is readable only by the user.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from . import i18n, prompts, whispermodels
from .config_lock import locked

CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "podcastificator"
FILE = CONFIG / "settings.json"
OLD_MARKER = CONFIG / "local-ai"   # before settings.json: "yes" or "no"

DEFAULTS: dict = {
    "episodes": None,     # the episodes folder; None: default_episodes()
    "appearance": None,   # "system" (None), "light" or "dark": the colour scheme of the window and the pages
    "notifications": True,   # notify (in the app window) when a job ends while the window is in the background
    "local_ai": None,     # the first run's answer to "use the local AI?": "yes", "no", or None (not asked yet)
    "ollama": None,       # the Ollama instance: None (the app's own), "system" (127.0.0.1:11434) or a http(s) URL
    "ollama_model": None,  # the Ollama model the AI features ask; None: contentorder.MODEL
    "ollama_pulled": None,  # {instance: [name:tag]}: what this app pulled into each instance, the only models Settings removes
    "ai_on": True,          # the AI features as a whole; off also stops the app's own ollama serve
    "ai_features": None,    # {feature: False} for each AI feature switched off (AI_FEATURES); None: all on
    "ai_after_prepare": False,  # prepare also looks for retakes and production talk; off: it takes minutes on a CPU
    "ai_prompts": None,     # {feature: instruction} for each AI feature whose instruction was changed (prompts.DEFAULTS)
    "whisper_model": None,  # the Whisper model the New project form starts from; None: small
    "language_ui": None,    # the interface language: "system" (None), "en" or "pt-BR" (i18n)
    "language": None,       # the spoken language (Whisper code) the New project form starts from, or "auto"; None: pt
}
ENV = {"episodes": "PODCASTIFICATOR_EPISODES", "ollama": "PODCASTIFICATOR_OLLAMA", "ollama_model": "PODCASTIFICATOR_LLM"}
SYSTEM_OLLAMA = "http://127.0.0.1:11434"
PRIVATE = ("ollama_pulled",)   # bookkeeping the app keeps itself: PUT /api/settings refuses it
FOLDER_NAME = "Podcastificator"


def _folder(v) -> str | None:
    if v is None:
        return None
    if not isinstance(v, str) or not v.strip():
        raise i18n.Invalid("err.episodes_path")
    p = Path(v.strip()).expanduser()
    if not p.is_absolute():
        raise i18n.Invalid("err.episodes_abs", value=repr(v))
    return str(p)


def _answer(v) -> str | None:
    if v not in (None, "yes", "no"):
        raise i18n.Invalid("err.local_ai", value=repr(v))
    return v


def _instance(v) -> str | None:
    """None or "own": the app's own Ollama (stored as None); "system"; or a http(s) URL without a trailing slash."""
    if v in (None, "", "own"):
        return None
    if v == "system":
        return v
    bad = i18n.Invalid("err.ollama", value=repr(v))
    if not isinstance(v, str) or re.search(r"\s", v.strip()):
        raise bad
    try:
        u = urlsplit(v.strip())
        host, port = u.hostname, u.port
    except ValueError:
        raise bad from None
    if u.scheme not in ("http", "https") or not host or u.username is not None or u.password is not None \
            or u.path not in ("", "/") or u.query or u.fragment:
        raise bad
    return f"{u.scheme}://{u.netloc}"


def _ollama_model(v) -> str | None:
    if v is None or v == "":
        return None
    if not isinstance(v, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/:@-]*", v.strip()):
        raise i18n.Invalid("err.ollama_model", value=repr(v))
    return v.strip()


def tag(name: str) -> str:
    """name as Ollama lists it: name:tag, with :latest when no tag was given."""
    return name if ":" in name else f"{name}:latest"


def _pulled(v) -> dict | None:
    """{instance: [name:tag, ...]}: the models this app pulled into each instance ("own:<models folder>", "system" or the URL)."""
    if v is None or v == {}:
        return None
    if not isinstance(v, dict) or not all(isinstance(k, str) and k and isinstance(n, list)
                                          and all(isinstance(x, str) and x for x in n) for k, n in v.items()):
        raise i18n.Invalid("err.ollama_pulled")
    out = {k: sorted({tag(x) for x in n}) for k, n in v.items() if n}
    return out or None


def _model(v) -> str | None:
    if v is not None and v not in whispermodels.MODELS:
        raise i18n.Invalid("err.whisper_model", value=repr(v), choices=", ".join(whispermodels.MODELS))
    return v


def _language(v) -> str | None:
    """A Whisper language code (pt, en, haw...), "auto" to detect it, or None for the default."""
    if v is None:
        return None
    if not isinstance(v, str) or v.strip().lower() not in whispermodels.LANGUAGES | {whispermodels.AUTO}:
        raise i18n.Invalid("err.language", value=repr(v))
    return v.strip().lower()


def _flag(key: str):
    def check(v) -> bool | None:
        if v is not None and not isinstance(v, bool):
            raise i18n.Invalid("err.flag", setting=key, value=repr(v))
        return v
    return check


AI_FEATURES = {"order": "Order check", "retakes": "Retakes and production talk", "fitcuts": "Cuts to fit the length",
               "eptext": "Episode text", "names": "Proper names", "review": "Transcript corrections",
               "topics": "Split by topic", "fillers": "Filler words by context"}


def _features(v) -> dict | None:
    """{feature: bool} for some or all of AI_FEATURES; what is not named stays on. Stored as the ones switched off."""
    if v is None:
        return None
    if not isinstance(v, dict) or not all(isinstance(x, bool) for x in v.values()):
        raise i18n.Invalid("err.ai_features_obj")
    if unknown := sorted(set(v) - set(AI_FEATURES)):
        raise i18n.Invalid("err.ai_features_unknown", value=repr(unknown[0]), choices=", ".join(AI_FEATURES))
    return {k: False for k in AI_FEATURES if v.get(k) is False} or None


def _prompts(v) -> dict | None:
    """{feature: instruction}, replacing all the saved ones; one that is null or the same as the default is not
    stored, so a better default reaches the user."""
    if v is None:
        return None
    if not isinstance(v, dict):
        raise i18n.Invalid("err.ai_prompts_obj")
    v = {k: x for k, x in v.items() if x is not None or k not in prompts.DEFAULTS}
    for k, x in v.items():
        if why := prompts.problem(k, x):
            raise i18n.Invalid(f"err.ai_prompts_{why}", feature=k,
                               choices=", ".join(prompts.DEFAULTS), max=prompts.MAX_LENGTH)
    return {k: x.strip() for k, x in v.items() if x.strip() != prompts.DEFAULTS[k]} or None


def ai_prompt(feature: str) -> str:
    """The instruction of an AI feature: the one saved in Settings, else the default."""
    v = load()["ai_prompts"]
    x = v.get(feature) if isinstance(v, dict) else None   # a hand-edited value that save() would refuse is the default
    return x if x is not None and prompts.problem(feature, x) is None else prompts.DEFAULTS[feature]


def instruction_record(feature: str, snapshot: dict | None = None):
    if feature not in prompts.DEFAULTS:
        raise i18n.Invalid("err.ai_prompts_unknown", feature=feature, choices=", ".join(prompts.DEFAULTS), max=prompts.MAX_LENGTH)
    custom = (load() if snapshot is None else snapshot)["ai_prompts"]
    value = custom.get(feature) if isinstance(custom, dict) else None
    effective = value if prompts.problem(feature, value) is None else prompts.DEFAULTS[feature]
    return {"feature": feature, "instruction": effective, "default": prompts.DEFAULTS[feature],
            "custom": value is not None and prompts.problem(feature, value) is None,
            "revision": hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()}


def save_instruction(feature: str, data: dict) -> dict:
    """Compare and update one instruction without overwriting other features."""
    if not isinstance(data, dict) or "instruction" not in data:
        raise ValueError("Expected instruction.")

    def mutate(snapshot):
        record = instruction_record(feature, snapshot)
        if data.get("revision") != record["revision"]:
            raise i18n.Invalid("err.instruction_conflict")
        custom = snapshot["ai_prompts"]
        if custom is not None and not isinstance(custom, dict):
            raise i18n.Invalid("err.ai_prompts_obj")
        changed = dict(custom or {})
        changed[feature] = data["instruction"]
        return {"ai_prompts": changed}

    saved = update(mutate)
    return instruction_record(feature, saved)


APPEARANCES = ("system", "light", "dark")


def _appearance(v) -> str | None:
    if v not in (None, *APPEARANCES):
        raise i18n.Invalid("err.appearance", value=repr(v), choices=", ".join(APPEARANCES))
    return None if v == "system" else v   # system is the default, so it is not stored


def _ui_language(v) -> str | None:
    if v not in (None, *i18n.CHOICES):
        raise i18n.Invalid("err.language_ui", value=repr(v), choices=", ".join(i18n.CHOICES))
    return None if v == "system" else v   # system is the default, so it is not stored


CHECKS = {"episodes": _folder, "local_ai": _answer, "appearance": _appearance, "language_ui": _ui_language, "notifications": _flag("notifications"),
          "ai_on": _flag("ai_on"), "ai_features": _features, "ai_after_prepare": _flag("ai_after_prepare"), "ai_prompts": _prompts,
          "ollama": _instance, "ollama_model": _ollama_model, "ollama_pulled": _pulled, "whisper_model": _model,
          "language": _language}


def ai_enabled(feature: str | None = None) -> bool:
    """False when the AI is off as a whole or, with a feature of AI_FEATURES, when that one is. The switches are about
    the feature, so they hold for every provider (Ollama, Claude, OpenAI, OpenCode)."""
    data = load()
    return data["ai_on"] is not False and (feature is None or (data["ai_features"] or {}).get(feature) is not False)


def ai_refusal_error(feature: str) -> i18n.Failed | None:
    """The error that says why the AI feature may not run (it or the whole AI is off in Settings), None when it may."""
    if not ai_enabled():
        return i18n.Failed("err.ai_off_settings")
    if not ai_enabled(feature):
        return i18n.Failed(f"err.ai_feature_off.{feature}")
    return None


def appearance() -> str:
    """The colour scheme chosen: "system" (the default), "light" or "dark"."""
    v = load()["appearance"]
    return v if v in APPEARANCES else "system"   # a hand-edited value of another type is the default


def _read() -> dict:
    try:
        try:
            text = FILE.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            text = FILE.read_text()  # legacy locale-encoded settings
        data = json.loads(text)
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if k in DEFAULTS} if isinstance(data, dict) else {}


def _lock_path() -> Path:
    return FILE.with_name(FILE.name + ".lock")


def _write(data: dict) -> None:
    FILE.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=FILE.parent, prefix=".settings-", delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write((json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
        except BaseException:
            stream.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        tmp.replace(FILE)   # a reader never sees half a file
    finally:
        tmp.unlink(missing_ok=True)


def _load_locked() -> dict:
    data = _read()
    if OLD_MARKER.is_file():
        if data.get("local_ai") is None and (old := OLD_MARKER.read_text().strip()) in ("yes", "no"):
            data["local_ai"] = old
            _write(data)
        OLD_MARKER.unlink(missing_ok=True)
    return {**DEFAULTS, **data}


def load() -> dict:
    """The saved settings over DEFAULTS. Only a legacy marker migration needs a writer lock."""
    if OLD_MARKER.is_file():
        with locked(_lock_path()):
            return _load_locked()
    return {**DEFAULTS, **_read()}


def get(key: str):
    """One setting: its environment variable when set, else the saved value, else the default."""
    if (var := ENV.get(key)) and os.environ.get(var):
        return os.environ[var]
    return load()[key]


COMMAND_LINE = "cli"   # what fixed a folder given as an argument; the pages and errors word it in the language in use


def overridden(key: str) -> str | None:
    """The environment variable that sets key now, if one does."""
    var = ENV.get(key)
    return var if var and os.environ.get(var) else None


def check(change: dict) -> dict:
    """change with every value normalised; ValueError for an unknown key or a bad value."""
    if not isinstance(change, dict):
        raise i18n.Invalid("err.settings_obj")
    unknown = sorted(set(change) - set(DEFAULTS))
    if unknown:
        raise i18n.Invalid("err.unknown_setting", value=repr(unknown[0]), choices=", ".join(DEFAULTS))
    return {k: CHECKS[k](v) for k, v in change.items()}


def update(mutator) -> dict:
    """Run a read-modify-write transaction shared with save() and the legacy migration."""
    with locked(_lock_path()):
        current = _load_locked()
        change = check(mutator(current))
        data = {k: v for k, v in {**current, **change}.items() if v is not None and v != DEFAULTS[k]}
        _write(data)
        return {**DEFAULTS, **data}


def save(change: dict) -> dict:
    """Merge a checked change; null resets the default. The read and write share one lock."""
    change = check(change)
    return update(lambda _: change)


def music_dir() -> Path:
    """The user's Music folder (XDG_MUSIC_DIR from user-dirs.dirs, which the Flatpak also sees), else ~/Music."""
    if d := os.environ.get("XDG_MUSIC_DIR"):
        return Path(d)
    home = Path.home()
    for base in (os.environ.get("XDG_CONFIG_HOME"), os.environ.get("HOST_XDG_CONFIG_HOME"), home / ".config"):
        try:
            text = (Path(base) / "user-dirs.dirs").read_text() if base else ""
        except OSError:
            continue
        if m := re.search(r'^XDG_MUSIC_DIR="(.+)"\s*$', text, re.M):
            p = Path(m[1].replace("$HOME", str(home)))
            if p != home:   # "$HOME/" means the folder is turned off
                return p
    return home / "Music"


def default_episodes() -> Path:
    """Where episodes go when nothing is chosen: ./episodes in a checkout, else Music/Podcastificator. In the
    Flatpak the app may write only there (--filesystem=xdg-music/Podcastificator:create) and in folders the user
    picks through the portal."""
    here = Path.cwd() / "episodes"
    return here if here.is_dir() and not os.environ.get("FLATPAK_ID") else music_dir() / FOLDER_NAME


def episodes() -> Path:
    """The episodes folder in use: PODCASTIFICATOR_EPISODES, else the saved one, else default_episodes()."""
    v = get("episodes")
    return Path(v).expanduser() if v else default_episodes()
