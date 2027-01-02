import json

from typer.testing import CliRunner

from podcastificator import cli, config, prompts, settings


def invoke(*args, data=None, exit_code=0):
    result = CliRunner().invoke(cli.app, [*args, "--json"], input=json.dumps(data) if data is not None else None)
    assert result.exit_code == exit_code, (result.output, result.exception)
    return json.loads(result.stdout)


def test_format_round_trip_and_conflict():
    new = invoke("format", "template")
    assert new["revision"] is None
    raw = """# comment remains
name: Ciência
language: en
vocabulary: "sample, vocabulary"
transcription:
  model: medium
  compute_type: int8
ai:
  prompts:
    names: Keep custom names.
"""
    payload = {"yaml": raw, "revision": None}
    saved = invoke("format", "save", "science", "-", data=payload)
    path = config.formats_dir() / "science.yaml"
    assert path.read_bytes() == raw.encode()
    assert invoke("format", "show", "science") == saved
    fmt = config.load_format("science")
    assert fmt.language == "en" and fmt.vocabulary == "sample, vocabulary"
    assert fmt.transcription.model == "medium" and fmt.prompts["names"] == "Keep custom names."
    invoke("format", "save", "science", "-", data=payload, exit_code=1)
    modified = raw + "\n# external edit\n"
    path.write_bytes(modified.encode())
    invoke("format", "save", "science", "-", data={"yaml": raw, "revision": saved["revision"]}, exit_code=1)
    assert path.read_bytes() == modified.encode()
    current = invoke("format", "show", "science")
    invoke("format", "save", "science", "-", data={"yaml": "unknown: value", "revision": current["revision"]}, exit_code=1)
    assert path.read_bytes() == modified.encode()
    updated = invoke("format", "save", "science", "-", data={"yaml": raw, "revision": current["revision"]})
    assert updated["revision"] == saved["revision"]


def test_format_path_traversal():
    invoke("format", "show", "../outside", exit_code=1)
    invoke("format", "save", "../outside", "-", data={"yaml": "name: Test", "revision": None}, exit_code=1)


def test_instruction_read_change_reset_preserve_other_settings():
    settings.save({"ai_prompts": {"order": "Existing order instruction."}, "language": "en"})
    old = invoke("ai", "instruction", "names")
    assert old["instruction"] == old["default"] == prompts.DEFAULTS["names"]
    assert not old["custom"]
    current = invoke("ai", "save-instruction", "names", "-", data={"instruction": "Keep names.", "revision": old["revision"]})
    assert current["custom"] and current["instruction"] == "Keep names."
    invoke("ai", "save-instruction", "names", "-", data={"instruction": "Another.", "revision": old["revision"]}, exit_code=1)
    invoke("ai", "save-instruction", "names", "-", data={"instruction": " " * 3, "revision": current["revision"]}, exit_code=1)
    reset = invoke("ai", "save-instruction", "names", "-", data={"instruction": None, "revision": current["revision"]})
    assert reset["instruction"] == prompts.DEFAULTS["names"] and not reset["custom"]
    assert settings.load()["ai_prompts"] == {"order": "Existing order instruction."}
    assert settings.get("language") == "en"


def test_legacy_dotted_id_and_link_rejection(tmp_path):
    raw = "name: Old show\n"
    path = config.formats_dir() / "old.show.yaml"
    path.write_text(raw, encoding="utf-8")
    loaded = invoke("format", "show", "old.show")
    assert loaded["yaml"] == raw
    invoke("format", "save", "old.show", "-", data={"yaml": raw + "# edit\n", "revision": loaded["revision"]})
    assert path.read_text(encoding="utf-8") == raw + "# edit\n"
    for invalid in ("CON", "nul.file", "a" * 101, "../unsafe"):
        invoke("format", "save", invalid, "-", data={"yaml": raw, "revision": None}, exit_code=1)
    outside = tmp_path / "outside.yaml"
    outside.write_text(raw, encoding="utf-8")
    linked = config.formats_dir() / "linked.yaml"
    linked.symlink_to(outside)
    invoke("format", "show", "linked", exit_code=1)
    invoke("format", "save", "linked", "-", data={"yaml": "name: Other", "revision": None}, exit_code=1)
    assert outside.read_text(encoding="utf-8") == raw


