import json
from pathlib import Path

from typer.testing import CliRunner

from podcastificator import cli, transcribe
from test_prepared import FakeTranscriber, tone


def invoke(*args, data=None, exit_code=0):
    r = CliRunner().invoke(cli.app, [str(x) for x in args] + ["--json"], input=json.dumps(data) if data else None)
    assert r.exit_code == exit_code, (r.output, r.exception)
    doc = json.loads(r.stdout)
    assert doc["version"] == 1
    return doc


def events(task, ep):
    r = CliRunner().invoke(cli.app, [task, str(ep), "--events"])
    assert r.exit_code == 0, r.output
    records = [json.loads(line) for line in r.stdout.splitlines()]
    assert all(x["version"] == 1 and x["task"] == task for x in records)
    assert records[0]["event"] == "started" and records[-1]["event"] == "completed"
    assert any(x["event"] == "progress" for x in records)
    return records[-1]["result"]


def test_full_episode_without_a_browser(tmp_path, monkeypatch):
    monkeypatch.setattr(transcribe.Whisper, "__call__", FakeTranscriber())
    ep = Path(invoke("project", "create", "Café", "-f", "solo", "--root", tmp_path)["path"])
    for n in [1, 2]:
        src = tmp_path / f"00{n}_Host.wav"
        tone(src, 400 + n * 100)
        invoke("project", "import", ep, src)
    assert len(invoke("clip", "list", ep)["clips"]) == 2
    assert invoke("project", "info", ep)["project"]["stage"] == "prepare"
    assert Path(events("prepare", ep)["edit"]).exists()
    snapshot = invoke("edit", "show", ep)
    snapshot["text"] = {"001": {"0": "Café"}}
    assert "Café" in invoke("edit", "preview", ep, "-", data=snapshot)["text"]
    result = invoke("edit", "apply", ep, "-", data=snapshot)
    assert invoke("edit", "apply", ep, "-", data=snapshot, exit_code=1)["error"]["code"] == "err.conflict_edit"
    rev = invoke("clip", "reorder", ep, "002", "001", "--revision", result["revision"])["revision"]
    assert invoke("edit", "show", ep)["order"] == ["002", "001"]
    invoke("edit", "undo", ep, "--revision", rev)
    assert invoke("edit", "show", ep)["order"] == ["001", "002"]
    result = events("render", ep)
    assert Path(result["path"]).is_file()
    assert invoke("check", ep)["score"]["overall"] == result["score"]["overall"]
    assert invoke("project", "info", ep)["project"]["stage"] == "done"


def test_split_and_validate_before_writing(tmp_path, prepared_guest, monkeypatch):
    monkeypatch.setattr("podcastificator.episode.make_transcriber", lambda *_: FakeTranscriber())
    ep = prepared_guest(tmp_path)
    state = invoke("edit", "show", ep)
    bad = dict(state, cut={"001": [-1]})
    assert invoke("edit", "apply", ep, "-", data=bad, exit_code=1)["error"]["code"] == "invalid_input"
    args = ["clip", "split", ep, "002", "--at", "5", "--no-fill"]
    assert len(invoke(*args, "--dry-run")["pieces"]) == 2
    assert invoke(*args, "--revision", state["revision"])["pieces"] == ["002.1", "002.2"]


