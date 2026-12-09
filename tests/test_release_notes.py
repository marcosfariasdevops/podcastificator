import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "release_notes", Path(__file__).parents[1] / "scripts" / "release_notes.py")
release_notes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release_notes)

CHANGELOG = """# Changelog

## [Unreleased]

## [0.2.0] - 2027-01-10

### Added

- Second thing.

## [0.1.0] - 2026-12-09

### Added

- First thing.

[0.2.0]: https://example.com/0.2.0
[0.1.0]: https://example.com/0.1.0
"""


def test_section_stops_at_the_next_version():
    assert release_notes.section(CHANGELOG, "v0.2.0") == "### Added\n\n- Second thing."


def test_last_section_stops_at_the_link_references():
    assert release_notes.section(CHANGELOG, "0.1.0") == "### Added\n\n- First thing."


def test_missing_version_is_none():
    assert release_notes.section(CHANGELOG, "9.9.9") is None
