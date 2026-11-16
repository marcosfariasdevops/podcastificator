from podcastifiator import localai


def _tty(monkeypatch, tmp_path, tty=True):
    monkeypatch.setattr(localai, "MARKER", tmp_path / "local-ai")
    monkeypatch.setattr(localai.sys.stdin, "isatty", lambda: tty, raising=False)


def test_not_interactive_never_asks(monkeypatch, tmp_path):
    _tty(monkeypatch, tmp_path, tty=False)
    localai.first_run(lambda q: 1 / 0)
    assert not localai.MARKER.exists()


def test_no_is_remembered_and_installs_nothing(monkeypatch, tmp_path):
    _tty(monkeypatch, tmp_path)
    monkeypatch.setattr(localai, "install", lambda *a: 1 / 0)
    localai.first_run(lambda q: False, log=lambda m: None)
    assert localai.MARKER.read_text() == "no\n"
    localai.first_run(lambda q: 1 / 0)   # asked only once


def test_yes_installs_and_failure_asks_again(monkeypatch, tmp_path):
    _tty(monkeypatch, tmp_path)
    def fail(*a):
        raise RuntimeError("boom")
    monkeypatch.setattr(localai, "install", fail)
    localai.first_run(lambda q: True, log=lambda m: None)
    assert not localai.MARKER.exists()
    monkeypatch.setattr(localai, "install", lambda *a: None)
    localai.first_run(lambda q: True, log=lambda m: None)
    assert localai.MARKER.read_text() == "yes\n"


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
    assert "installed" in localai.status()["log"] and localai.MARKER.read_text() == "yes\n"
