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

    def __reduce__(self):   # why: an exception is copied by calling its class with str(self), which is no key
        return _coded, (type(self), self.key, self.values)

    def message(self, lang: str | None = None) -> str:
        return t(self.key, lang, **self.values)


def _coded(cls, key: str, values: dict) -> Coded:
    return cls(key, **values)


class Invalid(Coded, ValueError):
    """A bad request or value (400)."""


class Failed(Coded, RuntimeError):
    """A thing that did not work (an unreachable Ollama, a job that cannot start)."""


class Missing(Coded, LookupError):
    """Something that is not there (404)."""


class Reason(str):
    """The English reason the AI is not available (a contentorder or aiprovider text): worded by
    aiprovider.reason_text when a Note that holds it is worded."""


NUMBERS = {"secs", "min", "max", "lu", "snr", "value", "limit", "tol", "speedup", "saved", "over", "list", "lufs", "target"}
_DECIMAL = re.compile(r"(?<![\w.:])(\d+)\.(\d+)(?=$|[\s,;)×])|(?<=×)(\d+)\.(\d+)")


def _word(name: str, v, lang: str | None):
    """A value of a Note in lang: a Note inside is worded, a reason is worded, a list is joined, and the numbers a
    pt-BR text shows get the decimal comma (only the values named in NUMBERS: a clip id such as 004.1 stays)."""
    if isinstance(v, Note):
        return v.message(lang)
    if isinstance(v, Coded):
        return v.message(lang)
    if isinstance(v, Reason):
        from . import aiprovider   # late: aiprovider imports this module
        return aiprovider.reason_text(str(v), lang)
    if isinstance(v, (list, tuple)):
        return ", ".join(str(_word(name, x, lang)) for x in v)
    if isinstance(v, str) and name in NUMBERS and (lang or current()) == "pt-BR":
        return _DECIMAL.sub(lambda m: f"{m[1] or m[3]},{m[2] or m[4]}", v)
    return v


class Note(str):
    """A message of the engine (a check note, a warning, a log line) that is its English text and also a catalogue
    key with its values, so the pages can word it in the language in use (localize). Everything that reads it as a
    string, the CLI, edit.md, score.json, the tests, sees the English. A value may be a Note, a Reason or a list."""

    key: str
    values: dict

    def __new__(cls, key: str, **values):
        self = super().__new__(cls, t(key, DEFAULT, **{k: _word(k, v, DEFAULT) for k, v in values.items()}))
        self.key, self.values = key, values
        return self

    def message(self, lang: str | None = None) -> str:
        return t(self.key, lang, **{k: _word(k, v, lang) for k, v in self.values.items()})

    def __reduce__(self):   # copy and pickle rebuild it from its key
        return (Note, (self.key,), None) if not self.values else (_rebuild, (self.key, self.values))

    def with_values(self, **values) -> "Note":
        return Note(self.key, **{**self.values, **values})


def _rebuild(key: str, values: dict) -> Note:
    return Note(key, **values)


NOTE_PREFIXES = ("note.", "warn.", "log.", "sort.")
NESTED = {"where", "label", "method", "reason", "times"}   # the values that hold engine text of their own


def _tokens(template: str) -> list[tuple[str, str]]:
    return [("ph", p[1:-1]) if re.fullmatch(r"\{\w+\}", p) else ("lit", p) for p in re.split(r"(\{\w+\})", template) if p]


@cache
def _patterns() -> list[tuple[str, list[tuple[str, str]]]]:
    """Each engine key with its English text as tokens (("lit", text) and ("ph", name)), the most specific (most
    fixed text) first."""
    english = catalogue(DEFAULT)
    out = []
    for key, text in english.items():
        if not key.startswith(NOTE_PREFIXES) or len(re.sub(r"\{\w+\}", "", text).strip()) < 3:
            continue
        out.append((len(re.sub(r"\{\w+\}", "", text)), key, _tokens(text)))
    return [(key, tokens) for _, key, tokens in sorted(out, key=lambda x: -x[0])]