def test_native_split_snapshot(tmp_path, prepared_guest, monkeypatch):
    monkeypatch.setattr("podcastificator.episode.make_transcriber", lambda *_: FakeTranscriber())
    ep = prepared_guest(tmp_path)
    state = invoke("edit", "show", ep)
    args = ["clip", "split", ep, "002", "--at", "5", "--no-fill"]
    # A preview (including cancellation after preview) changes neither edit.md nor the recordings.
    before = (ep / "edit.md").read_bytes()
    raw = sorted((ep / "raw").iterdir())
    assert len(invoke(*args, "--dry-run", "--revision", state["revision"])["pieces"]) == 2
    assert (ep / "edit.md").read_bytes() == before
    assert sorted((ep / "raw").iterdir()) == raw
    assert invoke("clip", "split", ep, "002", "--at", "0", "--dry-run", "--revision", state["revision"], exit_code=1)["error"]["code"] == "invalid_input"
    state["text"]["002"] = {"0": "Edited target"}
    bad_args = ["clip", "split", ep, "002", "--at", "0.25", "--no-fill"]
    assert invoke(*bad_args, "--dry-run", "--revision", state["revision"], "--selection", "-", data=state, exit_code=1)["error"]["code"] == "err.split_edit_unmapped"
    assert invoke(*bad_args, "--revision", state["revision"], "--selection", "-", data=state, exit_code=1)["error"]["code"] == "err.split_edit_unmapped"
    assert (ep / "edit.md").read_bytes() == before
    assert sorted((ep / "raw").iterdir()) == raw
    del state["text"]["002"]
    state["text"]["001"] = {"0": "Preserved"}
    state["order"] = list(reversed(state["order"]))
    assert invoke(*args, "--revision", "stale", "--selection", "-", data=state, exit_code=1)["error"]["code"] == "err.conflict_edit"
    assert (ep / "edit.md").read_bytes() == before
    result = invoke(*args, "--revision", state["revision"], "--selection", "-", data=state)
    assert result["pieces"] == ["002.1", "002.2"]
    updated = invoke("edit", "show", ep)
    assert updated["text"]["001"]["0"] == "Preserved"
    index = state["order"].index("002")
    assert updated["order"] == state["order"][:index] + result["pieces"] + state["order"][index + 1:]


def test_native_split_saves_pending_edits_before_failed_prepare(tmp_path, prepared_guest, monkeypatch):
    from podcastificator.episode import Episode

    monkeypatch.setattr("podcastificator.episode.make_transcriber", lambda *_: FakeTranscriber())
    ep = prepared_guest(tmp_path)
    state = invoke("edit", "show", ep)
    state["text"]["001"] = {"0": "Preserved"}
    raw = {p.name: p.read_bytes() for p in (ep / "raw").iterdir() if p.is_file()}
    meta = (ep / "episode.yaml").read_bytes()

    def fail(*args, **kwargs):
        raise RuntimeError("simulated prepare failure")

    monkeypatch.setattr(Episode, "prepare", fail)
    error = invoke("clip", "split", ep, "002", "--at", "5", "--no-fill",
                   "--revision", state["revision"], "--selection", "-", data=state, exit_code=1)
    assert error["error"]["code"] == "err.split_rolled_back"
    assert "Preserved" in (ep / "edit.md").read_text()
    assert {p.name: p.read_bytes() for p in (ep / "raw").iterdir() if p.is_file()} == raw
    assert (ep / "episode.yaml").read_bytes() == meta
    assert not (ep / "raw" / "original" / "002_Guest.wav").exists()


def test_native_split_stage_failure_keeps_raw_ids(tmp_path, prepared_guest, monkeypatch):
    from podcastificator.prepared import PreparedClips

    monkeypatch.setattr("podcastificator.episode.make_transcriber", lambda *_: FakeTranscriber())
    ep = prepared_guest(tmp_path)
    state = invoke("edit", "show", ep)
    before = (ep / "edit.md").read_bytes()
    raw = {p.name: p.read_bytes() for p in (ep / "raw").iterdir() if p.is_file()}
    original_get = PreparedClips.get

    def fail(self, clip, **kwargs):
        if clip.id == "002.2":
            assert clip.src.parent.name.startswith(".split-")
            raise RuntimeError("simulated piece transcription failure")
        return original_get(self, clip, **kwargs)

    monkeypatch.setattr(PreparedClips, "get", fail)
    error = invoke("clip", "split", ep, "002", "--at", "5", "--no-fill",
                   "--revision", state["revision"], "--selection", "-", data=state, exit_code=1)
    assert error["error"]["code"] == "err.split_stage_failed"
    assert (ep / "edit.md").read_bytes() == before
    assert {p.name: p.read_bytes() for p in (ep / "raw").iterdir() if p.is_file()} == raw
    assert not (ep / "raw" / "original").exists()
    assert not list((ep / "raw").glob(".split-*"))


