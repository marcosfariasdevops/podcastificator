"""The interface in English and Brazilian Portuguese: the catalogues agree, the pages use only keys that exist and
leave no English text outside the catalogue, and the page is served in the language chosen."""
import html as htmllib
import json
import re
import urllib.request
from pathlib import Path

import pytest
from test_workspace import web, ws_base  # noqa: F401  (fixture)

from podcastificator import i18n, settings, webui

SRC = Path(__file__).resolve().parent.parent / "src/podcastificator"
PAGES = {"projects": SRC / "projects.html", "editor": SRC / "webui.html"}
PLACEHOLDER = re.compile(r"\{(\w+)\}")


def raw(lang):
    return json.loads((i18n.DIR / f"{lang}.json").read_text(encoding="utf-8"))


def test_every_key_is_in_both_catalogues_and_nothing_is_empty():
    en, pt = raw("en"), raw("pt-BR")
    assert sorted(set(en) - set(pt)) == [] and sorted(set(pt) - set(en)) == []
    assert [k for k, v in {**en, **pt}.items() if not isinstance(v, str) or not v.strip()] == []


def test_the_placeholders_are_the_same_in_every_language():
    en, pt = raw("en"), raw("pt-BR")
    differ = {k: (PLACEHOLDER.findall(en[k]), PLACEHOLDER.findall(pt[k])) for k in en
              if sorted(PLACEHOLDER.findall(en[k])) != sorted(PLACEHOLDER.findall(pt[k]))}
    assert differ == {}


def test_a_string_has_no_stray_braces():
    """A brace that is not a {name} would break str.format on the server and the helper in the page."""
    bad = [k for k, v in raw("en").items() if PLACEHOLDER.sub("", v).count("{") or PLACEHOLDER.sub("", v).count("}")]
    assert bad == []


def plural_bases():
    """The keys the pages ask for with tn(): each needs a .one and an .other form, and the number in the .other."""
    return {k for page in PAGES.values() for k in re.findall(r"""\btn\(\s*["'`]([A-Za-z][\w.]*)["'`]""", page.read_text(encoding="utf-8"))}


def test_plural_forms_come_in_pairs_with_the_number():
    en, pt = raw("en"), raw("pt-BR")
    assert plural_bases()
    for base in plural_bases():
        for catalogue in (en, pt):
            assert f"{base}.one" in catalogue and f"{base}.other" in catalogue, base
        assert "{n}" in en[f"{base}.other"], base


def used_keys():
    """Every key the pages and the server ask for by a literal name."""
    keys = set()
    for page in PAGES.values():
        text = page.read_text(encoding="utf-8")
        keys |= set(re.findall(r"\{\{([A-Za-z][\w.]*)\}\}", text))
        keys |= set(re.findall(r"""\bt[hn]?\(\s*["'`]([A-Za-z][\w.]*\w)["'`]\s*[,)]""", text)) - plural_bases()
    for src in SRC.glob("*.py"):
        text = src.read_text(encoding="utf-8")
        keys |= set(re.findall(r"""\b(?:Invalid|Failed|Missing|Coded|t|i18n\.t)\(\s*["'](err\.[\w.]+|status\.[\w.]+|notice\.[\w.]+)["']""", text))
    return keys


def test_every_key_the_code_asks_for_exists():
    assert sorted(used_keys() - set(raw("en"))) == []


def test_a_key_the_code_asks_for_is_translated_into_portuguese():
    pt = raw("pt-BR")
    assert sorted(k for k in used_keys() if k not in pt) == []


# --- no English left in the pages -----------------------------------------------------------------------------

# words that are product names or code, not text to translate
KEEP = re.compile(r"Podcastificator|Ollama|Whisper|Claude|OpenAI|Anthropic|MP3|M4A|WAV|LUFS|ffmpeg|edit\.md|Ctrl[+][A-Z]|GB|MB|kbps|Hz|dB|JSON")


def source_without_noise(page: Path) -> str:
    text = page.read_text(encoding="utf-8")
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"<style>.*?</style>", "", text, flags=re.S)
    return re.sub(r"/\*.*?\*/|(?<![:\\'\"`])//[^\n]*", "", text, flags=re.S)