def test_invalid_format_values_preserve_existing_bytes():
    raw = "name: Unicode Ciência\n"
    saved = invoke("format", "save", "safe", "-", data={"yaml": raw, "revision": None})
    path = config.formats_dir() / "safe.yaml"
    for invalid in (
        "max_duration: nope", "max_duration: -.inf", "max_duration: 0",
        "transcription: {compute_type: [int8]}", "transcription: {compute_type: bogus}",
        "transcription: {model: nonexistent-not-a-model}", "language: nonsense",
        "output: {sample_rate: -1}", "output: {channels: 0}", "output: {loudness: .nan}",
        "output: {bitrate: bogus}", "edit: {gap: .nan}", "edit: {pad: true}",
        "check: {silence_min: .inf}",
    ):
        result = invoke("format", "save", "safe", "-", data={"yaml": raw + invalid + "\n", "revision": saved["revision"]}, exit_code=1)
        assert result["error"]["code"] == "err.format_yaml", invalid
        assert path.read_bytes() == raw.encode()
    assert config.load_format("safe").name == "Unicode Ciência"


def test_existing_custom_model_can_be_kept():
    raw = "name: Custom\ntranscription: {model: custom/model}\n"
    path = config.formats_dir() / "custom.yaml"
    path.write_text(raw, encoding="utf-8")
    loaded = invoke("format", "show", "custom")
    invoke("format", "save", "custom", "-", data={"yaml": raw + "vocabulary: new\n", "revision": loaded["revision"]})
    assert config.load_format("custom").transcription.model == "custom/model"


# The first process pauses at publication while holding the writer lock. The
# second announces its lock attempt; only after that does the test release the
# first. This is not relying on the scheduler to hit a small race window.
def _racing_writers(owner, write_name, run_first, run_second):
    import multiprocessing
    from contextlib import contextmanager

    import pytest

    if "fork" not in multiprocessing.get_all_start_methods():
        pytest.skip("process isolation test uses fork")
    ctx = multiprocessing.get_context("fork")
    publishing, attempted, release = ctx.Event(), ctx.Event(), ctx.Event()
    output = ctx.Queue()

    def first():
        write = getattr(owner, write_name)

        def delayed(*args, **kwargs):
            publishing.set()
            assert release.wait(10)
            return write(*args, **kwargs)

        setattr(owner, write_name, delayed)
        output.put(("first", run_first()))

    def second():
        lock = owner.locked

        @contextmanager
        def observed(path):
            attempted.set()
            with lock(path):
                yield

        owner.locked = observed
        output.put(("second", run_second()))

    p1, p2 = ctx.Process(target=first), ctx.Process(target=second)
    p1.start()
    try:
        assert publishing.wait(10)
        p2.start()
        assert attempted.wait(10)
        release.set()
        p1.join(10)
        p2.join(10)
        assert p1.exitcode == p2.exitcode == 0
        return dict(output.get(timeout=5) for _ in range(2))
    finally:
        release.set()
        for process in (p1, p2):
            if process.pid is not None and process.is_alive():
                process.terminate()
                process.join()


def test_concurrent_format_save_is_revision_checked_under_lock():
    raw = "name: Concurrent\n"
    saved = invoke("format", "save", "race", "-", data={"yaml": raw, "revision": None})
    rev = saved["revision"]

    def first():
        return invoke("format", "save", "race", "-", data={"yaml": raw + "# first\n", "revision": rev})

    def second():
        return invoke("format", "save", "race", "-", data={"yaml": raw + "# second\n", "revision": rev}, exit_code=1)

    result = _racing_writers(config, "publish_format", first, second)
    assert result["second"]["error"]["code"] == "err.format_conflict"
    assert invoke("format", "show", "race")["yaml"] == raw + "# first\n"