def test_native_split_rechecks_revision_after_stage(tmp_path, prepared_guest, monkeypatch):
    from podcastificator.prepared import PreparedClips

    monkeypatch.setattr("podcastificator.episode.make_transcriber", lambda *_: FakeTranscriber())
    ep = prepared_guest(tmp_path)
    state = invoke("edit", "show", ep)
    before = (ep / "edit.md").read_bytes()
    raw = sorted((ep / "raw").iterdir())
    original_get = PreparedClips.get

    def concurrent_edit(self, clip, **kwargs):
        result = original_get(self, clip, **kwargs)
        if clip.id == "002.2":
            (ep / "edit.md").write_bytes(before + b"\n")
        return result

    monkeypatch.setattr(PreparedClips, "get", concurrent_edit)
    error = invoke("clip", "split", ep, "002", "--at", "5", "--no-fill",
                   "--revision", state["revision"], "--selection", "-", data=state, exit_code=1)
    assert error["error"]["code"] == "err.conflict_edit"
    assert (ep / "edit.md").read_bytes() == before + b"\n"
    assert sorted((ep / "raw").iterdir()) == raw




def test_native_split_rechecks_revision_at_publication(tmp_path, prepared_guest, monkeypatch):
    from podcastificator import clipops

    monkeypatch.setattr("podcastificator.episode.make_transcriber", lambda *_: FakeTranscriber())
    ep = prepared_guest(tmp_path)
    state = invoke("edit", "show", ep)
    before = (ep / "edit.md").read_bytes()
    raw = sorted((ep / "raw").iterdir())
    checked_order = clipops.checked_order

    def concurrent_edit(*args):
        order = checked_order(*args)
        if list((ep / "raw").glob(".split-*")):
            (ep / "edit.md").write_bytes(before + b"\n")
        return order

    monkeypatch.setattr(clipops, "checked_order", concurrent_edit)
    error = invoke("clip", "split", ep, "002", "--at", "5", "--no-fill",
                   "--revision", state["revision"], "--selection", "-", data=state, exit_code=1)
    assert error["error"]["code"] == "err.conflict_edit"
    assert (ep / "edit.md").read_bytes() == before + b"\n"
    assert sorted((ep / "raw").iterdir()) == raw


def test_native_split_detects_source_change_during_stage(tmp_path, prepared_guest, monkeypatch):
    from podcastificator.prepared import PreparedClips

    monkeypatch.setattr("podcastificator.episode.make_transcriber", lambda *_: FakeTranscriber())
    ep = prepared_guest(tmp_path)
    state = invoke("edit", "show", ep)
    source = ep / "raw" / "002_Guest.wav"
    raw = sorted((ep / "raw").iterdir())
    original_get = PreparedClips.get

    def change_source(self, clip, **kwargs):
        result = original_get(self, clip, **kwargs)
        if clip.id == "002.2":
            with source.open("ab") as f:
                f.write(b"changed")
        return result

    monkeypatch.setattr(PreparedClips, "get", change_source)
    error = invoke("clip", "split", ep, "002", "--at", "5", "--no-fill",
                   "--revision", state["revision"], "--selection", "-", data=state, exit_code=1)
    assert error["error"]["code"] == "err.split_source_changed"
    assert sorted((ep / "raw").iterdir()) == raw
    assert source.read_bytes().endswith(b"changed")


