"""The pages around DOME Copilot: the home page, the About section, navbar and footer.

The website and the copy on a person's own computer show the same pages. The words are in pages/,
one file each, and the look follows DOME Registry. Where the two differ, a page has a
`<name>.local.html` of its own, or marks its lines with <!--web--> and <!--local-->.
"""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from ..core import modes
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
# What each mode suits and its steps, for the How it works page. The prompts README says the same.
MODE_ICONS = {"large": "publication", "small": "filter", "short-context": "search"}
MODE_SUITS = {
    "large": "The usual choice, for online models such as DeepSeek, GPT, Claude, Gemini, GLM or "
    "Mistral Large.",
    "small": "For weaker models that can still take the whole paper, such as one on a laptop.",
    "short-context": "For models with a small input limit, such as the AI4EOSC model, which takes "
    "11,008 tokens.",
}
MODE_STEPS = {
    "large": (
        "Copilot reads the text of the paper and its supplements.",
        "One call checks that the paper builds or tests a machine learning model, with a strict "
        "check that turns away reviews, protocols and papers that only mention machine learning.",
        "One call drafts all 21 answers from the whole paper, each with a quote. If that call "
        "fails, Copilot asks for one DOME area at a time instead.",
        "A final check reads all the answers against the paper. It may change an answer, but only "
        "with a quote that is found in the paper.",
        "Copilot looks for every quote in the paper and marks the ones it cannot find.",
    ),
    "small": (
        "Copilot reads the text of the paper and its supplements.",
        "One call checks that the paper uses machine learning. A blank or broken reply is asked "
        "again, never read as no.",
        "One call for each DOME area, Data, Optimisation, Model and Evaluation, two at a time. "
        "Each call holds the whole paper and asks for that area only, so each reply is short.",
        "There is no end check. An area that fails leaves the others drafted.",
        "Copilot looks for every quote in the paper and marks the ones it cannot find.",
    ),
    "short-context": (
        "Copilot reads the text of the paper and cuts it into passages of about 4,000 characters.",
        "It indexes the passages by meaning, with the provider's embedding model, and by their "
        "words. With no embedding model it uses their words alone.",
        "One call writes a short card of the paper's own work: what its model does, its data, how "
        "it was tested, and the tools it only uses or cites. This call is also the machine "
        "learning check.",
        "For each of the 21 answers, Copilot gives the model the passages closest to the question, "
        "best first, as many as fit and up to 8, with the card. Two answers are asked at a time.",
        "A blank reply means the provider is busy, so Copilot waits 30, 45 and then 60 seconds and "
        "asks again. If three answers in a row get no reply, the run stops and keeps the drafts "
        "so far.",
        "There is no end check. Copilot looks for every quote in the paper and marks the ones it "
        "cannot find.",
    ),
}


def _modes() -> str:
    """The modes on the How it works page: a card for each, then its steps and its prompt files."""
    cards = "".join(
        f'<a class="info-card mode-card" href="#{m.id}"><h3><span class="chip">'
        f"{_icon(MODE_ICONS[m.id])}</span>{m.label}</h3><p>{_words(MODE_SUITS[m.id])}</p></a>"
        for m in modes.MODES
    )
    found = [
        '<section class="band"><div class="band-inner">'
        f'<h2><span class="badge">{_icon("cogs")}</span>Three ways to draft</h2>'
        "<p>Choose the way that suits your model under Edit how Copilot drafts. Copilot changes "
        "it for you when a paper is too long for the model.</p>"
        f'<div class="cards">{cards}</div></div></section>'
    ]
    for m in modes.MODES:
        version = modes.version(m.id)
        tag = f"{REPOSITORY}/tree/prompts-{m.id}-{version}/src/dome_copilot/core/prompts"
        files = f"{REPOSITORY}/blob/prompts-{m.id}-{version}/src/dome_copilot/core/prompts/{m.id}"
        steps = "".join(f"<li>{_words(step)}</li>" for step in MODE_STEPS[m.id])
        links = (
            ("Its prompt files", f"{tag}/{m.id}"),
            ("The words every mode shares", f"{tag}/shared"),
            ("Its settings", f"{files}/settings.json"),
            ("What changed in each version", f"{files}/CHANGELOG.md"),
        )
        items = "".join(
            f'<li><a href="{href}" target="_blank" rel="noopener">{label}'
            f"{_icon('external-link-alt')}"
            '<span class="visually-hidden"> (opens in a new tab)</span></a></li>'
            for label, href in links
        )
        found.append(
            f'<section class="band mode-band" id="{m.id}"><div class="band-inner">'
            f'<h2><span class="badge">{_icon(MODE_ICONS[m.id])}</span>{m.label}</h2>'
            f'<p class="mode-version">Prompts version {version}</p>'
            f"<p>{_words(MODE_SUITS[m.id])}</p>"
            f'<ol class="mode-steps">{steps}</ol>'
            f'<ul class="mode-links">{items}</ul></div></section>'
        )
    return "".join(found)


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


