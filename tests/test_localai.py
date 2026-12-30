from podcastificator import localai, settings

_REAL_SERVE = localai.serve   # before conftest's autouse fixture stubs it


def _tty(monkeypatch, tmp_path, tty=True):
    monkeypatch.setattr(localai.sys.stdin, "isatty", lambda: tty, raising=False)


def test_not_interactive_never_asks(monkeypatch, tmp_path):
    _tty(monkeypatch, tmp_path, tty=False)
    localai.first_run(lambda q: 1 / 0)
    assert settings.get("local_ai") is None


def test_no_is_remembered_and_installs_nothing(monkeypatch, tmp_path):
    _tty(monkeypatch, tmp_path)
    monkeypatch.setattr(localai, "install", lambda *a: 1 / 0)
    localai.first_run(lambda q: False, log=lambda m: None)
    assert settings.get("local_ai") == "no"
    localai.first_run(lambda q: 1 / 0)   # asked only once


def test_yes_installs_and_failure_asks_again(monkeypatch, tmp_path):
    _tty(monkeypatch, tmp_path)
    def fail(*a):
        raise RuntimeError("boom")
    monkeypatch.setattr(localai, "install", fail)
    localai.first_run(lambda q: True, log=lambda m: None)
    assert settings.get("local_ai") is None
    monkeypatch.setattr(localai, "install", lambda *a: None)
    localai.first_run(lambda q: True, log=lambda m: None)
    assert settings.get("local_ai") == "yes"


def test_start_reruns_setup_in_background(monkeypatch, tmp_path):
    import time
    _tty(monkeypatch, tmp_path)
    monkeypatch.setattr(localai.contentorder, "llm_unavailable", lambda: "ollama not running (ollama serve)")
    monkeypatch.setattr(localai, "install", lambda log: log("installed"))
    assert localai.start()["running"]
    for _ in range(100):
        if not localai.JOB["running"]:
            break
        time.sleep(0.02)
    assert "installed" in localai.status()["log"] and settings.get("local_ai") == "yes"


def test_ensure_starts_an_installed_but_stopped_ollama(monkeypatch):
    state = {"reason": localai.NOT_RUNNING}
    monkeypatch.setattr(localai.contentorder, "llm_unavailable", lambda: state["reason"])
    monkeypatch.setattr(localai, "serve", lambda log: state.update(reason=None))
    monkeypatch.setattr(localai.shutil, "which", lambda name: None)
    assert localai.ensure(lambda m: None) == localai.NOT_RUNNING     # not installed: nothing to start
    monkeypatch.setattr(localai.shutil, "which", lambda name: "/usr/bin/ollama")
    assert localai.startable(localai.NOT_RUNNING) and not localai.startable("model not pulled")
    assert localai.ensure(lambda m: None) is None


def _tarball(tmp_path, names):
    import io
    import tarfile
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name in names:
            data = b"#!/bin/sh\n"
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    f = tmp_path / "ollama.tar"
    f.write_bytes(buf.getvalue())
    return f.as_uri()


def test_fetch_unpacks_the_release_into_the_data_folder_and_keeps_pulled_models(monkeypatch, tmp_path):
    own = tmp_path / "data/ollama"
    (own / "models/blobs").mkdir(parents=True)
    monkeypatch.setattr(localai, "OWN", own)
    monkeypatch.setattr(localai.shutil, "which", lambda name: None)
    url = _tarball(tmp_path, ["bin/ollama", "lib/ollama/libggml.so"])
    logs = []
    exe = localai.fetch(logs.append, url=url, unzstd=lambda raw: raw)
    assert exe == own / "bin/ollama" and exe.stat().st_mode & 0o111
    assert (own / "lib/ollama/libggml.so").is_file() and (own / "models/blobs").is_dir()
    assert localai.binary() == str(exe)
    assert logs[-1] == "Downloading Ollama... 100%"


def test_fetch_refuses_an_archive_without_ollama(monkeypatch, tmp_path):
    import pytest
    monkeypatch.setattr(localai, "OWN", tmp_path / "ollama")
    with pytest.raises(RuntimeError, match="no bin/ollama"):
        localai.fetch(lambda m: None, url=_tarball(tmp_path, ["README"]), unzstd=lambda raw: raw)
    assert not (tmp_path / "ollama").exists()


def test_in_the_flatpak_install_fetches_and_models_stay_in_the_sandbox(monkeypatch, tmp_path):
    monkeypatch.setattr(localai, "FLATPAK", True)
    monkeypatch.setattr(localai, "OWN", tmp_path / "ollama")
    monkeypatch.setattr(localai.shutil, "which", lambda name: None)
    monkeypatch.setattr(localai, "models_dir", lambda: None)
    monkeypatch.setattr(localai.contentorder, "OLLAMA", "http://127.0.0.1:1")
    monkeypatch.setattr(localai.contentorder, "ollama_unavailable", lambda: "model not pulled")   # Ollama answers
    fetched, ran = [], []

    def fake_fetch(log):
        fetched.append(1)
        (tmp_path / "ollama/bin").mkdir(parents=True)
        (tmp_path / "ollama/bin/ollama").write_text("")

    monkeypatch.setattr(localai, "fetch", fake_fetch)
    localai.install(lambda m: None, run=lambda cmd, **kw: ran.append((cmd, kw["env"]["OLLAMA_MODELS"])))
    assert fetched == [1]
    assert ran == [([str(tmp_path / "ollama/bin/ollama"), "pull", localai.contentorder.MODEL], str(tmp_path / "ollama/models"))]


def test_first_run_does_not_ask_while_the_ai_is_off(monkeypatch, tmp_path):
    _tty(monkeypatch, tmp_path)
    settings.save({"ai_on": False})
    localai.first_run(lambda q: 1 / 0)
    assert settings.get("local_ai") is None


def test_two_callers_start_one_ollama_serve(monkeypatch):
    import threading
    import time
    real_sleep = time.sleep
    started = []

    class Proc:
        returncode = None

        def poll(self):
            return None

    def popen(*a, **k):
        started.append(1)
        threading.Timer(0.05, up.append, [1]).start()   # answers a moment after it started
        return Proc()

    up = []
    monkeypatch.setattr(localai.subprocess, "Popen", popen)
    monkeypatch.setattr(localai, "PROC", None)
    monkeypatch.setattr(localai, "binary", lambda: "/x/ollama")
    monkeypatch.setattr(localai.time, "sleep", lambda s: real_sleep(0.05))
    monkeypatch.setattr(localai.contentorder, "own_instance", lambda: True)
    monkeypatch.setattr(localai.contentorder, "ollama_unavailable", lambda: None if up else localai.NOT_RUNNING)
    monkeypatch.setattr(localai.contentorder, "OLLAMA", None)   # serve() sets these two; keep them out of later tests
    monkeypatch.setattr(localai, "OWN_FOLDER", None)
    ts = [threading.Thread(target=_REAL_SERVE, args=(lambda m: None,)) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert started == [1]


def test_desktop_does_not_run_linux_installer(monkeypatch):
    import pytest

    monkeypatch.setattr(localai.contentorder, "own_instance", lambda: True)
    monkeypatch.setattr(localai, "binary", lambda: None)
    for system in ("darwin", "win32"):
        monkeypatch.setattr(localai.sys, "platform", system)
        with pytest.raises(localai.i18n.Failed, match="Install Ollama"):
            localai.install(run=lambda *a, **kw: pytest.fail("unexpected installer"))
