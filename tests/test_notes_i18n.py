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
    assert n.message("pt-BR") == "silêncio longo de 2,5s em 1:02 (intervalo depois de 003_Host)"


@pytest.mark.parametrize("key", [k for k in keys() if k != "sort.placed"])   # only words and placeholders: worded live, see _describe
def test_every_engine_key_is_found_again_from_its_english_text(key):
    """What a cache, score.json or the auto-order record kept as plain text is worded like a fresh note."""
    note = sample(key)
    found = i18n.recognize(str(note))
    assert isinstance(found, i18n.Note) and found.key == key and str(found) == str(note)
    assert found.message("en") == str(note)
    assert found.message("pt-BR")   # and it has a Portuguese text


def test_text_that_is_no_engine_message_stays_as_it_is():
    assert i18n.recognize("something the format wrote") == "something the format wrote"
    assert type(i18n.recognize("something the format wrote")) is str


def test_localize_words_the_lists_and_adds_their_codes():
    plain = "no key here"
    out = i18n.localize({"notes": [i18n.Note("note.over_max", secs="5", min="31.0", max="30"), plain],
                         "score": {"notes": [str(i18n.Note("note.end"))]}, "other": ["keep"]}, "pt-BR")
    assert out["notes"] == ["ACIMA da duração máxima em 5s (31,0 min > 30 min)", plain]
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


def test_a_huge_line_is_not_slow_and_is_left_alone():
    import time
    start = time.perf_counter()
    for line in ("x" * 90_000, "a: " + "y" * 90_000 + " ignored", "dead air " + "2" * 90_000 + "s at 1:02 (end"):
        assert i18n.recognize(line) == line and type(i18n.recognize(line)) is str
    assert time.perf_counter() - start < 1


def test_a_file_name_is_never_worded():
    assert type(i18n.recognize("content.ogg")) is str
    out = i18n.localize({"warnings": ["skipped content.ogg: same file as received.opus", "ignored content: x"]}, "pt-BR")
    assert out["warnings"][0] == "content.ogg ignorado: é o mesmo arquivo que received.opus"
    assert out["warnings"][1] == "ignored content: x"
    assert i18n.localize({"warnings": [str(i18n.Note("warn.ignored", name="content"))]}, "pt-BR")["warnings"] == \
        ["content ignorado: o nome não corresponde ao clip_pattern"]


def test_a_method_in_a_warning_is_worded_live_and_from_storage():
    live = i18n.Note("warn.placed_by", target="003_Host.m4a", original="x.opus", method=i18n.Note("sort.method.alternation"))
    assert live == "003_Host.m4a ← x.opus (placed by alternation, check it)"
    assert live.message("pt-BR") == "003_Host.m4a ← x.opus (colocado por alternância, confira)"
    assert i18n.recognize(str(live)).message("pt-BR") == live.message("pt-BR")


def test_the_places_of_the_fillers_are_worded_live_and_from_storage():
    where = [i18n.Note("note.gap_after", stem="002_Guest"), "001_Host @ 0:01.0", i18n.Note("note.end")]
    live = i18n.Note("note.fillers.other", n=3, counts="é ×3", where=where)
    assert live == "3 filler words kept (é ×3) at gap after 002_Guest, 001_Host @ 0:01.0, end"
    expected = "3 vícios de linguagem mantidos (é ×3) em intervalo depois de 002_Guest, 001_Host @ 0:01.0, fim"
    assert live.message("pt-BR") == expected and i18n.recognize(str(live)).message("pt-BR") == expected


def test_the_reason_the_model_was_not_used_is_worded():
    note = i18n.Note("warn.llm_unused", reason=i18n.Reason("llm: ollama not running (ollama serve)"))
    assert note == "content (local model) not used: llm: ollama not running (ollama serve)"
    assert note.message("pt-BR") == "conteúdo (modelo local) não usado: llm: ollama não está em execução (ollama serve)"
    assert i18n.recognize(str(note)).message("pt-BR") == note.message("pt-BR")


def test_numbers_in_a_portuguese_note_have_the_decimal_comma_but_ids_and_times_do_not():
    n = i18n.Note("note.sped_up", list="004.1_Guest ×1.05, 005_Host ×1.10")
    assert n.message("pt-BR").endswith("004.1_Guest ×1,05, 005_Host ×1,10") and str(n).endswith("004.1_Guest ×1.05, 005_Host ×1.10")
    n = i18n.Note("note.over_max", secs="5", min="31.0", max="30")
    assert n.message("pt-BR") == "ACIMA da duração máxima em 5s (31,0 min > 30 min)" and "31.0" in str(n)
    assert "0:22.3" in i18n.Note("note.raw_dropout", label="003_Host", times="0:22.3").message("pt-BR")


def test_the_prepare_log_columns_line_up_in_each_language():
    for lang in ("en", "pt-BR"):
        lines = [i18n.t(k, lang, name="N", label="N") for k in ("log.enhance", "log.transcribe", "log.check_clip")]
        assert len({line.index("N") for line in lines}) == 1, lang
        snr = i18n.t("log.raw_snr", lang, snr=1, clipped=2, chain="c")
        assert len(snr) - len(snr.lstrip()) == lines[0].index("N")


def test_a_note_with_a_fractional_target_has_the_comma_in_every_number():
    n = i18n.Note("note.loudness", value="-15.2", target="-16.5", tol="1.5")
    assert n.message("pt-BR") == "loudness do episódio -15,2 LUFS, meta -16,5 (±1,5)"