def footer(local: bool = False) -> str:
    columns = []
    for title, links in FOOTER:
        items = []
        for icon, label, href in links:
            if local and href == DOWNLOAD:
                label = "Newer versions"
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


def _choose(text: str, local: bool) -> str:
    """The lines of a page for the website or for a person's own computer."""
    drop, keep = ("web", "local") if local else ("local", "web")
    text = re.sub(rf"<!--{drop}-->.*?<!--/{drop}-->\n?", "", text, flags=re.S)
    return text.replace(f"<!--{keep}-->", "").replace(f"<!--/{keep}-->", "")


def _document(path: str, title: str, about: str, body: str, local: bool = False) -> str:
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
{footer(local)}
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


def pages(
    providers: int, offered: list[Program], local: bool = False, version: str = ""
) -> dict[str, str]:
    """Every page but the Copilot page itself, by path. `providers` is how many can be chosen.

    With `local`, the pages are those of a person's own computer: no programs to download, and
    the words of `<name>.local.html` where a page has one."""

    def words(page: Page) -> str:
        own = PAGES.joinpath(f"{page.file}.local.html")
        file = own if local and own.is_file() else PAGES.joinpath(f"{page.file}.html")
        text = _choose(file.read_text(encoding="utf-8"), local)
        if page is not HOME:
            text = text.replace("<h1>", f'<h1 class="titled is-orange">{_icon(page.icon)}', 1)
        return (
            text.replace("{{providers}}", str(providers))
            .replace("{{programs}}", _offers(offered))
            .replace("{{modes}}", _modes())
            .replace("{{version}}", _words(version))
        )

    home = f'<main id="main">{words(HOME)}</main>'
    found = {"/": _document("/", "DOME Copilot", HOME.about, home, local)}
    get = f'<main id="main" class="alone">{words(GET)}</main>'
    found[DOWNLOAD] = _document(DOWNLOAD, "Download - DOME Copilot", GET.about, get, local)
    for page in ABOUT:
        body = f'<div class="about">{_sidebar(page.path)}<main id="main">{words(page)}</main></div>'
        title = "About" if page.path == "/about" else page.title
        found[page.path] = _document(page.path, f"{title} - DOME Copilot", page.about, body, local)
    return found


def missing(local: bool = False) -> str:
    body = (
        '<main id="main" class="page"><div class="card"><h1>Page not found</h1>'
        '<p>There is nothing at this address. Go to the <a href="/">home page</a> or '
        f'<a href="{USE}">use DOME Copilot</a>.</p></div></main>'
    )
    return _document("", "Page not found - DOME Copilot", "Page not found.", body, local)


def copilot(html: str, local: bool = False) -> str:
    """The Copilot page with the navbar and footer of the site. Its own footer line moves up into
    the page, because it holds the button that ends the session. `data-site` tells the script that
    the site is around it, and `data-hosted` that it runs on the web."""
    marks = "data-site " if local else "data-site data-hosted "
    html = html.replace("<html ", f"<html {marks}", 1)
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
        lambda found: f'<p class="session-line">{found.group(1)}</p>\n{footer(local)}',
        html,
        count=1,
        flags=re.S,
    )
    return stamped(html)
