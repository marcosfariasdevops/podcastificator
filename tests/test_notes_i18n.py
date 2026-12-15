"""The engine's notes, warnings, log lines and sorting reasons are catalogue keys with values: English as text,
worded in the language in use on the page, with a code the editor filters on."""
import re
import shutil
from pathlib import Path

import pytest

from podcastificator import autoorder, clips, config, cutlist, editdoc, i18n, webui

ENGINE = ("note.", "warn.", "log.", "sort.")


def keys():
    return sorted(k for k in i18n.catalogue("en") if k.startswith(ENGINE))


def sample(key):
    values = {p: f"<{p}>" for p in re.findall(r"\{(\w+)\}", i18n.catalogue("en")[key])}
    return i18n.Note(key, **values)


def test_a_note_is_its_english_text_and_a_key_with_values():
    n = i18n.Note("note.same_speaker", a="001_Host", b="002_Host", speaker="Host")
    assert n == "001_Host and 002_Host are both Host: check the numbering" and isinstance(n, str)
    assert n.key == "note.same_speaker" and n.values["speaker"] == "Host"
    assert n.message("pt-BR") == "001_Host e 002_Host são ambos Host: confira a numeração"
    import copy
    assert copy.deepcopy(n).key == n.key and n.with_values(speaker="Guest").endswith("check the numbering")


def test_a_note_inside_a_note_is_worded_too():
    where = i18n.Note("note.gap_after", stem="003_Host")
    n = i18n.Note("note.dead_air", secs="2.5", at="1:02", where=where)
    assert n == "dead air 2.5s at 1:02 (gap after 003_Host)"
    assert n.message("pt-BR") == "silêncio longo de 2.5s em 1:02 (pausa depois de 003_Host)"


@pytest.mark.parametrize("key", [k for k in keys() if k != "sort.placed"])   # only words and placeholders: worded live, see _describe
def test_every_engine_key_is_found_again_from_its_english_text(key):
    """What a cache, score.json or the auto-order record kept as plain text is worded like a fresh note."""
    note = sample(key)
    found = i18n.recognize(str(note))
    assert isinstance(found, i18n.Note) and str(found) == str(note)
    assert found.message("en") == str(note)
    assert found.message("pt-BR")   # and it has a Portuguese text


def test_text_that_is_no_engine_message_stays_as_it_is():
    assert i18n.recognize("something the format wrote") == "something the format wrote"
    assert type(i18n.recognize("something the format wrote")) is str


def test_localize_words_the_lists_and_adds_their_codes():
    plain = "no key here"
    out = i18n.localize({"notes": [i18n.Note("note.over_max", secs="5", min="31.0", max="30"), plain],
                         "score": {"notes": [str(i18n.Note("note.end"))]}, "other": ["keep"]}, "pt-BR")
    assert out["notes"] == ["ACIMA da duração máxima em 5s (31.0 min > 30 min)", plain]
    assert out["notesCodes"] == ["note.over_max", None]
    assert out["score"] == {"notes": ["fim"], "notesCodes": ["note.end"]} and out["other"] == ["keep"]
    assert i18n.localize({"log": ["mastering"]}, "en")["logCodes"] == ["log.mastering"]


def test_over_length_notes_come_from_the_plan_with_their_code():
    cut = cutlist.CutList((), 0.0, ())
    assert cut.notes == ()
    note = i18n.Note("note.over_max_even", secs="12", min="31.0", max="30", speedup="1.5")
    assert note == "OVER max duration by 12s even at ×1.5 (31.0 min > 30 min)"
    assert note.key.startswith("note.over_max")   # what the editor filters on


def test_the_editor_filters_the_length_note_by_code_not_by_its_english_text():
    page = webui.PAGE.read_text(encoding="utf-8")
    assert "OVER max duration" not in page and "notesCodes" in page


def test_discover_warns_with_keys(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    for name in ("001_Host.wav", "003_Guest.wav", "notes.wav"):
        (raw / name).write_bytes(name.encode())
    fmt = config.load_format(config.BUNDLED_FORMATS / "interview.yaml")
    _, warnings = clips.discover(raw, fmt)
    assert sorted(w.key for w in warnings) == ["warn.ignored", "warn.missing_numbers"]
    assert i18n.localize({"warnings": warnings}, "pt-BR")["warnings"] == [
        "notes.wav ignorado: o nome não corresponde ao clip_pattern" if w.key == "warn.ignored"
        else "números de clipe faltando: 002" for w in warnings]


def test_editdoc_notes_name_the_document_they_are_about():
    n = i18n.Note("note.clip_not_in_doc", cid="004", doc="edit.md")
    assert n.with_values(doc="x-v1.md.cuts").startswith("clip 004 is not in x-v1.md.cuts")
    assert "004" in n.message("pt-BR") and "edit.md" in n.message("pt-BR")


@pytest.mark.parametrize("method", ["numbered", "timestamp", "alternation", "received", "content", "split"])
@pytest.mark.parametrize("guess", [False, True])
@pytest.mark.parametrize("clue", [None, "WhatsApp 2026-11-06 #12"])
def test_the_provenance_text_in_english_is_the_placements_describe(method, guess, clue):
    p = autoorder.Placement("a.opus", "001", "Host", method, guess, clue)
    assert webui.Editor._describe(p) == p.describe()
    i18n._current.set("pt-BR")
    try:
        assert webui.Editor._describe(p) != p.describe() or not (guess or method in ("numbered",))
    finally:
        i18n._current.set(None)


def test_the_autoorder_reasons_are_worded_through_reason_text():
    from podcastificator import aiprovider
    reason = str(i18n.Note("sort.no_clue", n=2, names="a.opus, b.opus"))
    assert aiprovider.reason_text(reason, "pt-BR") == "2 arquivo(s) sem pista: a.opus, b.opus"
    assert aiprovider.reason_text(reason, "en") == reason


def test_the_record_keeps_plain_strings(tmp_path):
    import yaml
    auto = autoorder.AutoOrder([], {}, {"timestamp": i18n.Note("sort.runs_in_prepare")}, True, [i18n.Note("warn.order_uncertain")])
    dumped = yaml.safe_dump(auto.to_yaml())   # a Note in it would make safe_dump fail
    assert "runs in prepare" in dumped
