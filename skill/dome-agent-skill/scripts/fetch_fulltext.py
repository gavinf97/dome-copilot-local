#!/usr/bin/env python3
"""Fetches the main text of a paper and its supplementary documents.

Uses the PMCID and DOI found by resolve_publication.py, in this order:
  1. PMCID known: the Europe PMC REST API, `/fullTextXML` for the article (saved as plain text)
     and `/supplementaryFiles` (one zip, filtered here by type and size). The europepmc.org
     `?pdf=render` link and the NCBI FTP `oa_package` path returned 404 when this was written.
  2. No PMCID and an arXiv DOI (10.48550/...): the PDF from https://arxiv.org/pdf/{id}.
  3. No PMCID and a bioRxiv or medRxiv DOI (10.1101/...): the server's /details API gives a
     `jatsxml` link, saved as plain text like the Europe PMC text.
  4. Nothing found: needs_manual_upload is true, and the person is asked for the PDF.

Only PDF, DOC, DOCX and TXT supplementary files up to 20 MB are kept. Data files, images and
larger files are listed in skipped_supplementary with the reason.

Carried over from dome-agent-skill. When the dome_copilot package is installed, the work runs in
dome_copilot.sources.fulltext, and the copy below is used only when it is not.

Usage:
    python3 fetch_fulltext.py --outdir DIR [--pmcid PMCXXXXXXX] [--doi 10.xxxx/yyyy]

Prints one JSON object on stdout:
    {
      "main_text": "path/or/null",
      "main_text_format": "text" | "pdf" | null,
      "supplementary": ["path1", "path2", ...],
      "skipped_supplementary": [{"name": "...", "reason": "..."}],
      "source": "EuropePMC" | "arXiv" | "Biorxiv" | "Medrxiv" | null,
      "needs_manual_upload": true/false
    }
"""

import argparse
import html
import io
import json
import os
import re
import sys
import zipfile

try:  # The dome_copilot package holds the same code. This copy is used when it is not installed.
    from dome_copilot.sources import fulltext as _package
except ImportError:
    _package = None

MAX_SUPPLEMENTARY_MB = 20
ALLOWED_SUPP_EXTENSIONS = {".pdf", ".doc", ".docx", ".txt"}
# Explicitly not fetched: raw/large data files are not useful for a DOME
# reporting-transparency assessment and are often far too large to process.
EXCLUDED_SUPP_EXTENSIONS = {
    ".csv", ".tsv", ".xlsx", ".xls", ".zip", ".tar", ".gz", ".mat", ".dat",
    ".h5", ".hdf5", ".npz", ".npy", ".fasta", ".fastq", ".bam", ".vcf",
    ".jpg", ".jpeg", ".png", ".gif", ".tif", ".tiff",
}
USER_AGENT = "DomeAgentSkill/1.0 (mailto:contact@dome-ml.org)"


def log(msg: str) -> None:
    print(msg, file=sys.stderr)


def _requests():
    """requests is needed only by the copy below, when the package is not installed."""
    import requests

    return requests