def test_concurrent_same_instruction_rejects_stale_revision():
    rev = invoke("ai", "instruction", "names")["revision"]

    def first():
        return invoke("ai", "save-instruction", "names", "-", data={"instruction": "First.", "revision": rev})

    def second():
        return invoke("ai", "save-instruction", "names", "-", data={"instruction": "Second.", "revision": rev}, exit_code=1)

    result = _racing_writers(settings, "_write", first, second)
    assert result["second"]["error"]["code"] == "err.instruction_conflict"
    assert settings.ai_prompt("names") == "First."


def test_concurrent_different_instruction_saves_preserve_both():
    names = invoke("ai", "instruction", "names")["revision"]
    topics = invoke("ai", "instruction", "topics")["revision"]
    settings.save({"language": "en"})

    def first():
        return invoke("ai", "save-instruction", "names", "-", data={"instruction": "First.", "revision": names})

    def second():
        return invoke("ai", "save-instruction", "topics", "-", data={"instruction": "Second.", "revision": topics})

    _racing_writers(settings, "_write", first, second)
    assert settings.load()["ai_prompts"] == {"names": "First.", "topics": "Second."}
    assert settings.get("language") == "en"


def test_concurrent_general_setting_save_preserves_prompt():
    rev = invoke("ai", "instruction", "names")["revision"]

    def first():
        return invoke("ai", "save-instruction", "names", "-", data={"instruction": "First.", "revision": rev})

    def second():
        return settings.save({"language": "en"})

    _racing_writers(settings, "_write", first, second)
    assert settings.ai_prompt("names") == "First."
    assert settings.get("language") == "en"


def test_web_and_native_creates_share_format_lock(tmp_path):
    from podcastificator.webui import Workspace

    raw = "name: Mixed\n"

    def first():
        return invoke("format", "save", "mixed", "-", data={"yaml": raw, "revision": None})

    def second():
        try:
            Workspace(tmp_path / "episodes").create_format({"name": "Mixed"})
        except ValueError:
            return "already exists"
        return "overwrote"

    result = _racing_writers(config, "publish_format", first, second)
    assert result["second"] == "already exists"
    assert invoke("format", "show", "mixed")["yaml"] == raw


def test_legacy_local_encoding_is_readable_then_saves_utf8(monkeypatch):
    import locale

    monkeypatch.setattr(locale, "getpreferredencoding", lambda _: "cp1252")
    raw = "name: Ciência\n"
    path = config.formats_dir() / "legacy.yaml"
    path.write_bytes(raw.encode("cp1252"))
    assert config.load_format("legacy").name == "Ciência"
    current = invoke("format", "show", "legacy")
    assert current["yaml"] == raw
    invoke("format", "save", "legacy", "-", data={"yaml": raw, "revision": current["revision"]})
    assert path.read_bytes() == raw.encode("utf-8")
    assert config.load_format("legacy").name == "Ciência"


def test_provider_model_choices_are_independent():
    from podcastificator import aiprovider

    assert invoke("ai", "provider", "openai", "--model", "open-model")["model"] == "open-model"
    switched = invoke("ai", "provider", "anthropic")
    assert switched["model"] == aiprovider.DEFAULT_MODEL["anthropic"]
    assert invoke("ai", "provider", "openai")["model"] == "open-model"
    invoke("ai", "provider", "anthropic", "--model", "invalid model", exit_code=2)
    assert invoke("ai", "provider")["provider"] == "openai"


