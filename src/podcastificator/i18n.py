"""The interface language: English and Brazilian Portuguese, one JSON catalogue per language (i18n/<lang>.json).

A catalogue maps a key to a string with {placeholders}; a key that has plural forms is written key.one and key.other.
The pages are served with the catalogue of the language in use in them (inject), whose static text is written as
{{key}} in the HTML and filled in on the server, so the first paint is already translated; the page's script reads
the rest through t(key, vars) and tn(key, n, vars).

The language in use is the Settings choice (language_ui: en or pt-BR). On "system" it is LANGUAGE/LANG of the process
in the app window (the window's own environment), and the browser's language (its Accept-Language header, which
is navigator.language) in a plain browser. A request sets it with use(); everything that runs on its thread (server
errors, the status the page polls) is then worded in it.

Server errors that reach the page are Coded: they carry a catalogue key and its values, so the API answers with
a stable machine-readable "code" next to the translated "error". str(error) stays the English text.
"""

from __future__ import annotations

import contextvars
import html
import json
import os
import re
from functools import cache
from pathlib import Path

DIR = Path(__file__).with_name("i18n")
LANGS = ("en", "pt-BR")
DEFAULT = "en"
CHOICES = ("system",) + LANGS
_current: contextvars.ContextVar[str | None] = contextvars.ContextVar("language", default=None)


@cache
def catalogue(lang: str) -> dict[str, str]:
    """The strings of lang; English fills in what another language lacks (a test keeps that from happening)."""
    base = json.loads((DIR / f"{DEFAULT}.json").read_text(encoding="utf-8"))
    if lang == DEFAULT:
        return base
    return {**base, **json.loads((DIR / f"{lang}.json").read_text(encoding="utf-8"))}


def normalize(tag: str | None) -> str | None:
    """en or pt-BR for a language tag (pt, pt_BR.UTF-8, pt-PT, en-US...); None when it is neither."""
    base = re.split(r"[-_.@]", (tag or "").strip().lower())[0]
    return {"pt": "pt-BR", "en": "en"}.get(base)


def from_env(env=None) -> str:
    """The language of LANGUAGE (a colon list), LC_ALL, LC_MESSAGES, LANG: the first one that is set and not C or POSIX."""
    env = os.environ if env is None else env
    for var in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        for tag in (env.get(var) or "").split(":"):
            if tag and tag not in ("C", "POSIX") and not tag.startswith(("C.", "POSIX.")) and (lang := normalize(tag)):
                return lang   # an entry with no catalogue (fr) hands over to the next one, as gettext does
    return DEFAULT


def from_header(header: str | None) -> str | None:
    """The first language of an Accept-Language header that has a catalogue (by q, then order); None when none has."""
    ranked = []
    for i, part in enumerate((header or "").split(",")):
        tag, _, q = part.strip().partition(";q=")
        try:
            weight = float(q) if q else 1.0
        except ValueError:
            weight = 0.0
        if tag and weight > 0 and (lang := normalize(tag)):
            ranked.append((-weight, i, lang))
    return min(ranked)[2] if ranked else None


def choose(chosen: str | None, header: str | None = None, window: bool = False, env=None) -> str:
    """The language in use: the Settings choice, else (system) the window's environment or the browser's header."""
    if chosen in LANGS:
        return chosen
    if not window and (lang := from_header(header)):
        return lang
    return from_env(env)


def use(header: str | None = None) -> str:
    """Set the language of the current request (and the thread it runs on) from Settings and its Accept-Language."""
    from . import notices, settings   # late: settings does not need this module until it checks a value
    lang = choose(settings.get("language_ui"), header, window=notices.BUS.attached)
    _current.set(lang)
    return lang


def current() -> str:
    """The language of the current request, else the one Settings and the environment give."""
    return _current.get() or choose(_setting(), None, window=True)


def _setting() -> str | None:
    from . import settings
    return settings.get("language_ui")


def t(key: str, lang: str | None = None, **values) -> str:
    """The string of key in lang (the current language by default), its {placeholders} filled from values."""
    text = catalogue(lang or current()).get(key)
    if text is None:
        text = catalogue(DEFAULT)[key]
    return text.format(**values) if values else text


def message(error: BaseException, lang: str | None = None) -> str:
    """What a user reads for an error: Coded ones in lang, any other as its own text."""
    return error.message(lang) if isinstance(error, Coded) else str(error)


class Coded:
    """Mixin for an error the user reads: a catalogue key and its values; str() is the English text."""

    def __init__(self, key: str, **values) -> None:
        self.key, self.values = key, values
        super().__init__(t(key, DEFAULT, **values))

    def message(self, lang: str | None = None) -> str:
        return t(self.key, lang, **self.values)


class Invalid(Coded, ValueError):
    """A bad request or value (400)."""


class Failed(Coded, RuntimeError):
    """A thing that did not work (an unreachable Ollama, a job that cannot start)."""


