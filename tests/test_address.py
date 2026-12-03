import pytest

from dome_copilot.providers.address import Refused, check, is_local


@pytest.mark.parametrize(
    ("typed", "url"),
    [
        ("https://api.openai.com/v1", "https://api.openai.com/v1"),
        ("https://API.OpenAI.com/v1/", "https://api.openai.com/v1"),
        ("https://api.openai.com/v1/chat/completions", "https://api.openai.com/v1"),
        ("https://api.anthropic.com/v1/messages", "https://api.anthropic.com/v1"),
        ("https://models.example.org:8443/openai/v1", "https://models.example.org:8443/openai/v1"),
        ("https://93.184.216.34:9000/v1", "https://93.184.216.34:9000/v1"),
        ("https://192.168.1.20/v1", "https://192.168.1.20/v1"),
        ("http://localhost:11434/v1", "http://localhost:11434/v1"),
        ("http://LOCALHOST:1234", "http://localhost:1234"),
        ("http://127.0.0.1:8080/v1", "http://127.0.0.1:8080/v1"),
        ("http://127.5.5.5", "http://127.5.5.5"),
        ("http://[::1]:11434/v1", "http://[::1]:11434/v1"),
        ("http://10.0.0.5:8000/v1", "http://10.0.0.5:8000/v1"),
        ("http://172.16.4.4/v1", "http://172.16.4.4/v1"),
        ("http://192.168.0.10:1234/v1", "http://192.168.0.10:1234/v1"),
        ("http://100.101.102.103:11434", "http://100.101.102.103:11434"),
        ("http://[fd12:3456::1]:8000", "http://[fd12:3456::1]:8000"),
        ("http://host.docker.internal:11434/v1", "http://host.docker.internal:11434/v1"),
        ("http://host.containers.internal:11434", "http://host.containers.internal:11434"),
        ("http://ollama:11434", "http://ollama:11434"),
        ("http://gpu-box.local:8000/v1", "http://gpu-box.local:8000/v1"),
        ("http://models.lan/v1", "http://models.lan/v1"),
        ("http://router.home.arpa/v1", "http://router.home.arpa/v1"),
        ("http://app.localhost:9000", "http://app.localhost:9000"),
        ("  https://api.mistral.ai/v1  ", "https://api.mistral.ai/v1"),
        # Numbers that name this computer or a private network.
        ("http://2130706433:11434", "http://2130706433:11434"),
        ("http://0x7f000001:11434", "http://0x7f000001:11434"),
        ("http://127.1:11434", "http://127.1:11434"),
        ("http://0177.0.0.1:11434", "http://0177.0.0.1:11434"),
        ("http://167772165:8000", "http://167772165:8000"),
        ("https://3627734734/v1", "https://3627734734/v1"),
    ],
)
def test_allowed(typed, url):
    assert check(typed).url == url


@pytest.mark.parametrize(
    "typed",
    [
        # Plain http to the internet would send the key and the paper unencrypted.
        "http://api.openai.com/v1",
        "http://8.8.8.8:11434",
        "http://93.184.216.34/v1",
        "http://[2606:4700::1111]/v1",
        "http://models.example.org:11434/v1",
        "http://localhost.example.org/v1",
        # Not one computer, or the cloud metadata address.
        "http://169.254.169.254/latest",
        "https://169.254.169.254/latest",
        "http://[::ffff:169.254.169.254]/",
        "https://[fe80::1]/v1",
        "http://0.0.0.0:11434",
        "https://224.0.0.1/v1",
        # An IPv4 address written as one number or in hex is not a local name.
        "http://3627734734:8080",
        "http://0x08080808",
        "http://0X08080808",
        "http://134744072/v1",
        "http://8.8.2056/v1",
        "http://0x8.0x8.0x8.0x8/v1",
        "http://010.010.010.010/v1",
        # The link-local metadata address, written in other ways.
        "http://2852039166/latest",
        "https://2852039166/latest",
        "https://0xa9fea9fe/latest",
        "https://169.254.43518/latest",
        "https://0251.0376.0251.0376/latest",
        "https://[fe80::1%25eth0]/v1",
        # Numbers that make no address at all.
        "http://99999999999",
        "http://0xzz",
        "http://08",
        "http://1.2.3.4.5",
        # Other schemes and odd forms.
        "ftp://localhost/v1",
        "file:///etc/passwd",
        "localhost:11434",
        "//api.openai.com/v1",
        "",
        "https://",
        "https://user:secret@api.openai.com/v1",
        "https://sk-abc@api.openai.com/v1",
        "https://api.openai.com/v1?key=abc",
        "https://api.openai.com/v1#x",
        "https://api.openai.com/../v1",
        "https://api.openai.com/v1/./x",
        "https://api.openai.com/v 1",
        "https://api.open ai.com/v1",
        "https://api.openai.com:0/v1",
        "https://api.openai.com:99999/v1",
        "https://api.openai.com:port/v1",
        "https://exämple.org/v1",
        "https://api.openai.com/\nv1",
        "https://-bad-.example.org/v1",
        "https://" + "a" * 300 + ".org",
    ],
)
def test_refused(typed):
    with pytest.raises(Refused) as caught:
        check(typed)
    message = caught.value.message
    assert message.endswith(".")
    assert "secret" not in message
    assert chr(0x2014) not in message
    assert chr(0x2013) not in message


def test_http_to_a_public_host_says_to_use_https():
    with pytest.raises(Refused) as caught:
        check("http://api.openai.com/v1")
    assert "https" in caught.value.message


def test_a_key_in_the_address_is_named():
    with pytest.raises(Refused) as caught:
        check("https://user:secret@api.openai.com/v1")
    assert "key field" in caught.value.message


@pytest.mark.parametrize(
    ("host", "local"),
    [
        ("localhost", True),
        ("127.0.0.1", True),
        ("::1", True),
        ("10.1.2.3", True),
        ("192.168.5.5", True),
        ("100.64.0.1", True),
        ("ollama", True),
        ("api.openai.com", False),
        ("8.8.8.8", False),
        ("169.254.169.254", False),
        ("localhost.example.org", False),
        ("3627734734", False),
        ("0x08080808", False),
        ("2852039166", False),
        ("0xa9fea9fe", False),
        ("169.254.43518", False),
        ("fe80::1", False),
        ("99999999999", False),
        ("0xzz", False),
        ("2130706433", True),
        ("0x7f000001", True),
        ("127.1", True),
        ("167772165", True),
        ("deadbeef", True),
    ],
)
def test_what_counts_as_local(host, local):
    assert is_local(host) is local


def test_https_to_a_local_model_is_marked_local():
    assert check("https://192.168.1.20/v1").local
    assert not check("https://api.openai.com/v1").local
