"""The pages around DOME Copilot on the web: the home page, the About section, navbar and footer.

Only hosted mode uses them. On a person's own computer the Copilot page stands alone. The words are
in pages/, one file each, and the look follows DOME Registry.
"""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from ..resources import data

PAGES = data("server", "pages")
STATIC = data("server", "static")
USE = "/use"
DOWNLOAD = "/download"
REPOSITORY = "https://github.com/gavinf97/dome-copilot-local"


@dataclass(frozen=True)
class Page:
    path: str
    file: str
    title: str
    icon: str
    about: str


HOME = Page(
    "/", "home", "Home", "home", "Draft a DOME transparency report from a machine learning paper."
)
GET = Page(
    DOWNLOAD,
    "download",
    "Download",
    "download",
    "DOME Copilot for your own computer, where a local model keeps the paper on it.",
)
# The programs that the download page offers: the name of the file, the system and a line about it.
PROGRAMS = (
    (
        r"dome-copilot-[0-9a-z.]+-windows-x64\.zip",
        "Windows",
        "Windows 10 or 11, 64-bit (.exe in a .zip)",
    ),
    (
        r"dome-copilot-local_[0-9a-z.~]+_amd64\.deb",
        "Ubuntu and Debian",
        "Ubuntu 22.04, Debian 12 or newer, 64-bit (.deb)",
    ),
    (r"dome-copilot-[0-9a-z.]+-linux-x64\.tar\.gz", "Other Linux", "64-bit (.tar.gz)"),
)

# The logos on each card, by its name.
LOGOS = {
    "Windows": ("windows",),
    "Ubuntu and Debian": ("ubuntu", "debian"),
    "Other Linux": ("tux",),
}
# The sidebar of the About section, in order.
ABOUT = (
    Page("/about", "overview", "Overview", "bullseye", "What DOME Copilot is and who makes it."),
    Page(
        "/about/how-it-works", "how-it-works", "How it works", "cogs", "From a paper to an entry."
    ),
    Page("/about/team", "team", "Team", "user", "The people who build and run DOME Copilot."),
    Page("/about/governance", "governance", "Governance", "classification", "How it is run."),
    Page("/about/integrations", "integrations", "Integrations", "sitemap", "What it works with."),
    Page(
        "/about/licensing",
        "licensing",
        "Licensing & citation",
        "copy",
        "What you may reuse, and how to cite DOME Copilot.",
    ),
    Page("/about/api-keys", "api-keys", "Your API key", "key", "How we handle your API key."),
    Page("/about/privacy", "privacy", "Privacy policy", "lock", "How your data is handled."),
    Page("/about/support", "support", "Support", "support", "Help and common questions."),
)
FOOTER = (
    (
        "Discover",
        (
            ("edit", "Use DOME Copilot", USE),
            ("download", "Download local version", DOWNLOAD),
            ("cogs", "How it works", "/about/how-it-works"),
            ("sitemap", "Integrations", "/about/integrations"),
        ),
    ),
    (
        "About",
        (
            ("bullseye", "About", "/about"),
            ("user", "Team", "/about/team"),
            ("support", "Help & FAQ", "/about/support"),
            ("github", "GitHub", REPOSITORY),
        ),
    ),
    (
        "Policies",
        (
            ("copy", "Licensing & citation", "/about/licensing"),
            ("lock", "Privacy policy", "/about/privacy"),
            ("key", "Your API key", "/about/api-keys"),
            ("envelope", "Contact us", "mailto:contact@dome-ml.org"),
        ),
    ),
    (
        "DOME family",
        (
            ("book", "DOME Recommendations", "https://dome-ml.org/guidelines"),
            ("database", "DOME Registry", "https://registry.dome-ml.org/"),
            ("search", "DOME Observatory", "https://observatory.dome-ml.org/"),
            ("leaf", "OSAI", "https://osai.dome-ml.org/"),
        ),
    ),
)


def _words(text: str) -> str:
    return text.replace("&", "&amp;")


