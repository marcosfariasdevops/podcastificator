"""The app window's own strings (desktop.py, through po.py) and the desktop file and metainfo in pt-BR."""
import configparser
import json
import xml.etree.ElementTree as ET
from pathlib import Path

from podcastificator import desktop, po

ROOT = Path(__file__).resolve().parent.parent
PF = ROOT / "packaging/flatpak"
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"


def test_every_string_of_the_window_is_translated_and_nothing_else_is():
    wrapped = po.msgids((ROOT / "src/podcastificator/desktop.py").read_text())
    translated = set(po.translations("pt-BR"))
    assert wrapped and wrapped == translated


def test_a_translation_keeps_the_placeholders_of_its_msgid():
    import re
    for msgid, msgstr in po.translations("pt-BR").items():
        assert sorted(re.findall(r"\{\w+\}", msgid)) == sorted(re.findall(r"\{\w+\}", msgstr)), msgid


def test_the_window_follows_the_language(monkeypatch):
    monkeypatch.setenv("LANGUAGE", "pt_BR:en")
    assert po.gettext("_Quit") == "_Sair"
    monkeypatch.setenv("LANGUAGE", "en")
    assert po.gettext("_Quit") == "_Quit"
    monkeypatch.setenv("LANGUAGE", "pt_BR")
    assert po.gettext("not in the catalogue") == "not in the catalogue"   # no translation: English


def test_the_settings_choice_wins_over_the_environment(monkeypatch):
    from podcastificator import settings
    monkeypatch.setenv("LANGUAGE", "pt_BR")
    settings.save({"language_ui": "en"})
    assert po.gettext("Back") == "Back"
    settings.save({"language_ui": "pt-BR"})
    monkeypatch.setenv("LANGUAGE", "en")
    assert po.gettext("Back") == "Voltar"


def test_parse_reads_continued_lines_and_skips_fuzzy_and_empty():
    text = 'msgid ""\nmsgstr ""\n\nmsgid "a"\n"b"\nmsgstr "x"\n" y"\n\n#, fuzzy\nmsgid "c"\nmsgstr "z"\n\nmsgid "d"\nmsgstr ""\n'
    assert po.parse(text) == {"ab": "x y"}


def test_the_quit_script_asks_in_the_windows_language(monkeypatch):
    monkeypatch.setenv("LANGUAGE", "pt_BR")
    script = desktop.ask_quit()
    assert json.dumps("Ainda em andamento: {jobs}. Sair interrompe a tarefa. Sair mesmo assim?") in script
    assert ".replace('{jobs}', (await r.json()).running.join(', '))" in script
    monkeypatch.setenv("LANGUAGE", "en")
    assert "Still running: {jobs}. Quitting stops it. Quit anyway?" in desktop.ask_quit()


def test_the_desktop_file_is_translated():
    entry = configparser.ConfigParser(interpolation=None)
    entry.optionxform = str
    entry.read(PF / f"{desktop.APP_ID}.desktop", encoding="utf-8")
    e = entry["Desktop Entry"]
    assert e["Comment[pt_BR]"] and e["Comment[pt_BR]"] != e["Comment"] and e["Keywords[pt_BR]"].endswith(";")
    assert e["Keywords[pt_BR]"].count(";") == e["Keywords"].count(";")


def test_the_metainfo_is_translated_item_by_item():
    root = ET.parse(PF / f"{desktop.APP_ID}.metainfo.xml").getroot()
    assert root.find("summary[@{}='pt_BR']".format(XML_LANG)) is not None
    paragraphs = root.findall("description/p")
    assert [p for p in paragraphs if p.get(XML_LANG) is None] and [p for p in paragraphs if p.get(XML_LANG) == "pt_BR"]
    items = root.findall("description/ul/li")
    assert len([i for i in items if i.get(XML_LANG) is None]) == len([i for i in items if i.get(XML_LANG) == "pt_BR"])