class Missing(Coded, LookupError):
    """Something that is not there (404)."""


class Note(str):
    """A message of the engine (a check note, a warning, a log line) that is its English text and also a catalogue
    key with its values, so the pages can word it in the language in use (localize). Everything that reads it as a
    string, the CLI, edit.md, score.json, the tests, sees the English."""

    key: str
    values: dict

    def __new__(cls, key: str, **values):
        self = super().__new__(cls, t(key, DEFAULT, **values))
        self.key, self.values = key, values
        return self

    def message(self, lang: str | None = None) -> str:
        return t(self.key, lang, **{k: v.message(lang) if isinstance(v, Note) else v for k, v in self.values.items()})

    def __reduce__(self):   # copy and pickle rebuild it from its key
        return (Note, (self.key,), None) if not self.values else (_rebuild, (self.key, self.values))

    def with_values(self, **values) -> "Note":
        return Note(self.key, **{**self.values, **values})


def _rebuild(key: str, values: dict) -> Note:
    return Note(key, **values)


NOTE_PREFIXES = ("note.", "warn.", "log.", "sort.")


@cache
def _patterns() -> list[tuple[str, re.Pattern]]:
    """Each engine key with the regular expression its English text makes ({name} matches anything; a name that
    comes twice must match the same text), the most specific (most fixed text) first."""
    english = catalogue(DEFAULT)
    out = []
    for key, text in english.items():
        if not key.startswith(NOTE_PREFIXES) or len(re.sub(r"\{\w+\}", "", text).strip()) < 3:
            continue
        seen, parts = set(), []
        for piece in re.split(r"(\{\w+\})", text):
            if m := re.fullmatch(r"\{(\w+)\}", piece):
                parts.append(f"(?P={m[1]})" if m[1] in seen else f"(?P<{m[1]}>.+?)")
                seen.add(m[1])
            else:
                parts.append(re.escape(piece))
        out.append((len(text) - 2 * len(re.findall(r"\{\w+\}", text)), key, re.compile("".join(parts), re.S)))
    return [(key, rx) for _, key, rx in sorted(out, key=lambda x: -x[0])]


def recognize(text: str) -> str:
    """text as a Note when it is the English of an engine key (what a cache, score.json or the auto-order record
    kept from an earlier run), else as it is."""
    if isinstance(text, Note) or not isinstance(text, str):
        return text
    for key, rx in _patterns():
        if m := rx.fullmatch(text):
            return Note(key, **{k: recognize(v) for k, v in m.groupdict().items()})
    return text


LISTS = ("notes", "warnings", "log")   # the lists of engine messages in an API answer


def localize(obj, lang: str | None = None):
    """obj for the page: each list of engine messages (notes, warnings, log) worded in lang, with a sibling
    <name>Codes list of their keys (null for a text that is no engine key)."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in LISTS and isinstance(v, list) and all(isinstance(x, str) for x in v):
                notes = [recognize(x) for x in v]
                out[k] = [x.message(lang) if isinstance(x, Note) else x for x in notes]
                out[k + "Codes"] = [x.key if isinstance(x, Note) else None for x in notes]
            else:
                out[k] = localize(v, lang)
        return out
    if isinstance(obj, list):
        return [localize(x, lang) for x in obj]
    return obj


def error_body(error: BaseException) -> dict:
    """The JSON of an API error: the message in the current language, and for a Coded one its stable code and values."""
    body = {"error": message(error)}
    if isinstance(error, Coded):
        body |= {"code": error.key, "values": error.values}
    return body


_PLACEHOLDER = re.compile(r"\{\{([A-Za-z][\w.]*)\}\}")
HELPERS = """const t = (k, v) => { const s = I18N[k] ?? k; return v ? s.replace(/\\{(\\w+)\\}/g, (m, n) => n in v ? v[n] : m) : s; };
const tn = (k, n, v) => { const f = k + "." + (n === 0 ? "other" : new Intl.PluralRules(LANG).select(n)); return t(f in I18N ? f : k + ".other", { n, ...v }); };"""


def inject(page: bytes, lang: str | None = None) -> bytes:
    """page in lang: lang= on <html>, the catalogue and the t() helpers as the first script, and each {{key}} of
    the static text filled in (escaped for HTML), all before the first paint."""
    lang = lang or current()
    strings = catalogue(lang)
    text = _PLACEHOLDER.sub(lambda m: html.escape(strings[m[1]]), page.decode("utf-8"))
    data = json.dumps(strings, ensure_ascii=False).replace("</", "<\\/")
    script = f'<script>const LANG = {json.dumps(lang)}, I18N = {data};\n{HELPERS}</script>'
    text = text.replace('<html lang="pt-BR"', f'<html lang="{lang}"', 1).replace('<meta charset="utf-8">', f'<meta charset="utf-8">\n{script}', 1)
    return text.encode("utf-8")
