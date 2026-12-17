"""Finds the publication details for a paper: title, authors, journal, year, DOI, PMID and PMCID.

Takes a DOI, a URL that holds a DOI, a PMC or PubMed URL, a PMCID or a PMID. It asks the NCBI
PMC ID Converter for the PMID and PMCID, then CrossRef, Zenodo, arXiv, bioRxiv, medRxiv and
Europe PMC in that order, and keeps the first answer. For a plain article URL it can look for a
citation_doi tag in the page.

Moved here from `skill/dome-agent-skill/scripts/resolve_publication.py`, which now calls this
module when the package is installed and keeps its own copy for when it is not. The skill took it
from dome-agent-skill, which adapted it from
DOME-Copilot-Data-Analysis/DOI_to_Metadata_Tool/DOI_EPMC_Metadata_to_JSON.py. The keys of the
result match the `publication` object of DOME schema v1.0.0, plus `source`, the service that
answered. A failure is `{"error": "..."}`.
"""

import logging
import re
import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import unquote

from .http import CONTACT_EMAIL, FAULTS, get

log = logging.getLogger("dome_copilot.sources")

ARXIV_API = "https://export.arxiv.org/api/query"
# A DOI, a PMID or a PMCID, alone or in a doi.org or PubMed address. Nothing else is looked up.
IDENTIFIER = re.compile(
    r"(?:https?://(?:dx\.)?doi\.org/)?10\.\d{4,9}/\S+|PMC\d{1,9}|\d{1,9}"
    r"|https?://pubmed\.ncbi\.nlm\.nih\.gov/\d{1,9}/?",
    re.IGNORECASE,
)
# The publication of DOME schema v1.0.0.
PUBLICATION_FIELDS = ("title", "authors", "journal", "year", "doi", "pmid", "pmcid")


# Input parsing


def clean_and_extract_doi(input_string: str) -> str | None:
    """A clean DOI from a possibly messy input, such as a URL or prefixed text."""
    if not input_string:
        return None
    match = re.search(r"(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)", unquote(input_string.strip()))
    if match:
        return match.group(1).rstrip(".,;)")
    return None


def extract_pmcid(input_string: str) -> str | None:
    match = re.search(r"PMC\d+", input_string, re.IGNORECASE)
    return match.group(0).upper() if match else None


def extract_pmid(input_string: str) -> str | None:
    match = re.search(r"pubmed(?:\.ncbi\.nlm\.nih\.gov)?/(\d+)", input_string, re.IGNORECASE)
    if match:
        return match.group(1)
    if re.fullmatch(r"\d{5,9}", input_string.strip()):
        return input_string.strip()
    return None


def find_doi_on_webpage(url: str) -> str | None:
    """Best effort: fetch a plain article URL and look for a citation_doi meta tag."""
    if not url.lower().startswith(("http://", "https://")):
        return None
    try:
        response = get(url, timeout=15, limit=10 * 1024 * 1024)
    except FAULTS as error:
        log.info("  [webpage lookup] %s", type(error).__name__)
        return None
    if response.status != 200:
        return None
    found = re.search(
        r"name=[\"']citation_doi[\"']\s+content=[\"']([^\"']+)[\"']",
        response.text,
        re.IGNORECASE,
    )
    return clean_and_extract_doi(found.group(1)) if found else None


# Identifiers


def get_ids_from_pmc_converter(
    doi: str | None = None, pmid: str | None = None, pmcid: str | None = None
) -> dict[str, str]:
    ident = doi or pmcid or pmid
    ids = {"pmid": pmid or "", "pmcid": pmcid or "", "doi": doi or ""}
    if not ident:
        return ids
    params = {"tool": "dome_agent_skill", "email": CONTACT_EMAIL, "ids": ident, "format": "json"}
    try:
        response = get("https://www.ncbi.nlm.nih.gov/pmc/utils/idconv/v1.0/", params=params)
        if response.status == 200:
            records = response.json().get("records", [])
            if records:
                ids["pmid"] = str(records[0].get("pmid", ids["pmid"]) or "")
                ids["pmcid"] = str(records[0].get("pmcid", ids["pmcid"]) or "")
                ids["doi"] = ids["doi"] or str(records[0].get("doi") or "")
    except (*FAULTS, AttributeError) as error:
        log.info("Warning: PMC ID Converter failed: %s", type(error).__name__)
    return ids


# Sources of the details


def _record(source: str, doi: str, /, **values: str) -> dict[str, str]:
    found = {"title": "", "authors": "", "journal": "", "year": "", "pmid": "", "pmcid": ""}
    return {**found, **values, "doi": values.get("doi", doi), "source": source}


