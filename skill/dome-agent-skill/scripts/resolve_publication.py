#!/usr/bin/env python3
"""Finds the publication details for a paper: title, authors, journal, year, DOI, PMID and PMCID.

Takes a DOI, a URL that holds a DOI, a PMC or PubMed URL, a PMCID or a PMID. It asks the NCBI
PMC ID Converter for the PMID and PMCID, then CrossRef, Zenodo, arXiv, bioRxiv, medRxiv and
Europe PMC in that order, and keeps the first answer. For a plain article URL it looks for a
citation_doi tag in the page.

Carried over from dome-agent-skill, which adapted it from
DOME-Copilot-Data-Analysis/DOI_to_Metadata_Tool/DOI_EPMC_Metadata_to_JSON.py. The output keys
match the `publication` object of DOME schema v1.0.0, plus `source`, the service that answered.

Usage:
    python3 resolve_publication.py "<doi-or-url-or-pmcid-or-pmid>" [--out FILE]

Progress goes to stderr and only the JSON result to stdout. Exit code 0 on success, 1 on failure,
with {"error": "..."} on stdout.

When the dome_copilot package is installed, the lookup runs in dome_copilot.sources.resolve, and
the copy below is used only when it is not.
"""

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET

try:  # The dome_copilot package holds the same code. This copy is used when it is not installed.
    from dome_copilot.sources import resolve as _package
except ImportError:
    _package = None

CONTACT_EMAIL = "contact@dome-ml.org"
USER_AGENT = f"DomeAgentSkill/1.0 (mailto:{CONTACT_EMAIL})"


def log(msg: str) -> None:
    print(msg, file=sys.stderr)


def _requests():
    """requests is needed only by the copy below, when the package is not installed."""
    import requests

    return requests


# ── Input parsing ────────────────────────────────────────────────────────────

def clean_and_extract_doi(input_string: str) -> str | None:
    """Extract a clean DOI from a possibly messy input (URL, prefixed text, etc.)."""
    if not input_string:
        return None
    s = input_string.strip()
    try:
        from urllib.parse import unquote
        s = unquote(s)
    except Exception:
        pass
    match = re.search(r'(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)', s)
    if match:
        return match.group(1).rstrip('.,;)')
    return None


def extract_pmcid(input_string: str) -> str | None:
    match = re.search(r'PMC\d+', input_string, re.IGNORECASE)
    return match.group(0).upper() if match else None


def extract_pmid(input_string: str) -> str | None:
    match = re.search(r'pubmed(?:\.ncbi\.nlm\.nih\.gov)?/(\d+)', input_string, re.IGNORECASE)
    if match:
        return match.group(1)
    if re.fullmatch(r'\d{5,9}', input_string.strip()):
        return input_string.strip()
    return None


def find_doi_on_webpage(url: str) -> str | None:
    """Best-effort: fetch a plain article URL and look for a citation_doi meta tag."""
    if not url.lower().startswith(("http://", "https://")):
        return None
    try:
        resp = _requests().get(url, headers={"User-Agent": USER_AGENT}, timeout=15)
        if resp.status_code != 200:
            return None
        m = re.search(
            r'name=["\']citation_doi["\']\s+content=["\']([^"\']+)["\']',
            resp.text, re.IGNORECASE,
        )
        if m:
            return clean_and_extract_doi(m.group(1))
    except Exception as exc:
        log(f"  [webpage lookup] Error: {exc}")
    return None


# ── ID cross-referencing ─────────────────────────────────────────────────────

def get_ids_from_pmc_converter(doi: str | None = None, pmid: str | None = None,
                                pmcid: str | None = None) -> dict:
    url = "https://www.ncbi.nlm.nih.gov/pmc/utils/idconv/v1.0/"
    ident = doi or pmcid or pmid
    if not ident:
        return {"pmid": "", "pmcid": ""}
    params = {"tool": "dome_agent_skill", "email": CONTACT_EMAIL, "ids": ident, "format": "json"}
    ids = {"pmid": pmid or "", "pmcid": pmcid or ""}
    try:
        response = _requests().get(url, params=params, timeout=10)
        if response.status_code == 200:
            records = response.json().get("records", [])
            if records:
                record = records[0]
                ids["pmid"] = record.get("pmid", ids["pmid"])
                ids["pmcid"] = record.get("pmcid", ids["pmcid"])
    except Exception as exc:
        log(f"Warning: PMC ID Converter failed: {exc}")
    return ids


# ── Metadata sources ─────────────────────────────────────────────────────────