def test_native_split_reuses_staged_transcripts(tmp_path, prepared_guest, monkeypatch):
    fake = FakeTranscriber()
    monkeypatch.setattr("podcastificator.episode.make_transcriber", lambda *_: fake)
    ep = prepared_guest(tmp_path)
    state = invoke("edit", "show", ep)
    result = invoke("clip", "split", ep, "002", "--at", "5", "--no-fill",
                    "--revision", state["revision"], "--selection", "-", data=state)
    assert result["pieces"] == ["002.1", "002.2"]
    assert sorted(name for name, _ in fake.calls) == ["002.1_Guest.wav", "002.2_Guest.wav"]


def test_legacy_edit_dispatch(tmp_path, prepared_guest, monkeypatch):
    from podcastificator import webui
    monkeypatch.setattr("podcastificator.episode.make_transcriber", lambda *_: FakeTranscriber())
    seen = []
    class Server:
        server_address = ("localhost", 8765)
        def serve_forever(self):
            seen.append(True)
    monkeypatch.setattr(webui, "server", lambda *_: Server())
    result = CliRunner().invoke(cli.app, ["edit", str(prepared_guest(tmp_path)), "--no-browser"])
    assert result.exit_code == 0 and seen, result.exception


def test_listen_preview_follows_unsaved_cuts(tmp_path, monkeypatch):
    from podcastificator.episode import Episode

    monkeypatch.setattr(transcribe.Whisper, "__call__", lambda *_: [
        transcribe.Word(0.1, 0.3, "one", 0), transcribe.Word(0.6, 0.8, "two", 0)])
    ep = Path(invoke("project", "create", "Preview", "-f", "solo", "--root", tmp_path)["path"])
    for index, frequency in enumerate((440, 550), start=1):
        src = tmp_path / f"{index:03d}_Host.wav"
        tone(src, frequency)
        invoke("project", "import", ep, src)
    invoke("prepare", ep)
    selection = invoke("edit", "show", ep)
    selection["cut"] = {"001": [0]}
    out = tmp_path / "edited preview.wav"
    result = invoke("edit", "listen", ep, "-", "--out", out, data=selection)
    assert result["url"] == out.as_uri() and not Episode.open(ep).out.exists()
    assert [(cid, word) for _, _, cid, word in result["words"]] == [("001", 1), ("002", 0), ("002", 1)]
    assert result["words"][0][1] < result["words"][1][0] < result["words"][2][0]
    assert out.stat().st_size > 100
    assert invoke("edit", "show", ep)["cut"]["001"] == []


def test_native_split_transfers_target_edit(tmp_path, prepared_guest, monkeypatch):
    monkeypatch.setattr("podcastificator.episode.make_transcriber", lambda *_: FakeTranscriber())
    ep = prepared_guest(tmp_path)
    state = invoke("edit", "show", ep)
    state["text"]["002"] = {"0": "Corrected"}
    result = invoke("clip", "split", ep, "002", "--at", "5", "--no-fill",
                    "--revision", state["revision"], "--selection", "-", data=state)
    assert result["pieces"] == ["002.1", "002.2"]
    updated = invoke("edit", "show", ep)
    assert updated["text"]["002.1"]["0"] == "Corrected"
    assert not updated["text"].get("002.2")
    assert (ep / "raw" / "original" / "002_Guest.wav").is_file()


def test_native_split_transfers_manual_cut(tmp_path, prepared_guest, monkeypatch):
    monkeypatch.setattr("podcastificator.episode.make_transcriber", lambda *_: FakeTranscriber())
    ep = prepared_guest(tmp_path)
    state = invoke("edit", "show", ep)
    state["cut"]["002"] = [0]
    invoke("clip", "split", ep, "002", "--at", "5", "--no-fill",
           "--revision", state["revision"], "--selection", "-", data=state)
    updated = invoke("edit", "show", ep)
    assert updated["cut"]["002.1"] == [0]
    assert updated["cut"]["002.2"] == []


