"""Identity helpers used to detect the same paper coming from different sources."""
from __future__ import annotations

import hashlib
import re
import unicodedata

_DOI_PREFIX = re.compile(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", re.I)
_BIORXIV_VERSION = re.compile(r"v\d+$")


def norm_doi(doi: str | None) -> str | None:
    if not doi:
        return None
    d = _DOI_PREFIX.sub("", doi.strip()).lower().strip().rstrip(".")
    if d.startswith("10.1101/"):  # bioRxiv/medRxiv: version suffix is the same paper
        d = _BIORXIV_VERSION.sub("", d)
    return d or None


def norm_pmid(pmid) -> str | None:
    if pmid is None:
        return None
    m = re.search(r"(\d+)\s*$", str(pmid))
    return m.group(1) if m else None


def title_key(title: str | None) -> str:
    if not title:
        return ""
    t = unicodedata.normalize("NFKD", title)
    t = re.sub(r"<[^>]+>", " ", t)  # strip markup such as <i>
    t = re.sub(r"[^a-z0-9]+", "", t.lower())
    return t[:180]


def paper_id(paper: dict) -> str:
    """Stable id: DOI if known, else PMID, else a hash of the normalised title."""
    basis = norm_doi(paper.get("doi")) or (f"pmid:{norm_pmid(paper.get('pmid'))}" if paper.get("pmid") else None)
    basis = basis or f"title:{title_key(paper.get('title'))}"
    return hashlib.sha1(basis.encode()).hexdigest()[:16]


def clean_text(text: str | None) -> str:
    if not text:
        return ""
    t = re.sub(r"<[^>]+>", " ", text)  # JATS / HTML tags from Crossref and Europe PMC
    t = re.sub(r"\s+", " ", t)
    return t.strip()
