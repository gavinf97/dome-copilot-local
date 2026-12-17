"""Whether a paper is open access, under which licence, and its open PDF.

Europe PMC's search with `resultType=core` gives for each paper `license` (such as "cc by"),
`isOpenAccess`, `hasPDF` and the PMCID. `access` reads those, and `licence` turns the licence into
a name and the address of its Creative Commons deed, with the version from the licence in the
paper's XML when there is one.

`pdf` downloads the open PDF of a paper, in memory. It asks PMC Article Datasets first: the copy of
the PMC open access set that NCBI keeps on Amazon S3 in the public `pmc-oa-opendata` bucket. Each
version of an article there has a JSON file with its licence, whether it is in the open access set,
and the address and md5 sum of its PDF. NCBI's older OA web service (oa.fcgi) answers 404 now, and
PMC's own article pages ask a browser to pass a check first. When the bucket fails, Europe PMC's
render link is tried, which in December 2026 also sits behind a check for browsers, so it seldom
works for an app.

Only https on the hosts in PDF_HOSTS is asked for the PDF, redirects included. A PDF is fetched
only for a paper in the open access set under a Creative Commons licence, up to MAX_PDF bytes, and
kept only when it starts with %PDF- and matches its md5 sum when one is given. Nothing is written
to disk.
"""

import hashlib
import logging
import re
from dataclasses import dataclass

from .http import FAULTS, TooLarge, get
from .resolve import EPMC_FIRST_SECONDS, EPMC_SECONDS

log = logging.getLogger("dome_copilot.sources")

EPMC_SEARCH = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
PMC_BUCKET = "pmc-oa-opendata.s3.amazonaws.com"
EPMC_SITE = "europepmc.org"
PDF_HOSTS = frozenset({PMC_BUCKET, EPMC_SITE})
# The largest PDF the page takes for one file.
MAX_PDF = 20 * 1024 * 1024
# A listing of the bucket or the JSON of one article is a few kilobytes.
MAX_SMALL = 1024 * 1024

# The Creative Commons licences as Europe PMC names them, with their name and the path of the deed.
CREATIVE_COMMONS = {
    "cc by": ("CC BY", "licenses/by"),
    "cc by-sa": ("CC BY-SA", "licenses/by-sa"),
    "cc by-nd": ("CC BY-ND", "licenses/by-nd"),
    "cc by-nc": ("CC BY-NC", "licenses/by-nc"),
    "cc by-nc-sa": ("CC BY-NC-SA", "licenses/by-nc-sa"),
    "cc by-nc-nd": ("CC BY-NC-ND", "licenses/by-nc-nd"),
    "cc0": ("CC0", "publicdomain/zero"),
}
_BY_PATH = {path: code for code, (_, path) in CREATIVE_COMMONS.items()}
_DEED = re.compile(
    r"creativecommons\.org/((?:licenses/[a-z\-]+)|publicdomain/zero)/(\d\.\d)", re.IGNORECASE
)