def get_crossref_metadata(doi: str) -> dict[str, str] | None:
    try:
        response = get(f"https://api.crossref.org/works/{doi}")
        if response.status != 200:
            log.info("  [CrossRef] Failed with status: %s", response.status)
            return None
        item = response.json().get("message", {})
        titles = item.get("title", [])
        title = titles[0] if titles else ""
        if not title:
            return None
        authors = ", ".join(
            f"{a.get('family', '')} {a.get('given', '')}".strip()
            for a in item.get("author", [])
            if a.get("family") or a.get("given")
        )
        containers = item.get("container-title", [])
        journal = containers[0] if containers else ""
        if not journal:
            for institution in item.get("institution", []):
                name = institution.get("name", "").lower()
                if "biorxiv" in name:
                    journal = "BioRxiv (Preprint)"
                    break
                if "medrxiv" in name:
                    journal = "MedRxiv (Preprint)"
                    break
        if not journal:
            journal = item.get("publisher", "")
        if "10.1101/" in doi and (not journal or journal == "Cold Spring Harbor Laboratory"):
            log.info("  [CrossRef] CSHL DOI but server unclear, so trying bioRxiv and medRxiv.")
            return None
        year = ""
        for key in ("published-print", "published-online", "created"):
            parts = item.get(key, {}).get("date-parts")
            if parts and parts[0]:
                year = str(parts[0][0])
                break
        return _record("CrossRef", doi, title=title, authors=authors, journal=journal, year=year)
    except (*FAULTS, AttributeError, TypeError, IndexError) as error:
        log.info("  [CrossRef] Error: %s", type(error).__name__)
        return None


def parse_zenodo_record(record: dict[str, Any], source_doi: str) -> dict[str, str]:
    item = record.get("metadata", {})
    authors = ", ".join(a.get("name", "") for a in item.get("creators", []))
    published = item.get("publication_date", "")
    return _record(
        "Zenodo",
        source_doi,
        title=item.get("title", ""),
        authors=authors,
        journal="Zenodo",
        year=published.split("-")[0] if published else "",
    )


def get_zenodo_metadata(doi: str) -> dict[str, str] | None:
    match = re.search(r"10\.5281/zenodo\.(\d+)", doi)
    if match:
        try:
            response = get(f"https://zenodo.org/api/records/{match.group(1)}")
            if response.status == 200:
                return parse_zenodo_record(response.json(), doi)
        except (*FAULTS, AttributeError) as error:
            log.info("  [Zenodo] Direct lookup error: %s", type(error).__name__)
    try:
        response = get("https://zenodo.org/api/records", params={"q": doi})
        if response.status == 200:
            hits = response.json().get("hits", {}).get("hits", [])
            if hits:
                return parse_zenodo_record(hits[0], doi)
    except (*FAULTS, AttributeError) as error:
        log.info("  [Zenodo] Search error: %s", type(error).__name__)
    return None


def arxiv_id(doi: str) -> str | None:
    if not doi.startswith("10.48550/"):
        return None
    suffix = doi[len("10.48550/") :]
    return suffix[6:] if suffix.lower().startswith("arxiv.") else suffix


def get_arxiv_metadata(doi: str) -> dict[str, str] | None:
    found_id = arxiv_id(doi)
    params: dict[str, Any] = (
        {"id_list": found_id, "start": 0, "max_results": 1}
        if found_id
        else {"search_query": f"doi:{doi}", "start": 0, "max_results": 1}
    )
    try:
        response = get(ARXIV_API, params=params)
        if response.status != 200:
            return None
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        entry = ET.fromstring(response.content).find("atom:entry", ns)  # noqa: S314
        if entry is None:
            return None
        title = (entry.findtext("atom:title", default="", namespaces=ns) or "").strip()
        published = entry.findtext("atom:published", default="", namespaces=ns) or ""
        authors = ", ".join(
            a.findtext("atom:name", default="", namespaces=ns) or ""
            for a in entry.findall("atom:author", ns)
        )
        return _record(
            "arXiv",
            doi,
            title=title.replace("\n", " "),
            authors=authors,
            journal="arXiv (Preprint)",
            year=published[:4],
        )
    except (*FAULTS, ET.ParseError) as error:
        log.info("  [arXiv] Error: %s", type(error).__name__)
        return None


def get_biorxiv_medrxiv_metadata(doi: str, server: str) -> dict[str, str] | None:
    try:
        response = get(f"https://api.biorxiv.org/details/{server}/{doi}")
        if response.status != 200:
            return None
        data = response.json()
        if data.get("messages", [{}])[0].get("status") != "ok":
            return None
        collection = data.get("collection", [])
        if not collection:
            return None
        item = collection[-1]
        return _record(
            server.capitalize(),
            doi,
            title=item.get("title", ""),
            authors=item.get("authors", ""),
            journal=f"{server.capitalize()} (Preprint)",
            year=item.get("date", "").split("-")[0] if item.get("date") else "",
        )
    except (*FAULTS, AttributeError, IndexError) as error:
        log.info("  [%s] Error: %s", server, type(error).__name__)
        return None


