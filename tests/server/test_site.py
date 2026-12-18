"""The website around a hosted copy: its pages, links, download page and what they leave alone."""

import hashlib
import re

import pytest
from fastapi.testclient import TestClient

from dome_copilot.server import site
from dome_copilot.server.fakes import FakeServices
from dome_copilot.server.hosted import Hosted

ORIGIN = "https://copilot.example.org"
PATHS = ["/", site.USE, site.DOWNLOAD, *(page.path for page in site.ABOUT)]
WINDOWS = "dome-copilot-0.1.0-windows-x64.zip"
DEB = "dome-copilot-local_0.1.0~rc3_amd64.deb"


def hosted(downloads=None):
    return Hosted(
        FakeServices(),
        origins=(ORIGIN,),
        registry="https://registry.example.org",
        downloads=downloads,
    )


def client(app):
    return TestClient(app, base_url=ORIGIN)


@pytest.mark.parametrize("path", PATHS)
def test_each_page_has_the_menu_and_footer_and_starts_no_session(path):
    app = hosted()
    page = client(app).get(path)
    assert page.status_code == 200
    assert page.text.count("<h1") == 1
    assert page.text.count('<main id="main"') == 1
    assert page.text.count('<header class="navbar">') == 1
    assert page.text.count('<footer class="footer">') == 1
    assert f'<a href="{path}" aria-current="page">' in page.text
    assert "{{" not in page.text
    assert " style=" not in page.text
    assert "set-cookie" not in page.headers
    assert not app.sessions


def test_every_link_and_file_inside_the_site_is_there():
    web = client(hosted())
    pages = {path: web.get(path).text for path in PATHS}
    for path, text in pages.items():
        for target in set(re.findall(r'(?:href|src)="(/[^"]*)"', text)):
            address, _, part = target.partition("#")
            assert web.get(address).status_code == 200, (path, target)
            assert not part or f'id="{part}"' in pages[address], (path, target)


def test_an_unknown_address_gets_a_page_of_its_own():
    page = client(hosted()).get("/nothing-here")
    assert page.status_code == 404
    assert "Page not found" in page.text


def test_the_download_page_offers_only_the_known_programs(tmp_path):
    (tmp_path / WINDOWS).write_bytes(b"windows")
    (tmp_path / DEB).write_bytes(b"deb")
    (tmp_path / "notes.txt").write_bytes(b"private")
    web = client(hosted(tmp_path))
    page = web.get(site.DOWNLOAD).text
    assert "Windows" in page
    assert "Ubuntu and Debian" in page
    assert "notes.txt" not in page
    assert hashlib.sha256(b"windows").hexdigest() in page
    for name, content in ((WINDOWS, b"windows"), (DEB, b"deb")):
        got = web.get(f"{site.DOWNLOAD}/{name}")
        assert got.content == content
        assert got.headers["content-disposition"].startswith("attachment")
    assert web.get(f"{site.DOWNLOAD}/notes.txt").status_code == 404


def test_the_download_page_says_so_when_there_are_no_programs():
    page = client(hosted()).get(site.DOWNLOAD).text
    assert "not on this site at the moment" in page


def test_the_page_on_a_persons_own_computer_has_no_menu():
    html = (site.STATIC / "index.html").read_text(encoding="utf-8")
    assert "navbar" not in html
    assert "data-hosted" not in html


def test_the_panel_for_people_without_a_key_is_off_for_now():
    web = client(hosted())
    page = web.get(site.USE).text
    start = page.index('<section id="no-key"')
    panel = page[start : page.index("</section>", start)]
    # Hidden until the script knows the Registry of this copy.
    assert " hidden " in panel
    for words in ("No API key?", "LS Login", "DeepSeek", "AI4EOSC", "5 runs a day"):
        assert words in panel
    # Before the notice, whose agreement makes the rest of the page usable.
    assert start < page.index('id="notice"')
    script = web.get("/static/app.js").text
    # Off for now: nothing shows it, even on the hosted site.
    assert "if (HOSTED) showNoKey();" not in script
    assert "showNoKey()" in script
    assert "'/sign-in?returnTo=%2Fsubmit'" in script


def test_the_panel_for_people_without_a_key_stays_hidden_on_a_persons_own_computer():
    html = (site.STATIC / "index.html").read_text(encoding="utf-8")
    start = html.index('<section id="no-key"')
    assert " hidden " in html[start : html.index(">", start)]
