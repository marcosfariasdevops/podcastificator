"""Which URL and which OLLAMA_HOST each operation uses, for every instance the user can choose, with and without an
Ollama binary, in and out of the Flatpak, and with every AI provider. The rule: anything aimed at the app's own
instance first starts it (or fails with the not-running error), and nothing ever reaches 127.0.0.1:11434 unless the
instance chosen is "system"."""
import io
import json
from urllib.parse import urlsplit

import pytest

from podcastificator import contentorder, localai, settings

REAL_SERVE = localai.serve   # conftest replaces it with a no-op for the other tests
SYSTEM = "http://system.test:11434"
OTHER = "http://other.test:8080"
STARTED = "http://127.0.0.1:5555"      # where our own instance answers once it runs
DEFAULT_OLLAMA = "127.0.0.1:11434"     # what the ollama CLI uses without OLLAMA_HOST


class Reply(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class Rig:
    """Records every HTTP call, every started process and every command, and answers like an Ollama without models."""

    def __init__(self, monkeypatch, binary: bool, flatpak: bool):
        self.http, self.popen, self.cli, self.installed = [], [], [], []
        self.have = binary
        self.models = []   # what the instance lists
        monkeypatch.setattr(localai, "serve", REAL_SERVE)
        monkeypatch.setattr(localai, "FLATPAK", flatpak)
        monkeypatch.setattr(localai, "binary", lambda: "/x/ollama" if self.have else None)
        monkeypatch.setattr(localai.time, "sleep", lambda s: None)
        monkeypatch.setattr(localai.shutil, "which", lambda n: "/usr/bin/dnf" if n == "dnf" else None)
        monkeypatch.setattr(localai, "fetch", lambda log=print: self._install("fetch"))
        monkeypatch.setattr(localai, "_free_port", lambda: 5555)
        rig = self

        class Proc:
            returncode = None

            def __init__(self, cmd, env=None, **kw):
                rig.popen.append((cmd, env))

            def poll(self):
                return None

        monkeypatch.setattr(localai.subprocess, "Popen", Proc)
        monkeypatch.setattr(localai, "PROC", None)
        monkeypatch.setattr(localai, "OWN_FOLDER", None)

        def urlopen(req, timeout=None):
            url = req if isinstance(req, str) else req.full_url
            rig.http.append(url)
            path = urlsplit(url).path
            if path == "/api/tags":
                return Reply(json.dumps({"models": [{"name": n, "size": 1} for n in rig.models]}).encode())
            if path == "/api/pull":
                return Reply(b'{"status": "success"}\n')
            return Reply(b'{"version": "0.99"}')

        monkeypatch.setattr(localai.urllib.request, "urlopen", urlopen)

    def _install(self, how):
        self.installed.append(how)
        self.have = True

    def run(self, cmd, check=False, env=None):
        if cmd[0] == "sudo" or cmd[0] == "sh":
            return self._install(cmd[0])
        self.cli.append((cmd, env))

    def hosts(self) -> set[str]:
        return {urlsplit(u).netloc for u in self.http}


INSTANCES = ["own-not-started", "own-running", "system", "url"]
OPS = ["install", "pull_model", "remove_model", "models", "test"]


def arrange(monkeypatch, instance, rig):
    """The instance chosen, and where it answers."""
    monkeypatch.setattr(settings, "SYSTEM_OLLAMA", SYSTEM)
    if instance == "system":
        settings.save({"ollama": "system"})
    elif instance == "url":
        settings.save({"ollama": OTHER})
    elif instance == "own-running":
        monkeypatch.setattr(contentorder, "OLLAMA", STARTED)
        monkeypatch.setattr(localai, "PROC", type("P", (), {"poll": lambda self: None})())
        monkeypatch.setattr(localai, "OWN_FOLDER", "/models/own")
    else:
        monkeypatch.setattr(contentorder, "OLLAMA", None)


def operate(op, rig):
    if op == "install":
        return localai.install(lambda m: None, run=rig.run)
    if op == "pull_model":
        return localai.pull_model("phi4:14b", lambda m: None)
    if op == "remove_model":
        settings.save({"ollama_pulled": {localai.instance_key(): ["phi4:14b"]}})
        rig.models = ["phi4:14b"]
        return localai.remove_model("phi4:14b")
    if op == "models":
        return localai.models()
    return localai.test()


@pytest.fixture(autouse=True)
def real_check(monkeypatch):
    monkeypatch.setattr(contentorder, "llm_unavailable", lambda: pytest.fail("the provider's reason decides about Ollama"))


@pytest.mark.parametrize("provider", ["ollama", "anthropic-no-key", "anthropic-key"])
@pytest.mark.parametrize("flatpak", [False, True], ids=["host", "flatpak"])
@pytest.mark.parametrize("binary", [True, False], ids=["binary", "no-binary"])
@pytest.mark.parametrize("instance", INSTANCES)
@pytest.mark.parametrize("op", OPS)
def test_every_operation_reaches_the_instance_chosen_and_never_the_default_one(monkeypatch, op, instance, binary, flatpak,
                                                                              provider):
    if provider != "ollama":
        monkeypatch.setenv("PODCASTIFICATOR_AI", "anthropic")
    if provider == "anthropic-key":
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-x")
    rig = Rig(monkeypatch, binary, flatpak)
    arrange(monkeypatch, instance, rig)
    own = instance.startswith("own")
    started = instance == "own-running"
    reads = op in ("models", "test")

    if own and not started and reads:                     # looking never starts anything, and never guesses a host
        try:
            result = operate(op, rig)
            assert result["ok"] is False
        except RuntimeError as e:
            assert str(e) == localai.NOT_RUNNING
        assert rig.http == [] and rig.popen == []
        return
    if own and not started and not binary and op != "install":   # nothing installed: cannot be started
        with pytest.raises(RuntimeError) as e:
            operate(op, rig)
        assert str(e.value) == localai.NOT_RUNNING and rig.http == [] and rig.popen == [] and rig.cli == []
        return

    operate(op, rig)

    expect = {"own-not-started": "127.0.0.1:5555", "own-running": "127.0.0.1:5555",
              "system": "system.test:11434", "url": "other.test:8080"}[instance]
    assert rig.hosts() <= {expect} and rig.hosts()                  # every HTTP call went to the one instance
    assert DEFAULT_OLLAMA not in rig.hosts()
    for cmd, env in rig.cli + rig.popen:                            # every ollama command is pointed at ours
        assert own and env["OLLAMA_HOST"] == "127.0.0.1:5555"
    if own and not started:
        assert len(rig.popen) == 1 and rig.popen[0][0][1:] == ["serve"]   # started first, once
    else:
        assert rig.popen == []
    if not own:
        assert rig.cli == [] and rig.installed == []                 # nothing installed or run for someone else's Ollama
    if op == "install" and own and not binary:
        assert rig.installed == (["fetch"] if flatpak else ["sudo"])
    if op != "install" or not own:
        assert rig.cli == []
    if op == "install" and own:                                      # the model is missing: pulled by our ollama
        assert [c[0][1:] for c in rig.cli] == [["pull", contentorder.model()]]
        assert contentorder.OLLAMA in (STARTED, "http://127.0.0.1:5555")


def test_the_own_instance_cli_environment_never_lacks_the_host(monkeypatch):
    Rig(monkeypatch, True, False)
    monkeypatch.setattr(contentorder, "OLLAMA", None)
    with pytest.raises(RuntimeError, match="ollama not running"):
        localai._env()                                                # no silent fallback to 127.0.0.1:11434
    assert localai.own_folder()                                       # the folder needs no running instance


def test_serve_waits_for_ollama_to_answer_not_for_the_provider(monkeypatch):
    rig = Rig(monkeypatch, True, False)
    monkeypatch.setattr(contentorder, "OLLAMA", None)
    monkeypatch.setenv("PODCASTIFICATOR_AI", "anthropic")            # a provider that is "unavailable" for another reason
    answers = iter([localai.NOT_RUNNING, localai.NOT_RUNNING, None])
    monkeypatch.setattr(contentorder, "ollama_unavailable", lambda: next(answers))
    localai.serve(lambda m: None)
    assert next(answers, "drained") == "drained" and len(rig.popen) == 1   # it checked until Ollama answered


def test_serve_refuses_when_another_instance_is_chosen(monkeypatch):
    rig = Rig(monkeypatch, True, False)
    settings.save({"ollama": "system"})
    with pytest.raises(RuntimeError, match="another instance"):
        localai.serve(lambda m: None)
    assert rig.popen == []
