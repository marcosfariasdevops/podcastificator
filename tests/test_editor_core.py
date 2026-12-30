"""Drive editing and jobs directly, including cancellation during real pipeline stages."""

import subprocess
import sys
import threading

import pytest

from podcastificator import audio, jobs
from podcastificator.editor import Busy, Conflict, Editor, start_prepare
from podcastificator.episode import Episode, cut_list
from test_prepared import FakeTranscriber


@pytest.fixture
def session(tmp_path, prepared_guest):
    return Editor.open(Episode.open(prepared_guest(tmp_path)), FakeTranscriber())


def test_import_without_gui():
    subprocess.run([sys.executable, "-c", """
import sys
from podcastificator.editor import Editor
assert 'podcastificator.webui' not in sys.modules
assert 'gi' not in sys.modules
assert 'http.server' not in sys.modules
"""], check=True)


def test_edit_undo_and_restore_leave_render_unchanged(session):
    ed = session
    before = ed.edit_md.read_bytes()
    state = ed.state()
    ep = ed.episode
    ep.out.mkdir(exist_ok=True)
    render = ep.out / "demo-v1.mp3"
    render.write_bytes(b"old audio")
    cut_list(render).write_bytes(before)
    sel = ed.selection({**state, "text": {"001": {"0": "Cuité"}}})
    assert "Cuité" in ed.preview(sel)["text"]
    v2 = ed.save(sel, state["version"])
    with pytest.raises(Conflict):
        ed.undo(state["version"])
    v1 = ed.undo(v2)
    assert ed.edit_md.read_bytes() == before
    assert ed.undo(v1) == v2
    with pytest.raises(Conflict):
        ed.restore(render.name, v1)
    ed.restore(render.name, v2)
    assert not ed.selection().text
    assert render.read_bytes() == b"old audio"
    assert cut_list(render).read_bytes() == before


def test_independent_editors_only_one_writer_per_version(session):
    other = Editor.open(Episode.open(session.episode.root), FakeTranscriber())
    version = session.state()["version"]
    barrier = threading.Barrier(2)
    results = []

    def save(editor, cid):
        selection = editor.selection()
        selection.dropped.add(cid)
        barrier.wait(timeout=5)
        try:
            editor.save(selection, version)
            results.append("saved")
        except Conflict:
            results.append("conflict")

    threads = [threading.Thread(target=save, args=pair) for pair in [(session, "001"), (other, "002")]]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert sorted(results) == ["conflict", "saved"]


def test_cancel_ai_stops_after_current_request(session):
    asking, resume, done = threading.Event(), threading.Event(), threading.Event()
    calls = []

    def ask(prompt):
        calls.append(prompt)
        asking.set()
        assert resume.wait(10)
        return "[]"

    session.on_done = lambda job: done.set()
    session.retakes(session.selection(), ask=ask)
    job = session.job
    assert asking.wait(10)
    assert job.dump()["log"] and job.cancel()
    assert job.dump()["cancelling"]
    resume.set()
    assert done.wait(10)
    assert job.cancelled and job.done and job.result is None and not job.cancel()
    assert len(calls) == 1
    assert not session._busy.locked()


def test_cancel_preparation_before_overwriting_edit(session, monkeypatch):
    started, resume, done = threading.Event(), threading.Event(), threading.Event()
    ep = session.episode
    before = ep.edit_md.read_bytes()
    original = ep.prepared

    def delayed(*args, **kwargs):
        started.set()
        assert resume.wait(10)
        return original(*args, **kwargs)

    monkeypatch.setattr(ep, "prepared", delayed)
    session.on_done = lambda job: done.set()
    session.prepare(session.state()["version"], reset_edit=True)
    assert started.wait(10)
    with pytest.raises(Busy):
        start_prepare(ep)
    assert session.job.cancel()
    resume.set()
    assert done.wait(10)
    assert session.job.cancelled and ep.edit_md.read_bytes() == before
    done.clear()
    job = start_prepare(ep, session.transcriber, on_done=lambda job: done.set())
    assert done.wait(15) and job.error is None and job.done


def test_cancel_render_before_mastering(session, monkeypatch):
    started, resume, done = threading.Event(), threading.Event(), threading.Event()
    original = audio.save_wav

    def pause(track, path):
        original(track, path)
        started.set()
        assert resume.wait(10)

    monkeypatch.setattr(audio, "save_wav", pause)
    session.on_done = lambda job: done.set()
    session.render(session.state()["version"])
    assert started.wait(20)
    assert session.job.cancel()
    resume.set()
    assert done.wait(10)
    assert session.job.cancelled and not session.renders()
    assert not (session.episode.work / "_mix.wav").exists()


def test_final_publication_refuses_cancel():
    job = jobs.Job(1, "render")
    lock = threading.Lock()
    lock.acquire()
    done = threading.Event()

    def work(log):
        jobs.checkpoint(final=True)
        assert not job.cancel()
        return {"name": "episode"}

    job.start(work, lock, on_done=lambda job: done.set())
    assert done.wait(5)
    assert job.result == {"name": "episode"} and not job.cancelled


def test_reset_does_not_overwrite_external_edits_during_preparation(session, monkeypatch):
    ep = session.episode
    done = threading.Event()
    original = ep.prepared
    changed = ep.edit_md.read_text() + "\nExternal edit\n"

    def edit_during_prepare(*args, **kwargs):
        ep.edit_md.write_text(changed)
        return original(*args, **kwargs)

    monkeypatch.setattr(ep, "prepared", edit_during_prepare)
    session.on_done = lambda job: done.set()
    session.prepare(session.state()["version"], reset_edit=True)
    assert done.wait(15)
    assert session.job.error and "changed" in session.job.error
    assert ep.edit_md.read_text() == changed


def test_cancel_during_enhancement_leaves_existing_episode_reopenable(session, monkeypatch):
    started, resume, done = threading.Event(), threading.Event(), threading.Event()
    original = audio.enhance
    rebuilt = []

    def enhance(src, dst, chain):
        rebuilt.append(src)
        started.set()
        assert resume.wait(10)
        original(src, dst, chain)

    monkeypatch.setattr(audio, "enhance", enhance)
    session.on_done = lambda job: done.set()
    before = session.edit_md.read_bytes()
    session.prepare(session.state()["version"], rebuild=True, reset_edit=True)
    assert started.wait(20)
    assert session.job.cancel()
    resume.set()
    assert done.wait(30)
    assert session.job.cancelled and len(rebuilt) == 1
    assert session.edit_md.read_bytes() == before
    reopened = Editor.open(Episode.open(session.episode.root), FakeTranscriber())
    assert set(reopened.sources) == set(session.sources)