def test_native_split_conflict_after_publish_restores_raw(tmp_path, prepared_guest, monkeypatch):
    from podcastificator.episode import Episode

    monkeypatch.setattr("podcastificator.episode.make_transcriber", lambda *_: FakeTranscriber())
    ep = prepared_guest(tmp_path)
    state = invoke("edit", "show", ep)
    before = (ep / "edit.md").read_bytes()
    raw = {p.name: p.read_bytes() for p in (ep / "raw").iterdir() if p.is_file()}
    meta = (ep / "episode.yaml").read_bytes()
    original_prepare = Episode.prepare

    def concurrent_edit(self, *args, **kwargs):
        result = original_prepare(self, *args, **kwargs)
        (ep / "edit.md").write_bytes(before + b"\n")
        return result

    monkeypatch.setattr(Episode, "prepare", concurrent_edit)
    error = invoke("clip", "split", ep, "002", "--at", "5", "--no-fill",
                   "--revision", state["revision"], "--selection", "-", data=state, exit_code=1)
    assert error["error"]["code"] == "err.conflict_edit"
    assert (ep / "edit.md").read_bytes() == before + b"\n"
    assert (ep / "episode.yaml").read_bytes() == meta
    assert {p.name: p.read_bytes() for p in (ep / "raw").iterdir() if p.is_file()} == raw


def test_native_split_rechecks_other_source_during_stage(tmp_path, prepared_guest, monkeypatch):
    from podcastificator.prepared import PreparedClips

    monkeypatch.setattr("podcastificator.episode.make_transcriber", lambda *_: FakeTranscriber())
    ep = prepared_guest(tmp_path)
    state = invoke("edit", "show", ep)
    state["text"]["001"] = {"0": "Preserved"}
    before = (ep / "edit.md").read_bytes()
    original_get = PreparedClips.get

    def change_other(self, clip, **kwargs):
        result = original_get(self, clip, **kwargs)
        if clip.id == "002.2":
            with (ep / "raw" / "001_Host.wav").open("ab") as f:
                f.write(b"changed")
        return result

    monkeypatch.setattr(PreparedClips, "get", change_other)
    error = invoke("clip", "split", ep, "002", "--at", "5", "--no-fill",
                   "--revision", state["revision"], "--selection", "-", data=state, exit_code=1)
    assert error["error"]["code"] == "err.split_source_changed"
    assert (ep / "edit.md").read_bytes() == before
    assert (ep / "raw" / "002_Guest.wav").exists()
    assert not (ep / "raw" / "original").exists()


def test_native_split_dropped_target_with_autocut(tmp_path, prepared_guest, monkeypatch):
    from podcastificator import autocut

    monkeypatch.setattr("podcastificator.episode.make_transcriber", lambda *_: FakeTranscriber())
    ep = prepared_guest(tmp_path)
    state = invoke("edit", "show", ep)
    state["dropped"].append("002")
    state["cut"]["002"] = []
    saved = invoke("edit", "apply", ep, "-", data=state)
    state = invoke("edit", "show", ep)
    assert state["revision"] == saved["revision"]
    monkeypatch.setattr(autocut, "suggest", lambda *_: {0})
    invoke("clip", "split", ep, "002", "--at", "5", "--no-fill",
           "--revision", state["revision"], "--selection", "-", data=state)
    updated = invoke("edit", "show", ep)
    assert {"002.1", "002.2"} <= set(updated["dropped"])


