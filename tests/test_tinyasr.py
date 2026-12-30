import hashlib
import io
from types import SimpleNamespace

import numpy as np
import pytest

from podcastificator import tinymodels as packs, transcribe as tr


def test_language_packs():
    assert len(packs.FILES) == 38
    assert len(packs.PACKS) == 73
    for code in ("pt-BR", "en", "es", "it", "auto"):
        assert packs.resolve(code)[0] == packs.DEFAULT
    assert packs.resolve("fr") == ("fr-de", "fr")
    assert packs.resolve("zh-HK") == ("yue", "yue")
    assert packs.resolve("fa") == ("fa", "fa")
    with pytest.raises(ValueError):
        packs.resolve("../bad")


def test_verified_shared_download(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    data = b"test"
    calls = []
    monkeypatch.setitem(packs.FILES, packs.DEFAULT, ("pack.gz", len(data), hashlib.sha256(data).hexdigest()))
    monkeypatch.setattr(packs, "urlopen", lambda url, timeout: calls.append(url) or io.BytesIO(data))
    path = packs.fetch(packs.PACKS["pt"])
    assert packs.fetch(packs.PACKS["en"]) == path
    assert calls == [packs.BASE + "pack.gz"]
    path.write_bytes(b"oops")
    assert packs.fetch(packs.DEFAULT).read_bytes() == data
    assert len(calls) == 2
    with pytest.raises(OSError):
        packs.fetch("ja")
    assert list(path.parent.iterdir()) == [path]


@pytest.mark.parametrize("language,pack,codes", [("auto", packs.DEFAULT, ["pt", "en"]), ("de", "fr-de", ["de"])])
def test_edit_words(monkeypatch, language, pack, codes):
    monkeypatch.setattr(packs, "find_spec", lambda name: True)

    def decode(chunks, languages):
        assert languages == codes
        assert list(map(len, chunks)) == [64000, 4]
        return [("en", [("Hello", .1, .3, False), ("!", .3, .4, True)]), ("en", [("Yes", .5, .8, False)])]

    def model(name):
        assert name == pack
        return SimpleNamespace(_native=SimpleNamespace(transcribe=decode))

    monkeypatch.setattr(tr, "_tiny_model", model)
    monkeypatch.setattr(tr.audio, "load", lambda path, rate: np.zeros(rate + 1, dtype=np.float32))
    engine = tr.make_transcriber(language, "tinyasr", "int8")
    assert engine.key != tr.make_transcriber(language, "small", "int8").key
    assert engine(None, None) == [tr.Word(.1, .3, " Hello", 0), tr.Word(.3, .4, "!", 0), tr.Word(.5, .8, " Yes", 1)]
