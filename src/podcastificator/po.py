"""gettext for the app window's own strings (menu, About, toasts, the quit questions): the msgids are English, the
translations are in po/<lang>.po (pt_BR.po), which is read here at run time. No msgfmt or compiled .mo is needed,
so the same files work from a checkout and inside the Flatpak (the package carries po/ as data); a msgid without a
translation is shown in English. The pages and server errors use the JSON catalogues of i18n.py instead.
"""

from __future__ import annotations

import ast
from functools import cache
from pathlib import Path

from . import i18n, settings

DIR = Path(__file__).with_name("po")


def parse(text: str) -> dict[str, str]:
    """msgid -> msgstr of a .po file (quoted strings may continue on the next lines; fuzzy and empty ones are left out)."""
    out: dict[str, str] = {}
    cur = {"id": "", "str": "", "fuzzy": False}
    field, fuzzy = "", False

    def flush() -> None:
        if cur["id"] and cur["str"] and not cur["fuzzy"]:
            out[cur["id"]] = cur["str"]

    for line in text.splitlines():
        line = line.strip()
        if line.startswith("#,") and "fuzzy" in line:
            fuzzy = True
        elif line.startswith("msgid "):
            flush()
            cur.update({"id": ast.literal_eval(line[6:]), "str": "", "fuzzy": fuzzy})
            field, fuzzy = "id", False
        elif line.startswith("msgstr "):
            cur["str"], field = ast.literal_eval(line[7:]), "str"
        elif line.startswith('"') and field:
            cur[field] += ast.literal_eval(line)
    flush()
    return out


@cache
def translations(lang: str) -> dict[str, str]:
    """The translations of lang (pt-BR reads po/pt_BR.po); empty for English."""
    f = DIR / f"{lang.replace('-', '_')}.po"
    return parse(f.read_text(encoding="utf-8")) if f.is_file() else {}


def window_language() -> str:
    """The language of the app window: the Settings choice, else LANGUAGE/LANG of its own environment."""
    return i18n.choose(settings.get("language_ui"), window=True)


def gettext(msgid: str, lang: str | None = None) -> str:
    return translations(lang or window_language()).get(msgid, msgid)


def msgids(source: str) -> set[str]:
    """The strings a source file wraps in _(...): what po/*.po must translate (a test keeps them in step)."""
    return {n.args[0].value for n in ast.walk(ast.parse(source))
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "_" and n.args
            and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str)}