def untranslated_markup(page: Path) -> list[str]:
    """Text between tags and in title, placeholder, aria-label and alt attributes, in the HTML and in the markup the
    script builds, that is not a {{key}}, a ${...} or a product name."""
    text = source_without_noise(page)
    text = re.sub(r"\{\{[\w.]+\}\}", "", text)
    for _ in range(3):   # ${...} with up to three levels of braces
        text = re.sub(r"\$\{(?:[^{}]|\{[^{}]*\})*\}", "", text)
    found = [m for m in re.findall(r">([^<>`{}]*)<", text)] + \
        re.findall(r'\b(?:title|placeholder|aria-label|alt)="([^"]*)"', text)
    found = [htmllib.unescape(KEEP.sub("", f)).strip() for f in found]
    found = [f for f in found if not re.search(r"[;=\[\]]|\w\(|&&|\|\|", f)]   # a comparison in the script, not markup
    return [f for f in found if re.search(r"[A-Za-z]{3,}", f) and not re.fullmatch(r"[\w .,:;&|()=!?-]*\b(?:length|return|if|else)\b.*", f)]


def english_left_over(page: Path) -> list[str]:
    """The English strings of the catalogue (the ones with a few words) that still stand verbatim in the page."""
    text = source_without_noise(page)
    return sorted(v for k, v in raw("en").items() if k.startswith(("home.", "settings.", "editor."))
                  and len(KEEP.sub("", v)) > 12 and re.search(r"[A-Za-z]{3,} [A-Za-z]{3,}", v) and v in text
                  and not re.search(r'\bt[nh]?\(\s*["`]' + re.escape(k) + '["`]', v))


@pytest.mark.parametrize("name", PAGES)
def test_no_english_markup_is_left_in_the_page_outside_the_catalogue(name):
    assert untranslated_markup(PAGES[name]) == []


@pytest.mark.parametrize("name", PAGES)
def test_no_english_sentence_of_the_catalogue_stands_verbatim_in_the_page(name):
    assert english_left_over(PAGES[name]) == []


# --- the page in the language chosen --------------------------------------------------------------------------

def fetch(url, lang=None):
    req = urllib.request.Request(url, headers={"Accept-Language": lang} if lang else {})
    with urllib.request.urlopen(req) as r:
        return r.read().decode("utf-8")


def test_the_page_is_in_portuguese_when_the_browser_asks_for_it(web):
    call, _, _ = web
    base = ws_base(call)
    pt, en = fetch(base + "/", "pt-BR,pt;q=0.9,en;q=0.8"), fetch(base + "/", "en-US")
    assert '<html lang="pt-BR"' in pt and '<html lang="en"' in en
    assert "{{" not in pt and "{{" not in en
    assert "LANG = \"pt-BR\"" in pt and "LANG = \"en\"" in en


def test_the_static_text_is_filled_in_before_the_first_paint(web):
    call, _, _ = web
    pt = fetch(ws_base(call) + "/", "pt-BR")
    body = pt.split("</head>")[1].split("<script>")[0]   # the page's markup, before any script runs
    assert "{{" not in body and "Configurações" in body


def test_the_settings_choice_wins_over_the_browser(web):
    call, _, _ = web
    base = ws_base(call)
    settings.save({"language_ui": "en"})
    assert '<html lang="en"' in fetch(base + "/", "pt-BR")
    settings.save({"language_ui": "pt-BR"})
    assert '<html lang="pt-BR"' in fetch(base + "/", "en-US")
    settings.save({"language_ui": "system"})
    assert '<html lang="pt-BR"' in fetch(base + "/", "pt-BR")


def test_the_language_is_a_setting_the_api_saves_and_checks(web):
    call, _, _ = web
    req = urllib.request.Request(ws_base(call) + "/api/settings", json.dumps({"language_ui": "pt-BR"}).encode(), method="PUT")
    assert json.load(urllib.request.urlopen(req))["saved"]["language_ui"] == "pt-BR"
    with pytest.raises(ValueError, match="language_ui"):
        settings.save({"language_ui": "klingon"})


def test_the_editor_page_is_served_in_the_language_too():
    en, pt = webui.themed(webui.PAGE.read_bytes(), lang="en").decode(), webui.themed(webui.PAGE.read_bytes(), lang="pt-BR").decode()
    assert '<html lang="en"' in en and '<html lang="pt-BR"' in pt and "{{" not in en + pt


def test_the_catalogue_cannot_end_the_script_early():
    page = i18n.inject(b'<html lang="pt-BR"><head><meta charset="utf-8"></head>', "en").decode()
    assert "</script" not in page.split("<script>", 1)[1].split("</script>", 1)[0]