def test_first_run_seed_is_not_visible_before_complete():
    import multiprocessing
    from contextlib import contextmanager
    from pathlib import Path

    import pytest

    if "fork" not in multiprocessing.get_all_start_methods():
        pytest.skip("process isolation test uses fork")
    ctx = multiprocessing.get_context("fork")
    copying, waiting, release = ctx.Event(), ctx.Event(), ctx.Event()
    output = ctx.Queue()

    def first():
        original = config.shutil.copytree

        def delayed(source, destination, **kwargs):
            Path(destination).mkdir()
            # Reproduce the partially copied directory that used to be visible.
            starter = next(Path(source).glob("*.yaml"))
            config.shutil.copy2(starter, Path(destination) / starter.name)
            copying.set()
            assert release.wait(10)
            return original(source, destination, dirs_exist_ok=True, **kwargs)

        config.shutil.copytree = delayed
        output.put(sorted(p.name for p in config.formats_dir().glob("*.yaml")))

    def second():
        original = config.locked

        @contextmanager
        def observed(path):
            waiting.set()
            with original(path):
                yield

        config.locked = observed
        output.put(sorted(p.name for p in config.formats_dir().glob("*.yaml")))

    p1, p2 = ctx.Process(target=first), ctx.Process(target=second)
    p1.start()
    try:
        assert copying.wait(10)
        assert not config.FORMATS_DIR.exists(), "incomplete seed became visible"
        p2.start()
        assert waiting.wait(10)
        release.set()
        p1.join(10)
        p2.join(10)
        assert p1.exitcode == p2.exitcode == 0
        expected = sorted(p.name for p in config.BUNDLED_FORMATS.glob("*.yaml"))
        assert output.get(timeout=5) == expected
        assert output.get(timeout=5) == expected
    finally:
        release.set()
        for process in (p1, p2):
            if process.pid is not None and process.is_alive():
                process.terminate()
                process.join()


def test_cross_platform_advisory_lock_blocks_competing_process(tmp_path):
    """Exercise fcntl on Linux and msvcrt on Windows without relying on fork."""
    import subprocess
    import sys
    import time
    from pathlib import Path

    from podcastificator import config_lock

    script = """
import runpy, sys, time
from pathlib import Path
locked = runpy.run_path(sys.argv[1])["locked"]
root, role = Path(sys.argv[2]), sys.argv[3]
if role == "second":
    sleep = time.sleep
    def observed_retry(seconds):
        (root / "blocked").touch()
        sleep(seconds)
    time.sleep = observed_retry
with locked(root / "config.lock"):
    (root / role).touch()
    if role == "first":
        deadline = time.monotonic() + 15
        while not (root / "release").exists():
            if time.monotonic() > deadline:
                raise TimeoutError("test release missing")
            time.sleep(0.02)
"""
    def start(role):
        return subprocess.Popen([sys.executable, "-c", script, config_lock.__file__, str(tmp_path), role])

    def wait_for(process, path: Path):
        deadline = time.monotonic() + 10
        while not path.exists():
            assert process.poll() is None, f"worker exited before {path.name}"
            assert time.monotonic() < deadline, f"worker never reached {path.name}"
            time.sleep(0.02)

    first, second = start("first"), None
    try:
        wait_for(first, tmp_path / "first")
        second = start("second")
        # The second worker reports the lock's retry branch rather than using
        # a timing-only assertion that it has not started yet.
        wait_for(second, tmp_path / "blocked")
        assert not (tmp_path / "second").exists()
        (tmp_path / "release").touch()
        assert first.wait(timeout=10) == 0
        assert second.wait(timeout=10) == 0
        assert (tmp_path / "second").exists()
    finally:
        (tmp_path / "release").touch()
        for process in (first, second):
            if process is not None and process.poll() is None:
                process.terminate()
                process.wait(timeout=5)


def test_tinyasr_format_requires_backend_for_new_model(monkeypatch):
    from podcastificator import tinymodels

    monkeypatch.setattr(tinymodels, "find_spec", lambda _: None)
    raw = "name: Tiny\nlanguage: en\ntranscription: {model: tinyasr}\n"
    failed = invoke("format", "save", "tiny", "-", data={"yaml": raw, "revision": None}, exit_code=1)
    assert failed["error"]["code"] == "err.tinyasr_unavailable"
    path = config.formats_dir() / "tiny.yaml"
    assert not path.exists()
    # Imported formats can still be edited without changing their model.
    path.write_text(raw, encoding="utf-8")
    old = invoke("format", "show", "tiny")
    saved = invoke("format", "save", "tiny", "-", data={"yaml": raw + "# note\n", "revision": old["revision"]})
    assert saved["yaml"].endswith("# note\n")
    monkeypatch.setattr(tinymodels, "find_spec", lambda _: object())
    assert invoke("format", "save", "new-tiny", "-", data={"yaml": raw, "revision": None})["yaml"] == raw