def _match(tokens, text: str) -> dict | None:
    """The values of the placeholders if text is the template of tokens, else None. Each placeholder takes at least
    one character, up to the next fixed text where it first appears; one pass over the text, no backtracking."""
    end = len(text)
    if tokens[-1][0] == "lit":
        if not text.endswith(tokens[-1][1]):
            return None
        end -= len(tokens[-1][1])
        tokens = tokens[:-1]
    pos, vals = 0, {}
    for k, (kind, v) in enumerate(tokens):
        if kind == "lit":
            if not text.startswith(v, pos) or pos + len(v) > end:
                return None
            pos += len(v)
            continue
        if k + 1 < len(tokens):
            j = text.find(tokens[k + 1][1], pos + 1, end)
            if j < 0:
                return None
            value, pos = text[pos:j], j
        else:
            if end - pos < 1:
                return None
            value, pos = text[pos:end], end
        if vals.setdefault(v, value) != value:
            return None
    return vals if pos == end else None


def _nested(name: str, value: str):
    if name == "reason":
        return Reason(value)
    if name == "where":   # places, joined by ", ": some are words ("gap after 002_Guest"), most are not
        parts = [recognize(p) for p in value.split(", ")]
        return parts if any(isinstance(p, Note) for p in parts) else value
    return recognize(value)


def recognize(text: str) -> str:
    """text as a Note when it is, whole, the English of an engine key (what a cache, score.json or the auto-order
    record kept from an earlier run), else as it is. Only the values that hold engine text (NESTED) are looked into,
    so a file name or a transcript word is never worded."""
    if isinstance(text, Note) or not isinstance(text, str):
        return text
    for key, tokens in _patterns():
        if (vals := _match(tokens, text)) is not None:
            return Note(key, **{k: _nested(k, v) if k in NESTED else v for k, v in vals.items()})
    return text


LISTS = ("notes", "warnings", "log")   # the lists of engine messages in an API answer


def _metric(m: dict, lang: str | None) -> dict:
    """A score metric with its label and measured value in lang. score.json and the CLI keep the English of score.py,
    matched here against this metric's own texts only: "{secs} s" is too loose to be tried on any note."""
    prefix = f"score.{m.get('key')}."
    english = catalogue(DEFAULT)
    if prefix + "label" not in english:
        return m
    shown = m.get("shown")
    for key in (prefix + "shown", prefix + "ok"):
        if key in english and isinstance(shown, str) and (vals := _match(_tokens(english[key]), shown)) is not None:
            shown = t(key, lang, **{k: _word(k, v, lang) for k, v in vals.items()})
            break
    return {**m, "label": t(prefix + "label", lang), "shown": shown}


def localize(obj, lang: str | None = None):
    """obj for the page: each list of engine messages (notes, warnings, log) worded in lang, with a sibling
    <name>Codes list of their keys (null for a text that is no engine key). A score's grade and metrics are worded
    too."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in LISTS and isinstance(v, list) and all(isinstance(x, str) for x in v):
                notes = [recognize(x) for x in v]
                out[k] = [x.message(lang) if isinstance(x, Note) else x for x in notes]
                out[k + "Codes"] = [x.key if isinstance(x, Note) else None for x in notes]
            else:
                out[k] = localize(v, lang)
        if isinstance(obj.get("metrics"), list):   # a score (score.rate, score.json)
            out["metrics"] = [_metric(m, lang) for m in obj["metrics"]]
            if (key := f"score.grade.{obj.get('grade')}") in catalogue(DEFAULT):
                out["grade"] = t(key, lang)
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
HELPERS = """const nf = (x, d = 1) => new Intl.NumberFormat(LANG, { minimumFractionDigits: d, maximumFractionDigits: d }).format(x);   // a number in the language in use
const t = (k, v) => { const s = I18N[k] ?? k; return v ? s.replace(/\\{(\\w+)\\}/g, (m, n) => n in v ? v[n] : m) : s; };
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
