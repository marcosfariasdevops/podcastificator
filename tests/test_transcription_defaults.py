"""Settings → Transcription: the default Whisper model and language, language detection, and the models on disk."""
import json
import pytest

from podcastificator import config, settings, transcribe, whispermodels
from podcastificator.transcribe import Whisper


def fake_model(name, size=1000):
    snap = whispermodels.folder(name) / "snapshots" / "abc"
    snap.mkdir(parents=True)
    (snap / "model.bin").write_bytes(b"x" * size)
    return snap


def test_a_formats_file_is_read_over_the_built_in_defaults_not_the_settings(tmp_path):
    f = tmp_path / "f.yaml"
    f.write_text("name: F\n")
    settings.save({"language": "auto", "whisper_model": "medium"})   # existing episodes must not turn outdated
    fmt = config.load_format(f)
    assert (fmt.language, fmt.transcription.model) == ("pt", "small")
    d = config.defaults()
    assert (d["language"], d["transcription"]["model"]) == ("auto", "medium")


def test_a_hand_edited_bad_setting_is_ignored_by_the_defaults():
    settings.FILE.parent.mkdir(parents=True)
    settings.FILE.write_text(json.dumps({"language": "<b>", "whisper_model": "huge"}))
    d = config.defaults()
    assert (d["language"], d["transcription"]["model"]) == ("pt", "small")


def test_a_formats_own_model_and_language_win(tmp_path):
    settings.save({"language": "en", "whisper_model": "tiny"})
    f = tmp_path / "f.yaml"
    f.write_text("name: F\nlanguage: es\ntranscription: {model: base}\n")
    fmt = config.load_format(f)
    assert (fmt.language, fmt.transcription.model, fmt.transcription.compute_type) == ("es", "base", "int8")


@pytest.mark.parametrize("change, msg", [
    ({"whisper_model": "huge"}, "not one of tiny, base"),
    ({"language": "português"}, "not a language code"),
    ({"language": 3}, "not a language code"),
    ({"language": "zz"}, "not a language code"),
])
def test_a_bad_transcription_setting_is_refused(change, msg):
    with pytest.raises(ValueError, match=msg):
        settings.save(change)
    assert not settings.FILE.exists()


def test_a_language_is_kept_lowercase_and_null_restores_it():
    settings.save({"language": " EN "})
    assert settings.load()["language"] == "en"
    settings.save({"language": None})
    assert settings.load()["language"] is None


class FakeModel:
    def __init__(self):
        self.languages = []

    def transcribe(self, x, language, **kw):
        self.languages.append(language)
        return iter(()), None


def test_auto_leaves_the_language_to_whisper_to_detect(monkeypatch):
    model = FakeModel()
    monkeypatch.setattr(transcribe, "_model", lambda *a: model)
    monkeypatch.setattr(transcribe.audio, "load", lambda wav, sr: [0.0])
    Whisper("auto", "small", "int8")("x.wav", None)
    Whisper("en", "small", "int8")("x.wav", None)
    assert model.languages == [None, "en"]
    assert Whisper("auto", "small", "int8").key != Whisper("pt", "small", "int8").key


def test_models_on_disk_are_listed_with_their_size_and_removed():
    assert [m["bytes"] for m in whispermodels.status()["models"]] == [None] * 5
    fake_model("small", 1234)
    partial = whispermodels.folder("tiny") / "blobs"
    partial.mkdir(parents=True)
    (partial / "x.incomplete").write_bytes(b"x")   # a download that never finished is not a model
    sizes = {m["name"]: m["bytes"] for m in whispermodels.status()["models"]}
    assert sizes["small"] == 1234 and sizes["tiny"] is None
    assert whispermodels.remove("small") == 1234
    assert not whispermodels.folder("small").exists() and whispermodels.remove("small") == 0
    with pytest.raises(ValueError, match="no Whisper model"):
        whispermodels.remove("../../etc")


def test_removing_a_model_forgets_the_one_loaded_in_memory(monkeypatch):
    cleared = []
    monkeypatch.setattr(transcribe, "_model", type("M", (), {"cache_clear": lambda self: cleared.append(1)})())
    whispermodels.remove("base")
    assert cleared == [1]


def test_a_model_that_cannot_be_deleted_is_not_reported_freed(monkeypatch):
    fake_model("tiny", 10)
    monkeypatch.setattr(whispermodels.shutil, "rmtree", lambda d: (_ for _ in ()).throw(PermissionError("read-only")))
    with pytest.raises(OSError):
        whispermodels.remove("tiny")


def test_a_file_that_vanishes_while_measuring_is_skipped(monkeypatch):
    snap = fake_model("base", 100)
    (snap / "gone").write_bytes(b"y")
    real = type(snap).stat
    monkeypatch.setattr(type(snap), "stat", lambda self, **kw: (_ for _ in ()).throw(FileNotFoundError()) if self.name == "gone" else real(self, **kw))
    assert whispermodels.downloaded("base") == 100
