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


def test_the_page_on_its_own_has_no_menu():
    html = (site.STATIC / "index.html").read_text(encoding="utf-8")
    assert "navbar" not in html
    assert "data-hosted" not in html
    assert "data-site" not in html


# We offer no drafting of our own with any model. DOME Registry has its own Copilot, and one line
# points to it.
REGISTRY_COPILOT = "https://registry.dome-ml.org/copilot"
OFFERS = re.compile(r"free for|for free|runs a day|No API key\?|LS Login and draft", re.I)


def every_page(web):
    return {path: web.get(path).text for path in PATHS}


def test_no_page_offers_drafting_with_a_model_of_ours():
    for web in (client(hosted()), local_client()):
        for path, text in every_page(web).items():
            assert not OFFERS.search(text), path
            assert 'id="no-key"' not in text
    assert "showNoKey" not in (site.STATIC / "app.js").read_text(encoding="utf-8")


def test_the_registry_copilot_is_named_on_the_copilot_page_and_the_key_pages():
    for web in (client(hosted()), local_client()):
        for path in (site.USE, "/about/api-keys", "/about/support"):
            assert f'href="{REGISTRY_COPILOT}"' in web.get(path).text, path


# The same site on a person's own computer.
LOCAL = "http://127.0.0.1:8123"


def local_client():
    from dome_copilot.server.app import create_app

    app = create_app(FakeServices(), token="start-up-token-for-tests", port=8123)
    return TestClient(app, base_url=LOCAL)


@pytest.mark.parametrize("path", PATHS)
def test_each_page_is_on_a_persons_own_computer_too_with_no_token(path):
    page = local_client().get(path)
    assert page.status_code == 200
    assert page.text.count("<h1") == 1
    assert page.text.count('<header class="navbar">') == 1
    assert page.text.count('<footer class="footer">') == 1
    assert f'<a href="{path}" aria-current="page">' in page.text
    assert "{{" not in page.text
    assert "<!--web" not in page.text
    assert "<!--local" not in page.text


def test_the_local_pages_match_the_website_but_where_they_must_differ():
    web, own = every_page(client(hosted())), every_page(local_client())

    def main(page):
        return page[page.index('<main id="main"') : page.index("</main>")]

    for path in ("/about", "/about/team", "/about/governance", "/about/integrations"):
        assert main(own[path]) == main(web[path]), path
    assert "Newer versions" in own["/"]
    assert "Newer versions" not in web["/"]
    assert "data-site data-hosted" in web[site.USE]
    assert "data-site" in own[site.USE]
    assert "data-hosted" not in own[site.USE]
    assert "in the memory of the server" not in own["/about/api-keys"]
    assert "keyring" in own["/about/api-keys"]
    assert "Server logs" not in own["/about/privacy"]
    assert "sets no cookies" in own["/about/privacy"]
    assert "copilot.elixir-ireland.ie/download" in own[site.DOWNLOAD]
    assert "Choose your system" not in own[site.DOWNLOAD]
    assert "200 MB together" in own["/about/how-it-works"]
    assert "10 runs an hour" not in own["/about/how-it-works"]
    assert "10 runs an hour" in web["/about/how-it-works"]


def test_every_link_and_file_inside_the_local_site_is_there():
    web = local_client()
    pages = every_page(web)
    for path, text in pages.items():
        for target in set(re.findall(r'(?:href|src)="(/[^"]*)"', text)):
            address, _, part = target.partition("#")
            assert web.get(address).status_code == 200, (path, target)
            assert not part or f'id="{part}"' in pages[address], (path, target)


def test_the_local_api_still_needs_the_token_and_pages_still_need_the_host():
    web = local_client()
    assert web.get("/api/info").status_code == 401
    assert web.get("/about", headers={"host": "evil.example"}).status_code == 403
    assert web.get("/nothing-here").status_code == 404