def strip_xml_tags(xml_text: str) -> str:
    text = re.sub(r"<!DOCTYPE[^>]*>", "", xml_text, flags=re.DOTALL)
    text = re.sub(r"<[^>]+>", " ", text)
    # After the tags are gone, so that an escaped < in the text cannot start a tag.
    text = html.unescape(text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


# ── PMC / Europe PMC ─────────────────────────────────────────────────────────

def fetch_main_text_epmc(pmcid: str, outdir: str) -> str | None:
    url = f"https://www.ebi.ac.uk/europepmc/webservices/rest/{pmcid}/fullTextXML"
    try:
        r = _requests().get(url, headers={"User-Agent": USER_AGENT}, timeout=30)
        if r.status_code == 200 and r.text.strip():
            text = strip_xml_tags(r.text)
            path = os.path.join(outdir, f"{pmcid}_main.txt")
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            log(f"  [main text] Fetched full text XML via Europe PMC REST API: {path}")
            return path
        log(f"  [main text] Europe PMC fullTextXML not available (status={r.status_code}).")
    except Exception as exc:
        log(f"  [main text] Europe PMC fullTextXML error: {exc}")
    return None


def fetch_supplementary_epmc(pmcid: str, outdir: str) -> tuple[list[str], list[dict]]:
    kept: list[str] = []
    skipped: list[dict] = []
    supp_dir = os.path.join(outdir, "supplementary")

    url = f"https://www.ebi.ac.uk/europepmc/webservices/rest/{pmcid}/supplementaryFiles"
    try:
        r = _requests().get(url, headers={"User-Agent": USER_AGENT}, timeout=60)
        if r.status_code != 200 or not r.content:
            log(f"  [supplementary] No supplementary files available (status={r.status_code}).")
            return kept, skipped

        os.makedirs(supp_dir, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                name = os.path.basename(info.filename)
                ext = os.path.splitext(name)[1].lower()
                size_mb = info.file_size / (1024 * 1024)

                if ext in EXCLUDED_SUPP_EXTENSIONS:
                    skipped.append({"name": name, "reason": f"excluded data/image file type ({ext})"})
                    continue
                if ext not in ALLOWED_SUPP_EXTENSIONS:
                    skipped.append({"name": name, "reason": f"not a parsable document type ({ext or 'no extension'})"})
                    continue
                if size_mb > MAX_SUPPLEMENTARY_MB:
                    skipped.append({"name": name, "reason": f"exceeds {MAX_SUPPLEMENTARY_MB} MB cap ({size_mb:.1f} MB)"})
                    continue

                dest = os.path.join(supp_dir, name)
                with zf.open(info) as src, open(dest, "wb") as out:
                    out.write(src.read())
                kept.append(dest)

        log(f"  [supplementary] Kept {len(kept)} file(s), skipped {len(skipped)}.")
    except zipfile.BadZipFile:
        log("  [supplementary] Response was not a valid zip (no supplementary package for this PMCID).")
    except Exception as exc:
        log(f"  [supplementary] Error: {exc}")

    return kept, skipped


# ── arXiv / bioRxiv / medRxiv ────────────────────────────────────────────────

def fetch_main_pdf_direct(url: str, outdir: str, filename: str) -> str | None:
    try:
        r = _requests().get(url, timeout=30, allow_redirects=True, headers={"User-Agent": USER_AGENT})
        if r.status_code == 200 and r.content[:4] == b"%PDF":
            path = os.path.join(outdir, filename)
            with open(path, "wb") as f:
                f.write(r.content)
            log(f"  [main text] Downloaded PDF: {path}")
            return path
        log(f"  [main text] Not available at {url} (status={r.status_code}).")
    except Exception as exc:
        log(f"  [main text] Error fetching {url}: {exc}")
    return None


def fetch_main_text_preprint_server(doi: str, server: str, outdir: str) -> str | None:
    """Use the server's own /details API to find a jatsxml URL, then fetch + strip it."""
    try:
        r = _requests().get(f"https://api.{server}.org/details/{server}/{doi}", timeout=15)
        if r.status_code != 200:
            return None
        data = r.json()
        if data.get("messages", [{}])[0].get("status") != "ok":
            return None
        collection = data.get("collection", [])
        if not collection:
            return None
        jatsxml_url = collection[-1].get("jatsxml")
        if not jatsxml_url:
            return None
        xr = _requests().get(jatsxml_url, headers={"User-Agent": USER_AGENT}, timeout=30, allow_redirects=True)
        if xr.status_code == 200 and xr.text.strip():
            text = strip_xml_tags(xr.text)
            path = os.path.join(outdir, f"{server}_main.txt")
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            log(f"  [main text] Fetched {server} full text XML: {path}")
            return path
    except Exception as exc:
        log(f"  [main text] {server} jatsxml fetch error: {exc}")
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch main text + parsable supplementary files for a paper.")
    parser.add_argument("--outdir", required=True, help="Directory to save downloaded files into")
    parser.add_argument("--pmcid", default="", help="PubMed Central ID (e.g. PMC1234567)")
    parser.add_argument("--doi", default="", help="DOI, used for arXiv/bioRxiv/medRxiv fallback")
    args = parser.parse_args()

    os.makedirs(args.outdir, exist_ok=True)

    if _package is not None:
        import logging

        logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(message)s")
        result = _package.fetch(args.outdir, pmcid=args.pmcid, doi=args.doi)
        print(json.dumps(result, indent=2))
        sys.exit(0 if result["main_text"] else 1)

    main_text = None
    main_text_format = None
    supplementary: list[str] = []
    skipped: list[dict] = []
    source = None

    if args.pmcid:
        log(f"Trying Europe PMC REST API for {args.pmcid}...")
        main_text = fetch_main_text_epmc(args.pmcid, args.outdir)
        if main_text:
            source = "EuropePMC"
            main_text_format = "text"
            supplementary, skipped = fetch_supplementary_epmc(args.pmcid, args.outdir)

    if not main_text and args.doi.startswith("10.48550/"):
        arxiv_id = args.doi[len("10.48550/"):]
        if arxiv_id.lower().startswith("arxiv."):
            arxiv_id = arxiv_id[6:]
        log(f"Trying arXiv direct PDF for {arxiv_id}...")
        main_text = fetch_main_pdf_direct(f"https://arxiv.org/pdf/{arxiv_id}", args.outdir, f"arxiv_{arxiv_id}.pdf")
        if main_text:
            source = "arXiv"
            main_text_format = "pdf"

    if not main_text and args.doi.startswith("10.1101/"):
        for server in ("biorxiv", "medrxiv"):
            log(f"Trying {server} full text XML for {args.doi}...")
            main_text = fetch_main_text_preprint_server(args.doi, server, args.outdir)
            if main_text:
                source = server.capitalize()
                main_text_format = "text"
                break

    result = {
        "main_text": main_text,
        "main_text_format": main_text_format,
        "supplementary": supplementary,
        "skipped_supplementary": skipped,
        "source": source,
        "needs_manual_upload": main_text is None,
    }
    if main_text is None:
        log("Could not retrieve full text from any source. "
            "The user must upload the PDF directly (e.g. an unpublished preprint).")

    print(json.dumps(result, indent=2))
    sys.exit(0 if main_text else 1)


if __name__ == "__main__":
    main()
