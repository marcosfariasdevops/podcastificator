"""prepare orders a fresh edit.md by content when the clip order is uncertain. Fake transcriber, no network."""

import yaml

from podcastificator import editdoc, autoorder, contentorder
from podcastificator.config import BUNDLED_FORMATS
from podcastificator.episode import Episode
from podcastificator.transcribe import Word

CLIPS_OF_ORDER = (("001", "Host"), ("002", "Guest"), ("003", "Host"), ("004", "Guest"))
TEXT = {"001_Host": "bom dia gente", "002_Guest": "obrigada, tchau", "003_Host": "falando do tema",
        "004_Guest": "bom dia gente, tudo bem?"}


class FakeTranscriber:
    key = "fake"

    def __call__(self, wav, prompt):
        return [Word(0.1 + i * 0.1, 0.2 + i * 0.1, " " + t, 0) for i, t in enumerate(TEXT[wav.stem].split())]


def make(tmp_path, prepared_order_clips, uncertain=True, auto=True):
    root = tmp_path / "ep"
    root.mkdir()
    prepared_order_clips(root)
    pls = []
    for cid, spk in CLIPS_OF_ORDER:
        ts = cid in ("001", "003")
        pls.append(autoorder.Placement(f"{cid}_{spk}.wav", cid, spk, autoorder.TIMESTAMP if ts else autoorder.ALTERNATION,
                                       not ts))
    meta = {"format": "bom-dia-cuite", "title": "T"}
    if auto:
        meta["auto_order"] = autoorder.AutoOrder(pls, uncertain=uncertain).to_yaml()
    (root / "episode.yaml").write_text(yaml.safe_dump(meta))
    return Episode.open(root)


def ids(ep):
    return editdoc.SECTION_RE.findall(ep.edit_md.read_text())


def meta(ep):
    return yaml.safe_load((ep.root / "episode.yaml").read_text())


def test_uncertain_episode_gets_a_content_order_in_a_fresh_edit_md(tmp_path, prepared_order_clips):
    ep = make(tmp_path, prepared_order_clips)
    ep.prepare(log=lambda m: None, transcriber=FakeTranscriber())
    text = ep.edit_md.read_text()
    assert ids(ep) == ["001", "004", "003", "002"]
    assert "Section order guessed from content" in text
    words = {i: [Word(0, 1, " x", 0)] for i in ids(ep)}
    assert editdoc.selection(text, words).order == ids(ep)


def test_content_orders_and_reasons_are_stored_in_episode_yaml(tmp_path, prepared_order_clips):
    ep = make(tmp_path, prepared_order_clips)
    ep.prepare(log=lambda m: None, transcriber=FakeTranscriber())
    a = meta(ep)["auto_order"]
    assert "heuristic" in a["orders"]
    assert a["unavailable"]["llm"] == "ollama not running (ollama serve)"
    assert a["clips"]["002"]["method"] == a["clips"]["004"]["method"] == "content"


def test_llm_order_wins_when_it_answers(tmp_path, prepared_order_clips):
    ep = make(tmp_path, prepared_order_clips)
    ep.prepare(log=lambda m: None, transcriber=FakeTranscriber(), ask=lambda prompt: '["001","002","003","004"]')
    assert meta(ep)["auto_order"]["orders"]["llm"] == ["001", "002", "003", "004"]
    assert ids(ep) == ["001", "002", "003", "004"]


def test_separate_sessions_keep_the_content_order_over_the_models(tmp_path, prepared_order_clips):
    """The model does not know the recording times, so its order is only offered under Sorting."""
    ep = make(tmp_path, prepared_order_clips)
    auto = ep.auto_order
    for p in auto.placements:
        p.method, p.guess, p.clue = autoorder.ALTERNATION, True, "creation_time 2026-11-06 09:00:00"
    ep.meta["auto_order"] = auto.to_yaml()
    ep.save_meta()
    for _ in range(2):   # the second time from the record the first one left
        ep = Episode.open(ep.root)
        ep.prepare(log=lambda m: None, reset_edit=True, transcriber=FakeTranscriber(),
                   ask=lambda prompt: '["004","003","002","001"]')
        order = ids(ep)
        assert order.index("001") < order.index("003") and order.index("002") < order.index("004")
        assert meta(ep)["auto_order"]["orders"]["llm"] == ["004", "003", "002", "001"]


def test_existing_edit_md_is_never_reordered(tmp_path, prepared_order_clips):
    ep = make(tmp_path, prepared_order_clips)
    ep.prepare(log=lambda m: None, transcriber=FakeTranscriber())
    before, yml = ep.edit_md.read_bytes(), (ep.root / "episode.yaml").read_bytes()
    ep = Episode.open(ep.root)
    ep.prepare(log=lambda m: None, transcriber=FakeTranscriber())
    assert ep.edit_md.read_bytes() == before and (ep.root / "episode.yaml").read_bytes() == yml


def test_certain_episode_keeps_file_order_and_gets_provenance_comments(tmp_path, prepared_order_clips):
    ep = make(tmp_path, prepared_order_clips, uncertain=False)
    yml = (ep.root / "episode.yaml").read_bytes()
    ep.prepare(log=lambda m: None, transcriber=FakeTranscriber())
    text = ep.edit_md.read_text()
    assert ids(ep) == ["001", "002", "003", "004"]
    heads = [l for l in text.splitlines() if l.startswith("## ")]
    assert len(heads) == 4 and all("<!-- order:" in h for h in heads)
    assert (ep.root / "episode.yaml").read_bytes() == yml


def test_episode_without_auto_order_writes_edit_md_as_before(tmp_path, prepared_order_clips):
    ep = make(tmp_path, prepared_order_clips, auto=False)
    ep.prepare(log=lambda m: None, transcriber=FakeTranscriber())
    assert "<!-- order:" not in ep.edit_md.read_text()


def test_numbered_episode_is_checked_once_by_the_local_model(tmp_path, prepared_order_clips):
    ep = make(tmp_path, prepared_order_clips, auto=False)
    asked = []

    def ask(prompt):
        asked.append(prompt)
        return '["001","004","003","002"]'

    w = ep.prepare(log=lambda m: None, transcriber=FakeTranscriber(), ask=ask)
    assert any("001 004 003 002 (2 of 4 moved)" in n for n in w)
    assert meta(ep)["auto_order"]["orders"]["llm"] == ["001", "004", "003", "002"]
    assert ids(ep) == ["001", "002", "003", "004"]   # the numbering stays; the suggestion is only offered
    w = Episode.open(ep.root).prepare(log=lambda m: None, transcriber=FakeTranscriber(), ask=ask)
    assert len(asked) == 1 and any("2 of 4 moved" in n for n in w)


def test_numbered_order_the_model_agrees_with_gives_no_warning(tmp_path, prepared_order_clips):
    ep = make(tmp_path, prepared_order_clips, auto=False)
    w = ep.prepare(log=lambda m: None, transcriber=FakeTranscriber(), ask=lambda p: '["001","002","003","004"]')
    assert not [n for n in w if "local model" in n]


def test_same_speaker_twice_in_a_row_is_flagged():
    from pathlib import Path
    from podcastificator.check import order_notes
    from podcastificator.clips import Clip
    c = [Clip(i, s, Path(f"{i}_{s}.wav")) for i, s in
         (("001", "Host"), ("002", "Guest"), ("002.1", "Guest"), ("003", "Guest"), ("004", "Host"))]
    assert order_notes(c) == ["002.1_Guest and 003_Guest are both Guest: check the numbering"]