def _current(here: bool, kind: str = "page") -> str:
    return f' aria-current="{kind}"' if here else ""


def _icon(name: str) -> str:
    return f'<span class="icon icon-{name}" aria-hidden="true"></span>'


def navbar(path: str) -> str:
    links = (
        ("/", "Home"),
        (USE, "Use DOME Copilot"),
        (DOWNLOAD, "Download"),
        ("/about", "About"),
    )
    items = []
    for href, label in links:
        inside = href == "/about" and path.startswith("/about/")
        here = _current(True, "true") if inside else _current(path == href)
        items.append(f'<li><a href="{href}"{here}>{label}</a></li>')
    return (
        '<header class="navbar"><div class="navbar-inner">'
        '<a class="brand" href="/"><img src="/static/brand/copilot-mark.svg" alt="" width="80"'
        ' height="80"><span class="wordmark"><span class="wordmark-dome">DOME</span>'
        '<span class="wordmark-name">COPILOT</span></span>'
        '<span class="visually-hidden">home</span></a>'
        '<button type="button" class="menu-button" id="menu-button" aria-expanded="false"'
        f' aria-controls="site-menu">{_icon("bars")}<span>Menu</span></button>'
        '<nav aria-label="Main" id="site-menu">'
        f'<ul class="nav-links">{"".join(items)}</ul></nav>'
        "</div></header>"
    )


def footer() -> str:
    columns = []
    for title, links in FOOTER:
        items = []
        for icon, label, href in links:
            out = ' target="_blank" rel="noopener noreferrer"' if href.startswith("http") else ""
            items.append(f'<li><a href="{href}"{out}>{_icon(icon)} {_words(label)}</a></li>')
        columns.append(f"<div><h2>{title}</h2><ul>{''.join(items)}</ul></div>")
    return (
        '<footer class="footer"><div class="footer-inner">'
        f'<div class="footer-columns">{"".join(columns)}</div>'
        '<p class="footer-line">&copy; 2026 DOME Copilot, BioComputing UP, University of Padova. '
        'The software is under the <a href="/about/licensing">MIT licence</a>.</p>'
        "</div></footer>"
    )


def _sidebar(path: str) -> str:
    items = "".join(
        f'<li><a href="{p.path}"{_current(p.path == path)}>'
        f"{_icon(p.icon)}{_words(p.title)}</a></li>"
        for p in ABOUT
    )
    return f'<nav class="side-nav" aria-label="About"><ul>{items}</ul></nav>'


def stamped(html: str) -> str:
    """Each script and style with a mark of its content, so that a browser never mixes an old one
    with a new page."""

    def mark(found: re.Match[str]) -> str:
        content = STATIC.joinpath(found.group(1)).read_bytes()
        return f'/static/{found.group(1)}?v={hashlib.sha256(content).hexdigest()[:12]}"'

    return re.sub(r'/static/([a-z0-9.-]+\.(?:css|js))"', mark, html)


def _document(path: str, title: str, about: str, body: str) -> str:
    return stamped(f"""<!DOCTYPE html>
<html lang="en-GB">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{_words(title)}</title>
  <meta name="description" content="{_words(about)}">
  <link rel="icon" href="/static/brand/copilot-mark.svg" type="image/svg+xml">
  <link rel="stylesheet" href="/static/app.css">
  <link rel="stylesheet" href="/static/site.css">
  <script src="/static/site.js"></script>
</head>
<body>
<a class="skip-link" href="#main">Skip to the content</a>
{navbar(path)}
{body}
{footer()}
</body>
</html>
""")


@dataclass(frozen=True)
class Program:
    """A file that the download page offers."""

    path: Path
    system: str
    about: str
    size: int
    sha256: str


def programs(folder: Path | None) -> list[Program]:
    """The known files in the folder, in the order of PROGRAMS. Nothing else in it is served."""
    found = []
    names = sorted(folder.iterdir()) if folder is not None and folder.is_dir() else []
    for pattern, system, about in PROGRAMS:
        for path in names:
            if re.fullmatch(pattern, path.name) and path.is_file() and not path.is_symlink():
                with path.open("rb") as file:
                    digest = hashlib.file_digest(file, "sha256").hexdigest()
                found.append(Program(path, system, about, path.stat().st_size, digest))
    return found


