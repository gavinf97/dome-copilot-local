"""Fetches the open text of a paper and its supplementary documents.

Uses the PMCID and DOI that `resolve` found, in this order:

1. PMCID known: the Europe PMC REST API, `/fullTextXML` for the article (kept as plain text) and
   `/supplementaryFiles` (one zip, filtered here by type and size).
2. No PMCID and an arXiv DOI (10.48550/...): the PDF from https://arxiv.org/pdf/{id}.
3. No PMCID and a bioRxiv or medRxiv DOI (10.1101/...): the server's /details API gives a
   `jatsxml` link, kept as plain text like the Europe PMC text.
4. Nothing found: `needs_manual_upload` is true, and the person is asked for the PDF.

Only PDF, DOC, DOCX and TXT supplementary files up to 20 MB are kept. Data files, images and
larger files are listed in `skipped_supplementary` with the reason.

Moved here from `skill/dome-agent-skill/scripts/fetch_fulltext.py`, which now calls `fetch` when
the package is installed and keeps its own copy for when it is not. `open_text` gives the text
alone, in memory, and `open_paper` gives it with the address of its licence, for the local server.
"""

import html
import io
import logging
import os
import re
import zipfile
from typing import Any, NamedTuple

from .http import CONTACT_EMAIL, FAULTS, get
from .resolve import EPMC_FIRST_SECONDS, EPMC_SECONDS, arxiv_id

log = logging.getLogger("dome_copilot.sources")

MAX_SUPPLEMENTARY_MB = 20
ALLOWED_SUPP_EXTENSIONS = {".pdf", ".doc", ".docx", ".txt"}
# Not fetched: raw and large data files do not help a DOME assessment of how a paper reports its
# work, and are often far too large to read.
EXCLUDED_SUPP_EXTENSIONS = {
    ".csv",
    ".tsv",
    ".xlsx",
    ".xls",
    ".zip",
    ".tar",
    ".gz",
    ".mat",
    ".dat",
    ".h5",
    ".hdf5",
    ".npz",
    ".npy",
    ".fasta",
    ".fastq",
    ".bam",
    ".vcf",
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".tif",
    ".tiff",
}
EPMC_REST = "https://www.ebi.ac.uk/europepmc/webservices/rest"
PMC_EFETCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"


