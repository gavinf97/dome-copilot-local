"""Finds licences that a text states, as SPDX ids. A licence with no version is not guessed."""

import re
from functools import lru_cache

_LICENCE = r"licen[cs]e[sd]?"
_V = r"[\s,-]*(?:version|ver\.?|v\.?)?[\s-]*"
_END = r"(?![\d])"


def _creative_commons() -> dict[str, str]:
    parts = {
        "NC": r"non[\s-]?commercial",
        "SA": r"share[\s-]?alike",
        "ND": r"no[\s-]?deriv(?:ative)?s?(?:[\s-]works)?",
    }
    out = {}
    for kind in ("BY", "BY-SA", "BY-NC", "BY-ND", "BY-NC-SA", "BY-NC-ND"):
        codes = kind.split("-")
        short = r"[\s-]".join(c.lower() for c in codes)
        long = r"creative\s?commons\s(?:\S+\s)?attribution"
        long += "".join(r"[\s-]+" + parts[c] for c in codes[1:])
        for version in ("2.0", "2.5", "3.0", "4.0"):
            v = re.escape(version)
            out[f"CC-{kind}-{version}"] = (
                rf"\bcc[\s-]{short}{_V}{v}{_END}"
                rf"|\b{long}(?:\sinternational|\sunported)?(?:\s(?:public\s)?{_LICENCE})?{_V}{v}{_END}"
                rf"|creativecommons\.org/licenses/{kind.lower()}/{v}{_END}"
            )
    out["CC0-1.0"] = r"\bcc0\b|\bcc[\s-]zero\b|creativecommons\.org/publicdomain/zero/1\.0"
    return out


def _gnu() -> dict[str, str]:
    out = {}
    later = (
        r"(?:\.0)?(?:[\s,(]*(?:or|and)\s(?:\(?at your option\)?\s)?(?:any\s)?later|\+|-or-later)"
    )
    for stem, name, versions in (
        ("GPL", r"(?<![a-z])gpl|(?<!lesser )(?<!affero )\bgeneral\spublic\s" + _LICENCE, "23"),
        ("LGPL", r"\blgpl|\blesser\sgeneral\spublic\s" + _LICENCE, "3"),
        ("AGPL", r"\bagpl|\baffero\sgeneral\spublic\s" + _LICENCE, "3"),
    ):
        for version in versions:
            base = rf"(?:{name}){_V}{version}(?![\d]|\.[1-9])"
            out[f"{stem}-{version}.0-or-later"] = base + later
            out[f"{stem}-{version}.0-only"] = rf"{base}(?!{later})"
    base = rf"(?:\blgpl|\blesser\sgeneral\spublic\s{_LICENCE}){_V}2\.1{_END}"
    out["LGPL-2.1-or-later"] = base + later
    out["LGPL-2.1-only"] = rf"{base}(?!{later})"
    return out


_OTHER = {
    "MIT": rf"\bmit[\s-]{_LICENCE}|{_LICENCE}(?:\s(?:under|as|with)(?:\sthe)?|:)\smit\b",
    "Apache-2.0": rf"\bapache(?:[\s-](?:software\s)?{_LICENCE})?{_V}2(?:\.0)?(?![\d]|\.[1-9])",
    "BSD-2-Clause": r"\bbsd[\s-](?:2|two)[\s-]clause|\b(?:2|two)[\s-]clause[\s-]bsd",
    "BSD-3-Clause": r"\bbsd[\s-](?:3|three)[\s-]clause|\b(?:3|three)[\s-]clause[\s-]bsd",
    "MPL-2.0": rf"\b(?:mpl|mozilla\spublic\s{_LICENCE}){_V}2\.0{_END}",
    "EPL-2.0": rf"\b(?:epl|eclipse\spublic\s{_LICENCE}){_V}2\.0{_END}",
    "EUPL-1.2": rf"\b(?:eupl|european\sunion\spublic\s{_LICENCE}){_V}1\.2{_END}",
    "Artistic-2.0": rf"\bartistic[\s-](?:{_LICENCE})?{_V}2\.0{_END}",
    "BSL-1.0": rf"\bbsl-1\.0{_END}|\bboost\ssoftware\s{_LICENCE}{_V}1\.0{_END}",
    "ISC": rf"\bisc\s{_LICENCE}",
    "Unlicense": r"\bthe\sunlicense\b",
    "ODbL-1.0": rf"\b(?:odbl|open\sdatabase\s{_LICENCE})(?:\s\(odbl\))?{_V}1\.0{_END}",
    "ODC-By-1.0": rf"\bodc[\s-]by{_V}1\.0{_END}",
    "PDDL-1.0": rf"\bpddl{_V}1\.0{_END}",
}


@lru_cache(maxsize=1)
def _patterns() -> dict[str, re.Pattern[str]]:
    sources = {**_creative_commons(), **_gnu(), **_OTHER}
    # The id itself always counts, as a whole word.
    return {
        spdx: re.compile(rf"(?<![\w.-]){re.escape(spdx.lower())}(?![\w-]|\.\d)|{source}")
        if spdx not in ("MIT", "ISC", "Unlicense")
        else re.compile(source)
        for spdx, source in sources.items()
    }


def stated_in(text: str) -> frozenset[str]:
    """SPDX ids of the licences that the text names with enough detail to be sure."""
    words = " ".join(text.lower().split())
    return frozenset(spdx for spdx, pattern in _patterns().items() if pattern.search(words))


def ids_of(value: str) -> frozenset[str]:
    """SPDX ids that one model value means. The value may be an id or a name."""
    exact = {spdx.lower(): spdx for spdx in _patterns()}
    found = exact.get(value.strip().lower())
    return frozenset({found}) if found else stated_in(value)
