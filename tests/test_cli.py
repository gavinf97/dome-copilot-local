import pytest

from dome_copilot import __version__
from dome_copilot.cli import main


def test_version(capsys):
    with pytest.raises(SystemExit) as caught:
        main(["--version"])
    assert caught.value.code == 0
    assert capsys.readouterr().out.strip() == f"dome-copilot {__version__}"


def test_no_command_shows_the_help(capsys):
    assert main([]) == 0
    assert "dome-copilot" in capsys.readouterr().out
