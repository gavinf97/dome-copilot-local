"""What the Windows program does when a person opens it from its folder, with no command."""

import sys

from dome_copilot import cli, server


def test_the_windows_program_with_no_command_starts_the_page(monkeypatch, capsys):
    started = []
    monkeypatch.setattr(server, "serve", lambda **options: started.append(options))
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert cli.main([]) == 0
    assert started[0]["open_browser"] is True
    assert "usage" not in capsys.readouterr().out


def test_the_command_alone_shows_the_help_elsewhere(monkeypatch, capsys):
    monkeypatch.setattr(server, "serve", lambda **options: 1 / 0)
    assert cli.main([]) == 0
    assert "usage" in capsys.readouterr().out