def test_native_split_rejects_same_revision_stale_words(tmp_path, prepared_guest, monkeypatch):
    monkeypatch.setattr("podcastificator.episode.make_transcriber", lambda *_: FakeTranscriber())
    ep = prepared_guest(tmp_path)
    state = invoke("edit", "show", ep)
    state["clips"]["002"]["words"][0]["t"] = "Previous transcription"
    state["text"]["002"] = {"0": "Corrected"}
    before = (ep / "edit.md").read_bytes()
    raw = sorted((ep / "raw").iterdir())
    args = ["clip", "split", ep, "002", "--at", "5", "--no-fill",
            "--revision", state["revision"], "--selection", "-"]
    for extra in ([], ["--dry-run"]):
        error = invoke(*args, *extra, data=state, exit_code=1)
        assert error["error"]["code"] == "err.split_source_changed"
    assert (ep / "edit.md").read_bytes() == before
    assert sorted((ep / "raw").iterdir()) == raw


def test_edit_apply_rejects_same_revision_stale_words(tmp_path, prepared_guest, monkeypatch):
    monkeypatch.setattr("podcastificator.episode.make_transcriber", lambda *_: FakeTranscriber())
    ep = prepared_guest(tmp_path)
    state = invoke("edit", "show", ep)
    before = (ep / "edit.md").read_bytes()
    state["clips"]["002"]["words"][0]["t"] = "Previous transcription"
    state["text"]["002"] = {"0": "Corrected"}
    error = invoke("edit", "apply", ep, "-", data=state, exit_code=1)
    assert error["error"]["code"] == "err.transcript_changed"
    assert (ep / "edit.md").read_bytes() == before


def test_native_split_rejects_changed_surviving_transcript_after_publish(tmp_path, prepared_guest, monkeypatch):
    from dataclasses import replace
    from podcastificator.prepared import PreparedClips

    monkeypatch.setattr("podcastificator.episode.make_transcriber", lambda *_: FakeTranscriber())
    ep = prepared_guest(tmp_path)
    state = invoke("edit", "show", ep)
    before = (ep / "edit.md").read_bytes()
    raw = {p.name: p.read_bytes() for p in (ep / "raw").iterdir() if p.is_file()}
    original_get = PreparedClips.get

    def changed_words(self, clip, **kwargs):
        result = original_get(self, clip, **kwargs)
        if clip.id == "001" and not kwargs["build"] and (ep / "raw" / "002.1_Guest.wav").exists():
            return replace(result, words=[transcribe.Word(0.1, 0.4, "different", 0)])
        return result

    monkeypatch.setattr(PreparedClips, "get", changed_words)
    error = invoke("clip", "split", ep, "002", "--at", "5", "--no-fill",
                   "--revision", state["revision"], "--selection", "-", data=state, exit_code=1)
    assert error["error"]["code"] == "err.split_source_changed"
    assert (ep / "edit.md").read_bytes() == before
    assert {p.name: p.read_bytes() for p in (ep / "raw").iterdir() if p.is_file()} == raw


def test_manual_word_edit_keeps_cut_and_timestamps(tmp_path, prepared_guest, monkeypatch):
    monkeypatch.setattr("podcastificator.episode.make_transcriber", lambda *_: FakeTranscriber())
    ep = prepared_guest(tmp_path)
    state = invoke("edit", "show", ep)
    clips = state["clips"]
    state["cut"]["002"] = [0]
    state["text"]["002"] = {"0": "Café com leite"}
    original = (ep / "edit.md").read_bytes()
    preview = invoke("edit", "preview", ep, "-", data=state)
    assert "Café com leite" in preview["text"]
    assert (ep / "edit.md").read_bytes() == original
    result = invoke("edit", "apply", ep, "-", data=state)
    saved = invoke("edit", "show", ep)
    assert saved["revision"] == result["revision"]
    assert saved["clips"] == clips
    assert saved["cut"]["002"] == [0]
    assert saved["text"]["002"]["0"] == "Café com leite"
    # Restoring original text must not restore a cut.
    saved["text"]["002"]["0"] = clips["002"]["words"][0]["t"]
    invoke("edit", "apply", ep, "-", data=saved)
    restored = invoke("edit", "show", ep)
    assert restored["clips"] == clips
    assert restored["cut"]["002"] == [0]
    assert not restored["text"].get("002")