def strip_xml_tags(xml_text: str) -> str:
    text = re.sub(r"<!DOCTYPE[^>]*>", "", xml_text, flags=re.DOTALL)
    text = re.sub(r"<[^>]+>", " ", text)
    # After the tags are gone, so that an escaped < in the text cannot start a tag.
    text = html.unescape(text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


def _write(outdir: str, name: str, data: str | bytes) -> str:
    path = os.path.join(outdir, name)
    if isinstance(data, str):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(data)
    else:
        with open(path, "wb") as handle:
            handle.write(data)
    return path


# The text in memory


class OpenPaper(NamedTuple):
    """The open text, where it came from, and the address of its licence when the text gives one."""

    text: str | None
    source: str | None
    licence_url: str | None = None


# The licence of the article in JATS, such as <license xlink:href="https://creativecommons.org/...">
# or a link to the licence in its <license-p>.
_LICENCE = re.compile(r"<license\b.*?</license>", re.DOTALL | re.IGNORECASE)
_CC_LINK = re.compile(
    r"https?://creativecommons\.org/(?:licenses|publicdomain)/[a-z0-9.\-/]+", re.IGNORECASE
)


def licence_url(xml_text: str) -> str | None:
    """The Creative Commons address in the licence of a JATS article, or None."""
    found = _LICENCE.search(xml_text)
    link = _CC_LINK.search(found.group(0)) if found else None
    return link.group(0) if link else None


def _epmc_xml(pmcid: str, seconds: float) -> str | None:
    """As `epmc_xml`, asked once. Raises one of FAULTS when Europe PMC could not be asked."""
    response = get(f"{EPMC_REST}/{pmcid}/fullTextXML", timeout=seconds)
    if response.status == 200 and response.text.strip():
        return response.text
    log.info("  [main text] Europe PMC fullTextXML not available (status=%s).", response.status)
    if response.status >= 500:
        raise ValueError("Europe PMC is not available")
    return None


def epmc_xml(pmcid: str) -> str | None:
    """The JATS XML of a paper in Europe PMC, or None when it has none."""
    # Europe PMC is sometimes slow for a while, so a fault is tried once more.
    for _ in range(2):
        try:
            return _epmc_xml(pmcid, EPMC_SECONDS)
        except FAULTS as error:
            log.info("  [main text] Europe PMC fullTextXML error: %s", type(error).__name__)
    return None


def pmc_xml(pmcid: str) -> str | None:
    """The JATS XML of a paper in PubMed Central, or None. For a paper that may not be downloaded
    PMC sends the details without a body, which counts as none."""
    number = pmcid.upper().removeprefix("PMC")
    if not re.fullmatch(r"[0-9]{1,9}", number):
        return None
    params = {"db": "pmc", "id": number, "tool": "dome_agent_skill", "email": CONTACT_EMAIL}
    try:
        response = get(PMC_EFETCH, params=params, timeout=15)
    except FAULTS as error:
        log.info("  [main text] PMC error: %s", type(error).__name__)
        return None
    if response.status == 200 and re.search(r"<body[\s>]", response.text):
        return response.text
    log.info("  [main text] PMC has no open text (status=%s).", response.status)
    return None


def _open_xml(pmcid: str) -> tuple[str | None, str]:
    """The XML and its source: Europe PMC when it answers soon, else PMC, else Europe PMC again
    with more time."""
    try:
        return _epmc_xml(pmcid, EPMC_FIRST_SECONDS), "Europe PMC"
    except FAULTS as error:
        log.info("  [main text] Europe PMC fullTextXML error: %s", type(error).__name__)
    xml = pmc_xml(pmcid)
    if xml:
        return xml, "PubMed Central"
    try:
        return _epmc_xml(pmcid, EPMC_SECONDS), "Europe PMC"
    except FAULTS as error:
        log.info("  [main text] Europe PMC fullTextXML error: %s", type(error).__name__)
        return None, "Europe PMC"


def epmc_text(pmcid: str) -> str | None:
    """The open text of a paper in Europe PMC, or None when it has none."""
    xml = epmc_xml(pmcid)
    return strip_xml_tags(xml) if xml else None


def preprint_text(doi: str, server: str) -> str | None:
    """The text of a bioRxiv or medRxiv preprint, from the jatsxml link of its /details."""
    try:
        response = get(f"https://api.{server}.org/details/{server}/{doi}", timeout=15)
        if response.status != 200:
            return None
        data = response.json()
        if data.get("messages", [{}])[0].get("status") != "ok":
            return None
        collection = data.get("collection", [])
        link = collection[-1].get("jatsxml") if collection else None
        if not link:
            return None
        xml = get(link, timeout=30)
    except (*FAULTS, AttributeError, IndexError) as error:
        log.info("  [main text] %s jatsxml fetch error: %s", server, type(error).__name__)
        return None
    if xml.status == 200 and xml.text.strip():
        return strip_xml_tags(xml.text)
    return None


def open_paper(pmcid: str = "", doi: str = "") -> OpenPaper:
    """The open text, where it came from and its licence address. A PDF is not read here."""
    if pmcid:
        xml, source = _open_xml(pmcid)
        text = strip_xml_tags(xml) if xml else None
        if text:
            return OpenPaper(text, source, licence_url(xml or ""))
    if doi.startswith("10.1101/"):
        for server in ("biorxiv", "medrxiv"):
            text = preprint_text(doi, server)
            if text:
                return OpenPaper(text, server.capitalize())
    return OpenPaper(None, None)


def open_text(pmcid: str = "", doi: str = "") -> tuple[str | None, str | None]:
    """The open text and where it came from, or (None, None). A PDF is not read here."""
    found = open_paper(pmcid, doi)
    return found.text, found.source


# The files on disk, for the agent skill


def fetch_main_text_epmc(pmcid: str, outdir: str) -> str | None:
    text = epmc_text(pmcid)
    if not text:
        return None
    path = _write(outdir, f"{pmcid}_main.txt", text)
    log.info("  [main text] Fetched full text XML via Europe PMC REST API: %s", path)
    return path


def fetch_supplementary_epmc(pmcid: str, outdir: str) -> tuple[list[str], list[dict[str, str]]]:
    kept: list[str] = []
    skipped: list[dict[str, str]] = []
    folder = os.path.join(outdir, "supplementary")
    try:
        response = get(f"{EPMC_REST}/{pmcid}/supplementaryFiles", timeout=60)
        if response.status != 200 or not response.content:
            log.info("  [supplementary] None available (status=%s).", response.status)
            return kept, skipped
        os.makedirs(folder, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                name = os.path.basename(info.filename)
                ext = os.path.splitext(name)[1].lower()
                size_mb = info.file_size / (1024 * 1024)
                if ext in EXCLUDED_SUPP_EXTENSIONS:
                    skipped.append(
                        {"name": name, "reason": f"excluded data/image file type ({ext})"}
                    )
                    continue
                if ext not in ALLOWED_SUPP_EXTENSIONS:
                    reason = f"not a parsable document type ({ext or 'no extension'})"
                    skipped.append({"name": name, "reason": reason})
                    continue
                if size_mb > MAX_SUPPLEMENTARY_MB:
                    reason = f"exceeds {MAX_SUPPLEMENTARY_MB} MB cap ({size_mb:.1f} MB)"
                    skipped.append({"name": name, "reason": reason})
                    continue
                with archive.open(info) as source:
                    kept.append(_write(folder, name, source.read()))
        log.info("  [supplementary] Kept %s file(s), skipped %s.", len(kept), len(skipped))
    except zipfile.BadZipFile:
        log.info("  [supplementary] The answer was not a zip, so this PMCID has no package.")
    except (*FAULTS, OSError) as error:
        log.info("  [supplementary] Error: %s", type(error).__name__)
    return kept, skipped


def fetch_main_pdf_direct(url: str, outdir: str, filename: str) -> str | None:
    try:
        response = get(url, timeout=30)
    except FAULTS as error:
        log.info("  [main text] Error fetching %s: %s", url, type(error).__name__)
        return None
    if response.status == 200 and response.content[:4] == b"%PDF":
        path = _write(outdir, filename, response.content)
        log.info("  [main text] Downloaded PDF: %s", path)
        return path
    log.info("  [main text] Not available at %s (status=%s).", url, response.status)
    return None


def fetch_main_text_preprint_server(doi: str, server: str, outdir: str) -> str | None:
    text = preprint_text(doi, server)
    if not text:
        return None
    path = _write(outdir, f"{server}_main.txt", text)
    log.info("  [main text] Fetched %s full text XML: %s", server, path)
    return path


def fetch(outdir: str, pmcid: str = "", doi: str = "") -> dict[str, Any]:
    """Saves what it finds in `outdir` and says what it saved, as fetch_fulltext.py prints it."""
    os.makedirs(outdir, exist_ok=True)
    main_text = None
    main_text_format = None
    supplementary: list[str] = []
    skipped: list[dict[str, str]] = []
    source = None
    if pmcid:
        log.info("Trying Europe PMC REST API for %s...", pmcid)
        main_text = fetch_main_text_epmc(pmcid, outdir)
        if main_text:
            source, main_text_format = "EuropePMC", "text"
            supplementary, skipped = fetch_supplementary_epmc(pmcid, outdir)
    found_id = arxiv_id(doi)
    if not main_text and found_id:
        log.info("Trying arXiv direct PDF for %s...", found_id)
        main_text = fetch_main_pdf_direct(
            f"https://arxiv.org/pdf/{found_id}", outdir, f"arxiv_{found_id}.pdf"
        )
        if main_text:
            source, main_text_format = "arXiv", "pdf"
    if not main_text and doi.startswith("10.1101/"):
        for server in ("biorxiv", "medrxiv"):
            log.info("Trying %s full text XML for %s...", server, doi)
            main_text = fetch_main_text_preprint_server(doi, server, outdir)
            if main_text:
                source, main_text_format = server.capitalize(), "text"
                break
    if main_text is None:
        log.info(
            "Could not retrieve full text from any source. The user must upload the PDF "
            "directly (e.g. an unpublished preprint)."
        )
    return {
        "main_text": main_text,
        "main_text_format": main_text_format,
        "supplementary": supplementary,
        "skipped_supplementary": skipped,
        "source": source,
        "needs_manual_upload": main_text is None,
    }