class NoPdf(Exception):
    """The open PDF could not be downloaded. `reason` is a plain sentence for the person."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


FAILED = "The PDF could not be downloaded, so add it yourself."
TOO_LARGE = f"The PDF is larger than {MAX_PDF // (1024 * 1024)} MB, so it was not downloaded."
NOT_OPEN = "This paper has no open licence, so its PDF is not downloaded."


@dataclass(frozen=True)
class Access:
    """What Europe PMC says about a paper. `code` is its licence in lower case, such as "cc by"."""

    open_access: bool = False
    code: str | None = None
    has_pdf: bool = False
    pmcid: str = ""

    @property
    def open_pdf(self) -> bool:
        """An open PDF may be fetched: open access, a Creative Commons licence and a PMCID."""
        return (
            self.open_access and self.code in CREATIVE_COMMONS and self.has_pdf and bool(self.pmcid)
        )


def _code(given: object) -> str | None:
    text = " ".join(str(given or "").lower().split())
    return text or None


def access(pmcid: str = "", pmid: str = "", doi: str = "") -> Access | None:
    """Whether the paper is open, from Europe PMC, or from PMC when Europe PMC does not answer.
    An empty Access when Europe PMC does not know the paper, and None when neither could be
    asked, so the page can say that the licence was not checked."""
    found = _access_in_europe_pmc(pmcid, pmid, doi)
    return _access_in_pmc(pmcid) if found is None and pmcid else found


def _access_in_pmc(pmcid: str) -> Access | None:
    try:
        _, record = _bucket_record(pmcid)
    except NoPdf:
        return None
    return Access(
        open_access=record.get("is_pmc_openaccess") is True,
        code=_code(record.get("license_code")),
        has_pdf=bool(record.get("pdf_url")),
        pmcid=pmcid.upper(),
    )


def _access_in_europe_pmc(pmcid: str, pmid: str, doi: str) -> Access | None:
    if pmcid:
        query = f"PMCID:{pmcid}"
    elif pmid:
        query = f"ext_id:{pmid} src:med"
    elif doi and '"' not in doi:
        query = f'DOI:"{doi}"'
    else:
        return Access()
    try:
        response = get(
            EPMC_SEARCH,
            params={"query": query, "format": "json", "resultType": "core", "pageSize": 5},
            # Its search sometimes takes over 20 seconds, so it gets that long only when there is
            # no PMCID to ask PMC with.
            timeout=EPMC_FIRST_SECONDS if pmcid else EPMC_SECONDS,
            limit=MAX_SMALL * 4,
        )
        if response.status != 200:
            log.info("  [licence] Europe PMC answered %s.", response.status)
            return None
        results = response.json().get("resultList", {}).get("result", [])
    except (*FAULTS, AttributeError) as error:
        log.info("  [licence] Europe PMC error: %s", type(error).__name__)
        return None
    for item in results if isinstance(results, list) else []:
        if not isinstance(item, dict) or not _same(item, pmcid, pmid, doi):
            continue
        return Access(
            open_access=item.get("isOpenAccess") == "Y",
            code=_code(item.get("license")),
            has_pdf=item.get("hasPDF") == "Y",
            pmcid=str(item.get("pmcid") or ""),
        )
    return Access()


def _same(item: dict, pmcid: str, pmid: str, doi: str) -> bool:
    if pmcid:
        return str(item.get("pmcid") or "").upper() == pmcid.upper()
    if pmid:
        return str(item.get("pmid") or "") == pmid
    return str(item.get("doi") or "").lower() == doi.lower()


def licence(code: str | None, url: str | None = None) -> tuple[str | None, str | None]:
    """The name of the licence and the address of its deed, such as ("CC BY 4.0", "https://...").

    The version comes from `url`, the licence address in the paper, when it is the same licence.
    Without a version a Creative Commons licence has no deed address, as its versions differ,
    except CC0, which has one version. A licence that is not Creative Commons keeps its name."""
    found = _DEED.search(url or "")
    if code is None and found:
        code = _BY_PATH.get(found.group(1).lower())
    if code is None:
        return None, None
    if code not in CREATIVE_COMMONS:
        return code, None
    name, path = CREATIVE_COMMONS[code]
    version = found.group(2) if found and found.group(1).lower() == path else None
    if path == "publicdomain/zero":
        version = "1.0"
    if not version:
        return name, None
    shown = name if code == "cc0" else f"{name} {version}"
    return shown, f"https://creativecommons.org/{path}/{version}/"


def pdf(pmcid: str) -> bytes:
    """The open PDF of the paper, or NoPdf with the reason.

    The caller has checked with `access` that Europe PMC lists the paper as open access under a
    Creative Commons licence. PMC Article Datasets is asked again, and a paper that it lists as
    not open, or not under such a licence, is refused there and then."""
    if not re.fullmatch(r"PMC\d{1,9}", pmcid):
        raise NoPdf(FAILED)
    try:
        return _from_pmc_bucket(pmcid)
    except NoPdf as refused:
        if refused.reason != FAILED:
            raise
    try:
        return _download(f"https://{EPMC_SITE}/articles/{pmcid}?pdf=render")
    except NoPdf as refused:
        log.info("  [pdf] Europe PMC render link failed too.")
        raise refused from None


def _bucket_record(pmcid: str) -> tuple[str, dict]:
    """The name of the latest version in PMC Article Datasets and its JSON, or NoPdf."""
    if not re.fullmatch(r"PMC\d{1,9}", pmcid):
        raise NoPdf(FAILED)
    try:
        listed = get(
            f"https://{PMC_BUCKET}/",
            params={"list-type": "2", "delimiter": "/", "prefix": f"{pmcid}."},
            timeout=20,
            limit=MAX_SMALL,
            hosts=PDF_HOSTS,
        )
        versions = [int(v) for v in re.findall(rf"<Prefix>{pmcid}\.(\d+)/</Prefix>", listed.text)]
        if listed.status != 200 or not versions:
            log.info("  [pdf] PMC Article Datasets has no %s (status=%s).", pmcid, listed.status)
            raise NoPdf(FAILED)
        name = f"{pmcid}.{max(versions)}"
        about = get(
            f"https://{PMC_BUCKET}/{name}/{name}.json", timeout=20, limit=MAX_SMALL, hosts=PDF_HOSTS
        )
        record = about.json() if about.status == 200 else None
    except (*FAULTS, AttributeError) as error:
        log.info("  [pdf] PMC Article Datasets error: %s", type(error).__name__)
        raise NoPdf(FAILED) from None
    if not isinstance(record, dict):
        raise NoPdf(FAILED)
    return name, record


def _from_pmc_bucket(pmcid: str) -> bytes:
    name, record = _bucket_record(pmcid)
    if record.get("is_pmc_openaccess") is not True or _code(record.get("license_code")) not in (
        CREATIVE_COMMONS
    ):
        log.info("  [pdf] PMC lists %s as not open, so its PDF is not fetched.", pmcid)
        raise NoPdf(NOT_OPEN)
    found = re.fullmatch(
        rf"s3://pmc-oa-opendata/({re.escape(name)}/[A-Za-z0-9._-]+\.pdf)(?:\?md5=([0-9a-f]{{32}}))?",
        str(record.get("pdf_url") or ""),
    )
    if not found:
        log.info("  [pdf] PMC Article Datasets gives no PDF for %s.", name)
        raise NoPdf(FAILED)
    return _download(f"https://{PMC_BUCKET}/{found.group(1)}", md5=found.group(2))


def _download(url: str, md5: str | None = None) -> bytes:
    try:
        response = get(url, timeout=30, limit=MAX_PDF, hosts=PDF_HOSTS)
    except TooLarge:
        raise NoPdf(TOO_LARGE) from None
    except FAULTS as error:
        log.info("  [pdf] Download error: %s", type(error).__name__)
        raise NoPdf(FAILED) from None
    if response.status != 200 or not response.content.startswith(b"%PDF-"):
        log.info("  [pdf] Not a PDF (status=%s).", response.status)
        raise NoPdf(FAILED)
    if md5 and hashlib.md5(response.content, usedforsecurity=False).hexdigest() != md5:
        log.info("  [pdf] The md5 sum did not match.")
        raise NoPdf(FAILED)
    return response.content
