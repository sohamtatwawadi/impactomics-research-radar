"""PubMed via NCBI E-utilities (esearch + efetch XML for abstracts)."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import date

from .. import config
from ..dedup import clean_text
from .http import Http

BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _params(extra: dict) -> dict:
    p = {"tool": "impactomics-research-radar", **extra}
    if config.NCBI_API_KEY:
        p["api_key"] = config.NCBI_API_KEY
    if config.CONTACT_EMAIL:
        p["email"] = config.CONTACT_EMAIL
    return p


def _date(node) -> str | None:
    if node is None:
        return None
    y = node.findtext("Year")
    if not y:
        md = node.findtext("MedlineDate") or ""
        return f"{md[:4]}-01-01" if md[:4].isdigit() else None
    m = node.findtext("Month") or "1"
    m = MONTHS.get(m[:3].lower(), None) or (int(m) if m.isdigit() else 1)
    d = node.findtext("Day") or "1"
    return f"{int(y):04d}-{int(m):02d}-{int(d) if d.isdigit() else 1:02d}"


def parse_efetch(xml_text: str) -> list[dict]:
    out = []
    root = ET.fromstring(xml_text)
    for art in root.iter("PubmedArticle"):
        cit = art.find("MedlineCitation")
        a = cit.find("Article")
        pmid = cit.findtext("PMID")
        title = clean_text("".join(a.find("ArticleTitle").itertext())) if a.find("ArticleTitle") is not None else ""
        parts = []
        for t in a.findall("Abstract/AbstractText"):
            label = t.get("Label")
            txt = clean_text("".join(t.itertext()))
            parts.append(f"{label}: {txt}" if label else txt)
        authors = []
        for au in a.findall("AuthorList/Author"):
            name = au.findtext("CollectiveName") or " ".join(x for x in (au.findtext("LastName"), au.findtext("Initials")) if x)
            if name:
                authors.append(name)
        doi = None
        for aid in art.findall("PubmedData/ArticleIdList/ArticleId"):
            if aid.get("IdType") == "doi":
                doi = aid.text
        published = _date(a.find("ArticleDate")) or _date(a.find("Journal/JournalIssue/PubDate"))
        out.append({
            "title": title,
            "abstract": " ".join(parts),
            "authors": authors[:12],
            "journal": a.findtext("Journal/Title") or "",
            "published": published,
            "doi": doi,
            "pmid": pmid,
            "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
            "is_preprint": False,
            "sources": ["PubMed"],
        })
    return out


def search(http: Http, query: str, start: date, end: date, limit: int = 40) -> list[dict]:
    data = http.json(f"{BASE}/esearch.fcgi", _params({
        "db": "pubmed", "term": query, "retmode": "json", "retmax": limit, "sort": "pub_date",
        "datetype": "edat", "mindate": start.strftime("%Y/%m/%d"), "maxdate": end.strftime("%Y/%m/%d"),
    }))
    ids = data.get("esearchresult", {}).get("idlist", [])
    if not ids:
        return []
    r = http.get(f"{BASE}/efetch.fcgi", _params({"db": "pubmed", "id": ",".join(ids), "retmode": "xml"}))
    return parse_efetch(r.text)