def get_crossref_metadata(doi: str) -> dict | None:
    try:
        headers = {"User-Agent": USER_AGENT}
        response = _requests().get(f"https://api.crossref.org/works/{doi}", headers=headers, timeout=10)
        if response.status_code != 200:
            log(f"  [CrossRef] Failed with status: {response.status_code}")
            return None
        item = response.json().get("message", {})
        title_list = item.get("title", [])
        title = title_list[0] if title_list else ""
        if not title:
            return None
        authors = ", ".join(
            f"{a.get('family', '')} {a.get('given', '')}".strip()
            for a in item.get("author", []) if a.get("family") or a.get("given")
        )
        journal = ""
        container_title = item.get("container-title", [])
        if container_title:
            journal = container_title[0]
        if not journal:
            for inst in item.get("institution", []):
                name = inst.get("name", "").lower()
                if "biorxiv" in name:
                    journal = "BioRxiv (Preprint)"
                    break
                if "medrxiv" in name:
                    journal = "MedRxiv (Preprint)"
                    break
        if not journal:
            journal = item.get("publisher", "")
        if "10.1101/" in doi and (not journal or journal == "Cold Spring Harbor Laboratory"):
            log("  [CrossRef] CSHL DOI but server unclear, falling back to bioRxiv/medRxiv APIs.")
            return None
        year = ""
        for key in ("published-print", "published-online", "created"):
            date_parts = item.get(key, {}).get("date-parts")
            if date_parts and date_parts[0]:
                year = str(date_parts[0][0])
                break
        return {"title": title, "authors": authors, "journal": journal, "year": year,
                "pmid": "", "pmcid": "", "doi": doi, "source": "CrossRef"}
    except Exception as exc:
        log(f"  [CrossRef] Error: {exc}")
        return None


def parse_zenodo_record(record: dict, source_doi: str) -> dict:
    item = record.get("metadata", {})
    authors = ", ".join(a.get("name", "") for a in item.get("creators", []))
    pub_date = item.get("publication_date", "")
    year = pub_date.split("-")[0] if pub_date else ""
    return {"title": item.get("title", ""), "authors": authors, "journal": "Zenodo",
            "year": year, "pmid": "", "pmcid": "", "doi": source_doi, "source": "Zenodo"}


def get_zenodo_metadata(doi: str) -> dict | None:
    match = re.search(r'10\.5281/zenodo\.(\d+)', doi)
    if match:
        try:
            response = _requests().get(f"https://zenodo.org/api/records/{match.group(1)}", timeout=10)
            if response.status_code == 200:
                return parse_zenodo_record(response.json(), doi)
        except Exception as exc:
            log(f"  [Zenodo] Direct lookup error: {exc}")
    try:
        response = _requests().get("https://zenodo.org/api/records", params={"q": doi}, timeout=10)
        if response.status_code == 200:
            hits = response.json().get("hits", {}).get("hits", [])
            if hits:
                return parse_zenodo_record(hits[0], doi)
    except Exception as exc:
        log(f"  [Zenodo] Search error: {exc}")
    return None


def get_arxiv_metadata(doi: str) -> dict | None:
    arxiv_id = None
    if doi.startswith("10.48550/"):
        suffix = doi[len("10.48550/"):]
        arxiv_id = suffix[6:] if suffix.lower().startswith("arxiv.") else suffix
    params = {"id_list": arxiv_id, "start": 0, "max_results": 1} if arxiv_id else \
        {"search_query": f"doi:{doi}", "start": 0, "max_results": 1}
    try:
        response = _requests().get("http://export.arxiv.org/api/query", params=params, timeout=10)
        if response.status_code != 200:
            return None
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        entry = ET.fromstring(response.content).find("atom:entry", ns)
        if entry is None:
            return None
        title = (entry.findtext("atom:title", default="", namespaces=ns) or "").strip().replace("\n", " ")
        published = entry.findtext("atom:published", default="", namespaces=ns)
        year = published[:4] if published else ""
        authors = ", ".join(
            a.findtext("atom:name", default="", namespaces=ns) for a in entry.findall("atom:author", ns)
        )
        return {"title": title, "authors": authors, "journal": "arXiv (Preprint)", "year": year,
                "pmid": "", "pmcid": "", "doi": doi, "source": "arXiv"}
    except Exception as exc:
        log(f"  [arXiv] Error: {exc}")
        return None


