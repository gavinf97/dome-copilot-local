"""The modes, and the versions of their prompt files."""

import pytest

from dome_copilot.core import modes, promptfiles, versions


def test_every_version_matches_its_files_and_changelog():
    assert versions.problems() == []


def test_a_change_to_a_prompt_file_needs_a_new_version(monkeypatch):
    before = versions.files_hash("large")
    real = promptfiles.raw

    def changed(path: str) -> str:
        return real(path) + " More words." if path == "large/rules.md" else real(path)

    monkeypatch.setattr(promptfiles, "raw", changed)
    assert versions.files_hash("large") != before
    assert versions.files_hash("short-context") == versions.current("short-context")["files"]


def test_a_change_to_a_shared_file_changes_every_mode(monkeypatch):
    before = {mode: versions.files_hash(mode) for mode in versions.FOLDERS}
    real = promptfiles.raw
    monkeypatch.setattr(promptfiles, "raw", lambda path: real(path).replace("json", "JSON"))
    assert all(versions.files_hash(mode) != before[mode] for mode in versions.FOLDERS)


def test_every_mode_has_a_folder_and_settings():
    for mode in modes.MODES:
        assert promptfiles.settings(mode.id)["strict_check"] is (mode is modes.LARGE)
        assert modes.prompt_version(mode.id) == f"{mode.id}@{modes.version(mode.id)}"
    assert modes.prompt_version(modes.DETAILS).startswith("details@")


@pytest.mark.parametrize(
    ("value", "mode"),
    [
        ("large", modes.LARGE),
        ("2", modes.LARGE),
        ("small", modes.SMALL),
        ("1", modes.SMALL),
        (" Short-Context ", modes.SHORT_CONTEXT),
        ("3", modes.SHORT_CONTEXT),
        ("4", None),
        ("medium", None),
        ("", None),
        (None, None),
    ],
)
def test_a_mode_is_named_by_its_id_or_its_old_number(value, mode):
    assert modes.of(value) is mode


def test_the_modes_are_described_in_order():
    assert [m["id"] for m in modes.described()] == ["large", "small", "short-context", "details"]
    labels = ["Large model", "Small model", "Short context", "Paper details"]
    assert [m["label"] for m in modes.described()] == labels


def test_windows_line_ends_change_nothing(monkeypatch):
    text = promptfiles.raw("large/rules.md")
    promptfiles.raw.cache_clear()

    class Crlf:
        def __init__(self, inner):
            self._inner = inner

        def joinpath(self, *parts):
            return Crlf(self._inner.joinpath(*parts))

        def read_text(self, encoding):
            return self._inner.read_text(encoding=encoding).replace("\n", "\r\n")

    monkeypatch.setattr(promptfiles, "ROOT", Crlf(promptfiles.ROOT))
    try:
        assert promptfiles.raw("large/rules.md") == text
    finally:
        promptfiles.raw.cache_clear()