def _offers(found: list[Program]) -> str:
    if not found:
        return (
            "<p>The programs are not on this site at the moment. Write to "
            '<a href="mailto:contact@dome-ml.org">contact@dome-ml.org</a> for a copy.</p>'
        )

    def card(p: Program) -> str:
        logos = "".join(
            f'<img src="/static/img/systems/{name}.svg" alt="" width="64" height="64">'
            for name in LOGOS[p.system]
        )
        return (
            f'<div class="info-card program"><div class="program-logos">{logos}</div>'
            f'<h3>{p.system}</h3><p class="program-about">{p.about}</p>'
            f'<a class="button button-primary" href="{DOWNLOAD}/{p.path.name}" download>'
            f'{_icon("download")}Download<span class="visually-hidden"> for {p.system}</span></a>'
            f'<p class="program-size">{p.size / 1e6:.0f} MB</p>'
            f'<p class="file-facts">{p.path.name}</p></div>'
        )

    cards = "".join(card(p) for p in found)
    sums = "\n".join(f"{p.sha256}  {p.path.name}" for p in found)
    return (
        f'<div class="cards">{cards}</div><details class="faq"><summary>SHA-256 checksums'
        f"</summary><pre>{sums}</pre></details>"
    )


def pages(providers: int, offered: list[Program]) -> dict[str, str]:
    """Every page but the Copilot page itself, by path. `providers` is how many can be chosen."""

    def words(page: Page) -> str:
        text = PAGES.joinpath(f"{page.file}.html").read_text(encoding="utf-8")
        if page is not HOME:
            text = text.replace("<h1>", f'<h1 class="titled is-orange">{_icon(page.icon)}', 1)
        return text.replace("{{providers}}", str(providers)).replace(
            "{{programs}}", _offers(offered)
        )

    home = f'<main id="main">{words(HOME)}</main>'
    found = {"/": _document("/", "DOME Copilot", HOME.about, home)}
    get = f'<main id="main" class="alone">{words(GET)}</main>'
    found[DOWNLOAD] = _document(DOWNLOAD, "Download - DOME Copilot", GET.about, get)
    for page in ABOUT:
        body = f'<div class="about">{_sidebar(page.path)}<main id="main">{words(page)}</main></div>'
        title = "About" if page.path == "/about" else page.title
        found[page.path] = _document(page.path, f"{title} - DOME Copilot", page.about, body)
    return found


def missing() -> str:
    body = (
        '<main id="main" class="page"><div class="card"><h1>Page not found</h1>'
        '<p>There is nothing at this address. Go to the <a href="/">home page</a> or '
        f'<a href="{USE}">use DOME Copilot</a>.</p></div></main>'
    )
    return _document("", "Page not found - DOME Copilot", "Page not found.", body)


def copilot(html: str) -> str:
    """The Copilot page with the navbar and footer of the site. Its own footer line moves up into
    the page, because it holds the button that ends the session."""
    html = html.replace("<html ", "<html data-hosted ", 1)
    html = html.replace(
        '<link rel="stylesheet" href="/static/app.css">',
        '<link rel="stylesheet" href="/static/app.css">\n'
        '  <link rel="stylesheet" href="/static/site.css">\n'
        '  <script src="/static/site.js"></script>',
        1,
    )
    html = re.sub(
        r'<header class="site-header">.*?</header>',
        lambda _: navbar(USE),
        html,
        count=1,
        flags=re.S,
    )
    html = re.sub(
        r'<footer class="site-footer">\s*<p>(.*?)</p>\s*</footer>',
        lambda found: f'<p class="session-line">{found.group(1)}</p>\n{footer()}',
        html,
        count=1,
        flags=re.S,
    )
    return stamped(html)