def get_biorxiv_medrxiv_metadata(doi: str, server: str) -> dict | None:
    try:
        response = _requests().get(f"https://api.biorxiv.org/details/{server}/{doi}", timeout=10)
        if response.status_code != 200:
            return None
        data = response.json()
        if data.get("messages", [{}])[0].get("status") != "ok":
            return None
        collection = data.get("collection", [])
        if not collection:
            return None
        item = collection[-1]
        return {"title": item.get("title", ""), "authors": item.get("authors", ""),
                "journal": f"{server.capitalize()} (Preprint)",
                "year": item.get("date", "").split("-")[0] if item.get("date") else "",
                "pmid": "", "pmcid": "", "doi": doi, "source": server.capitalize()}
    except Exception as exc:
        log(f"  [{server}] Error: {exc}")
        return None


def get_europe_pmc_metadata(pmid: str = "", pmcid: str = "", doi: str = "") -> dict | None:
    if not pmid and not pmcid:
        return None
    query = f"ext_id:{pmid} src:med" if pmid else f"PMCID:{pmcid}"
    try:
        response = _requests().get(
            "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
            params={"query": query, "format": "json", "resultType": "core"}, timeout=10,
        )
        response.raise_for_status()
        results = response.json().get("resultList", {}).get("result", [])
        if not results:
            return None
        item = results[0]
        author_list = item.get("authorList", {}).get("author", [])
        authors = (", ".join(f"{a.get('lastName', '')} {a.get('firstName', '')}".strip() for a in author_list)
                   if author_list else item.get("authorString", ""))
        return {
            "title": item.get("title", ""), "authors": authors,
            "journal": item.get("journalInfo", {}).get("journal", {}).get("title", ""),
            "year": item.get("pubYear", ""), "pmid": item.get("pmid", pmid),
            "pmcid": item.get("pmcid", pmcid), "doi": item.get("doi", doi), "source": "Europe PMC",
        }
    except Exception as exc:
        log(f"  [EuropePMC] Error: {exc}")
        return None


# ── Main resolution flow ─────────────────────────────────────────────────────

def resolve(raw_input: str) -> dict:
    log(f"Input: {raw_input}")

    doi = clean_and_extract_doi(raw_input)
    pmcid = extract_pmcid(raw_input)
    pmid = extract_pmid(raw_input) if not pmcid else None

    if not doi and not pmcid and not pmid:
        log("No DOI/PMCID/PMID pattern in input, trying to resolve a DOI from the webpage...")
        doi = find_doi_on_webpage(raw_input)

    if not doi and not pmcid and not pmid:
        return {"error": f"Could not resolve a DOI, PMCID, or PMID from input: {raw_input!r}"}

    ids = get_ids_from_pmc_converter(doi=doi, pmid=pmid, pmcid=pmcid)
    if ids["pmid"]:
        log(f"  Found PMID: {ids['pmid']}")
    if ids["pmcid"]:
        log(f"  Found PMCID: {ids['pmcid']}")

    metadata = None
    if doi:
        log("Attempting CrossRef...")
        metadata = get_crossref_metadata(doi)
        if not metadata:
            log("Checking Zenodo...")
            metadata = get_zenodo_metadata(doi)
        if not metadata:
            log("Checking arXiv...")
            metadata = get_arxiv_metadata(doi)
        if not metadata:
            log("Checking bioRxiv...")
            metadata = get_biorxiv_medrxiv_metadata(doi, "biorxiv")
        if not metadata:
            log("Checking medRxiv...")
            metadata = get_biorxiv_medrxiv_metadata(doi, "medrxiv")

    if not metadata and (ids["pmid"] or ids["pmcid"]):
        log("Attempting Europe PMC...")
        metadata = get_europe_pmc_metadata(pmid=ids["pmid"], pmcid=ids["pmcid"], doi=doi or "")

    if not metadata:
        return {"error": f"Could not retrieve metadata for {raw_input!r} from any source "
                          f"(tried CrossRef, Zenodo, arXiv, bioRxiv/medRxiv, Europe PMC)."}

    if not metadata["pmid"] and ids["pmid"]:
        metadata["pmid"] = ids["pmid"]
    if not metadata["pmcid"] and ids["pmcid"]:
        metadata["pmcid"] = ids["pmcid"]

    return metadata


def main() -> None:
    parser = argparse.ArgumentParser(description="Resolve DOME publication metadata from a DOI/URL/PMCID/PMID.")
    parser.add_argument("input", help="DOI, article/PMC/PubMed URL, PMCID, or PMID")
    parser.add_argument("--out", help="Optional file path to also write the JSON result to")
    args = parser.parse_args()

    if _package is not None:
        import logging

        logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(message)s")
        result = _package.resolve(args.input)
    else:
        result = resolve(args.input)
    output = json.dumps(result, indent=2)
    print(output)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(output)
        log(f"Saved to: {args.out}")

    sys.exit(1 if "error" in result else 0)


if __name__ == "__main__":
    main()
