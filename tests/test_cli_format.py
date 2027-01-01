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
