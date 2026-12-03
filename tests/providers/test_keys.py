import logging

import pytest

from dome_copilot.envnames import key_env_name
from dome_copilot.providers.keys import (
    SERVICE,
    KeyringKeys,
    KeyStore,
    KeyStoreError,
    MemoryKeys,
    Secret,
    env_name,
    read_env_file,
)

from .conftest import KEY


class Backend:
    """A keyring in memory, in the shape of the keyring package."""

    def __init__(self, broken: bool = False) -> None:
        self.saved: dict[tuple[str, str], str] = {}
        self.broken = broken

    def get_password(self, service, username):
        if self.broken:
            raise RuntimeError("locked")
        return self.saved.get((service, username))

    def set_password(self, service, username, password):
        if self.broken:
            raise RuntimeError("locked")
        self.saved[(service, username)] = password

    def delete_password(self, service, username):
        if (service, username) not in self.saved:
            raise RuntimeError("nothing there")
        del self.saved[(service, username)]


def store(tmp_path, saved=None, environ=None, lines=""):
    path = tmp_path / ".env"
    path.write_text(lines, encoding="utf-8")
    return KeyStore(saved or MemoryKeys(), environ=environ or {}, env_file=path)


def test_the_keyring_keeps_a_key(tmp_path):
    backend = Backend()
    keys = store(tmp_path, KeyringKeys(backend))
    keys.set("openai", f"  {KEY}\n")
    assert backend.saved == {(SERVICE, "key:openai"): KEY}
    found = keys.get("openai")
    assert (found.reveal(), found.source) == (KEY, "keyring")
    keys.delete("openai")
    keys.delete("openai")
    assert keys.get("openai") is None


def test_the_saved_key_comes_first_then_the_environment_then_dotenv(tmp_path):
    backend = Backend()
    keys = store(
        tmp_path,
        KeyringKeys(backend),
        {"DOME_COPILOT_KEY_GROQ": "from-env"},
        "DOME_COPILOT_KEY_GROQ=from-file\nDOME_COPILOT_KEY_TOGETHER=only-file\n",
    )
    assert keys.get("groq").source == "environment"
    backend.saved[(SERVICE, "key:groq")] = "from-keyring"
    assert keys.get("groq").reveal() == "from-keyring"
    assert keys.outside("groq").reveal() == "from-env"
    assert keys.get("together").source == ".env"
    assert keys.get("mistral") is None


def test_a_locked_keyring_falls_back(tmp_path):
    keys = store(tmp_path, KeyringKeys(Backend(broken=True)), {"DOME_COPILOT_KEY_OPENAI": KEY})
    assert keys.get("openai").reveal() == KEY
    with pytest.raises(KeyStoreError) as caught:
        keys.set("openai", KEY)
    assert "DOME_COPILOT_KEY_OPENAI" in caught.value.message
    assert KEY not in caught.value.message


def test_without_a_keyring_a_key_is_held_until_the_app_stops(tmp_path):
    keys = store(tmp_path)
    assert not keys.has_keyring
    keys.set("hugging-face", KEY)
    assert keys.describe("hugging-face") == {"saved": True, "source": "memory"}


@pytest.mark.parametrize("bad", ["", "two words", "tab\there", "é" * 4, "x" * 513])
def test_a_key_with_odd_characters_is_refused(tmp_path, bad):
    with pytest.raises(KeyStoreError):
        store(tmp_path, KeyringKeys(Backend())).set("openai", bad)


def test_the_dotenv_file(tmp_path):
    path = tmp_path / ".env"
    path.write_text(
        "\n".join(
            [
                "# a comment",
                "OTHER_SECRET=not-read",
                "export DOME_COPILOT_KEY_A='quoted value'",
                'DOME_COPILOT_KEY_B="double"',
                "DOME_COPILOT_KEY_C=plain # note",
                "DOME_COPILOT_KEY_D=",
                "not a line",
            ]
        ),
        encoding="utf-8",
    )
    found = read_env_file(path)
    assert found == {
        "DOME_COPILOT_KEY_A": "quoted value",
        "DOME_COPILOT_KEY_B": "double",
        "DOME_COPILOT_KEY_C": "plain",
        "DOME_COPILOT_KEY_D": "",
    }
    assert read_env_file(tmp_path / "missing.env") == {}


def test_names_follow_the_one_rule():
    assert env_name("openai") == "DOME_COPILOT_KEY_OPENAI"
    assert env_name("ai4eosc") == "DOME_COPILOT_KEY_AI4EOSC"
    for given in ("ollama-v1", "lm-studio", "vllm.local"):
        assert env_name(given) == key_env_name(given)
    for bad in ("", "Open", "a b", "../x"):
        with pytest.raises(KeyStoreError):
            env_name(bad)


def test_a_key_never_shows_itself(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    keys = store(tmp_path, KeyringKeys(Backend()))
    keys.set("openai", KEY)
    secret = keys.get("openai")
    shown = [repr(secret), str(secret), f"{secret}", f"{secret!r}", repr(keys)]
    shown += [str(keys.describe("openai")), repr([secret]), repr(keys.saved), repr(MemoryKeys())]
    for text in shown:
        assert KEY not in text
    assert keys.describe("openai") == {"saved": True, "source": "keyring"}
    assert KEY not in caplog.text
    assert Secret(KEY) == Secret(KEY)