# Europe PMC's search sometimes takes over 20 seconds, so it gets longer than the others, except
# where another service can answer in its place.
EPMC_SECONDS = 30.0
EPMC_FIRST_SECONDS = 8.0


def get_europe_pmc_metadata(
    pmid: str = "", pmcid: str = "", doi: str = "", seconds: float = EPMC_SECONDS
) -> dict[str, str] | None:
    if not pmid and not pmcid:
        return None
    query = f"ext_id:{pmid} src:med" if pmid else f"PMCID:{pmcid}"
    try:
        response = get(
            "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
            params={"query": query, "format": "json", "resultType": "core"},
            timeout=seconds,
        )
        if response.status != 200:
            return None
        results = response.json().get("resultList", {}).get("result", [])
        if not results:
            return None
        item = results[0]
        listed = item.get("authorList", {}).get("author", [])
        authors = (
            ", ".join(f"{a.get('lastName', '')} {a.get('firstName', '')}".strip() for a in listed)
            if listed
            else item.get("authorString", "")
        )
        return _record(
            "Europe PMC",
            doi,
            title=item.get("title", ""),
            authors=authors,
            journal=item.get("journalInfo", {}).get("journal", {}).get("title", ""),
            year=item.get("pubYear", ""),
            pmid=item.get("pmid", pmid),
            pmcid=item.get("pmcid", pmcid),
            doi=item.get("doi", doi),
        )
    except (*FAULTS, AttributeError) as error:
        log.info("  [EuropePMC] Error: %s", type(error).__name__)
        return None


# The whole lookup


def resolve(raw_input: str, *, webpage: bool = True) -> dict[str, str]:
    """The details of the paper, or `{"error": "..."}`.

    With `webpage` false a plain article URL is not fetched, so only the identifier is used.
    """
    log.info("Input: %s", raw_input)
    doi = clean_and_extract_doi(raw_input)
    pmcid = extract_pmcid(raw_input)
    pmid = extract_pmid(raw_input) if not pmcid else None

    if not doi and not pmcid and not pmid and webpage:
        log.info("No DOI, PMCID or PMID in the input, so looking for a DOI on the web page.")
        doi = find_doi_on_webpage(raw_input)
    if not doi and not pmcid and not pmid:
        return {"error": f"Could not resolve a DOI, PMCID, or PMID from input: {raw_input!r}"}

    ids = get_ids_from_pmc_converter(doi=doi, pmid=pmid, pmcid=pmcid)
    if ids["pmid"]:
        log.info("  Found PMID: %s", ids["pmid"])
    if ids["pmcid"]:
        log.info("  Found PMCID: %s", ids["pmcid"])

    metadata = None
    if doi:
        log.info("Attempting CrossRef...")
        metadata = get_crossref_metadata(doi)
        if not metadata:
            log.info("Checking Zenodo...")
            metadata = get_zenodo_metadata(doi)
        if not metadata:
            log.info("Checking arXiv...")
            metadata = get_arxiv_metadata(doi)
        if not metadata:
            log.info("Checking bioRxiv...")
            metadata = get_biorxiv_medrxiv_metadata(doi, "biorxiv")
        if not metadata:
            log.info("Checking medRxiv...")
            metadata = get_biorxiv_medrxiv_metadata(doi, "medrxiv")
    if not metadata and (ids["pmid"] or ids["pmcid"]):
        log.info("Attempting Europe PMC...")
        # With a DOI from PMC there is CrossRef to fall back on, so Europe PMC gets less time.
        backup = "" if doi else ids["doi"]
        metadata = get_europe_pmc_metadata(
            pmid=ids["pmid"],
            pmcid=ids["pmcid"],
            doi=doi or "",
            seconds=EPMC_FIRST_SECONDS if backup else EPMC_SECONDS,
        )
        if not metadata and backup:
            log.info("Attempting CrossRef with the DOI from PMC...")
            metadata = get_crossref_metadata(backup)
    if not metadata:
        return {
            "error": f"Could not retrieve metadata for {raw_input!r} from any source "
            "(tried CrossRef, Zenodo, arXiv, bioRxiv/medRxiv, Europe PMC)."
        }
    if not metadata["pmid"] and ids["pmid"]:
        metadata["pmid"] = ids["pmid"]
    if not metadata["pmcid"] and ids["pmcid"]:
        metadata["pmcid"] = ids["pmcid"]
    return metadata


def publication(identifier: str) -> dict[str, str] | None:
    """The publication fields of DOME schema v1.0.0 and `source` for a DOI, PMID or PMCID.

    None when the identifier is not one, or when no service knows the paper. No web page is
    fetched. The local server and `dome-copilot run` both look a paper up through this.
    """
    given = identifier.strip()
    if not IDENTIFIER.fullmatch(given):
        return None
    found = resolve(given, webpage=False)
    if "error" in found:
        return None
    kept = {k: str(found.get(k) or "").strip() for k in PUBLICATION_FIELDS}
    return {**kept, "source": str(found.get("source") or "")}
