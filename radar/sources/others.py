"""Europe PMC, bioRxiv/medRxiv, Crossref, OpenAlex and RSS/Atom connectors.

Every connector returns a list of normalised paper dicts:
    title, abstract, authors[], journal, published (YYYY-MM-DD), doi, pmid, url, is_preprint, sources[]
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import date

from .. import config
from ..dedup import clean_text
from .http import Http

# ------------------------------------------------------------------ Europe PMC
EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"


def europepmc(http: Http, query: str, start: date, end: date, limit: int = 40, label: str = "Europe PMC") -> list[dict]:
    q = f"({query}) AND FIRST_PDATE:[{start.isoformat()} TO {end.isoformat()}]"
    data = http.json(EPMC, {"query": q, "format": "json", "resultType": "core", "pageSize": limit, "sort": "P_PDATE_D desc"})
    out = []
    for r in data.get("resultList", {}).get("result", []):
        src, rid = r.get("source"), r.get("id")
        journal = (r.get("journalInfo") or {}).get("journal", {}).get("title") or (r.get("bookOrReportDetails") or {}).get("publisher") or ""
        out.append({
            "title": clean_text(r.get("title")),
            "abstract": clean_text(r.get("abstractText")),
            "authors": [a.strip() for a in (r.get("authorString") or "").rstrip(".").split(",") if a.strip()][:12],
            "journal": journal,
            "published": r.get("firstPublicationDate"),
            "doi": r.get("doi"),
            "pmid": r.get("pmid"),
            "url": f"https://europepmc.org/article/{src}/{rid}" if src and rid else (f"https://doi.org/{r['doi']}" if r.get("doi") else ""),
            "is_preprint": src == "PPR",
            "sources": [label],
        })
    return out


# ------------------------------------------------------------- bioRxiv/medRxiv
RXIV = "https://api.biorxiv.org/details/{server}/{start}/{end}/{cursor}/json"
RXIV_CATEGORIES = {"bioinformatics", "genomics", "genetics", "genetic and genomic medicine", "systems biology"}


def rxiv(http: Http, server: str, start: date, end: date, max_pages: int = 30) -> list[dict]:
    """bioRxiv has no keyword search: page through the date window, keep relevant subject areas.
    Keyword relevance is applied later by the scorer."""
    out, cursor, pages = {}, 0, 0
    while pages < max_pages:
        data = http.json(RXIV.format(server=server, start=start.isoformat(), end=end.isoformat(), cursor=cursor))
        coll = data.get("collection") or []
        for r in coll:
            if (r.get("category") or "").strip().lower() not in RXIV_CATEGORIES:
                continue
            doi = r.get("doi")
            out[doi] = {  # later versions overwrite earlier ones
                "title": clean_text(r.get("title")),
                "abstract": clean_text(r.get("abstract")),
                "authors": [a.strip() for a in (r.get("authors") or "").split(";") if a.strip()][:12],
                "journal": f"{server} ({r.get('category')})",
                "published": r.get("date"),
                "doi": doi,
                "pmid": None,
                "url": f"https://www.{server}.org/content/{doi}v{r.get('version', 1)}",
                "is_preprint": True,
                "sources": ["bioRxiv" if server == "biorxiv" else "medRxiv"],
            }
        total = int(((data.get("messages") or [{}])[0]).get("total", 0) or 0)
        cursor += len(coll)
        pages += 1
        if not coll or cursor >= total:
            break
    return list(out.values())


# -------------------------------------------------------------------- Crossref
CROSSREF = "https://api.crossref.org/works"


def _plain(query: str) -> str:
    """Crossref/OpenAlex free text: drop boolean operators and quotes."""
    q = re.sub(r"\b(AND|OR|NOT)\b", " ", query)
    return re.sub(r"[\"()]", " ", re.sub(r"\s+", " ", q)).strip()


def _cr_date(item: dict) -> str | None:
    for key in ("published-online", "published-print", "posted", "issued", "published"):
        parts = (item.get(key) or {}).get("date-parts") or [[]]
        p = parts[0]
        if p and p[0]:
            p = list(p) + [1, 1]
            return f"{p[0]:04d}-{p[1]:02d}-{p[2]:02d}"
    return None


def crossref(http: Http, query: str, start: date, end: date, limit: int = 40) -> list[dict]:
    params = {
        "query.bibliographic": _plain(query)[:300],
        "filter": f"from-pub-date:{start.isoformat()},until-pub-date:{end.isoformat()},type:journal-article,type:posted-content",
        "rows": limit,
        "select": "DOI,title,author,container-title,published,published-online,published-print,posted,issued,abstract,URL,type,publisher",
    }
    if config.CONTACT_EMAIL:
        params["mailto"] = config.CONTACT_EMAIL
    data = http.json(CROSSREF, params)
    out = []
    for it in data.get("message", {}).get("items", []):
        title = clean_text((it.get("title") or [""])[0])
        if not title:
            continue
        authors = [" ".join(x for x in (a.get("family"), (a.get("given") or "")[:1]) if x) for a in it.get("author", [])]
        is_pre = it.get("type") == "posted-content"
        out.append({
            "title": title,
            "abstract": clean_text(it.get("abstract")),
            "authors": [a for a in authors if a][:12],
            "journal": (it.get("container-title") or [""])[0] or (it.get("publisher", "") if is_pre else ""),
            "published": _cr_date(it),
            "doi": it.get("DOI"),
            "pmid": None,
            "url": it.get("URL") or (f"https://doi.org/{it['DOI']}" if it.get("DOI") else ""),
            "is_preprint": is_pre,
            "sources": ["Crossref"],
        })
    return out


# -------------------------------------------------------------------- OpenAlex
OPENALEX = "https://api.openalex.org/works"


def _inverted(idx: dict | None) -> str:
    if not idx:
        return ""
    pos = [(i, w) for w, places in idx.items() for i in places]
    return " ".join(w for _, w in sorted(pos))


def openalex(http: Http, query: str, start: date, end: date, limit: int = 40) -> list[dict]:
    params = {
        "search": _plain(query)[:300],
        "filter": f"from_publication_date:{start.isoformat()},to_publication_date:{end.isoformat()}",
        "per-page": min(limit, 200),
        "sort": "relevance_score:desc",
        "select": "id,doi,title,publication_date,authorships,primary_location,abstract_inverted_index,ids,type",
    }
    if config.CONTACT_EMAIL:
        params["mailto"] = config.CONTACT_EMAIL
    data = http.json(OPENALEX, params)
    out = []
    for w in data.get("results", []):
        if not w.get("title"):
            continue
        loc = w.get("primary_location") or {}
        src = loc.get("source") or {}
        pmid = ((w.get("ids") or {}).get("pmid") or "").rsplit("/", 1)[-1] or None
        out.append({
            "title": clean_text(w.get("title")),
            "abstract": clean_text(_inverted(w.get("abstract_inverted_index"))),
            "authors": [a.get("author", {}).get("display_name", "") for a in (w.get("authorships") or [])][:12],
            "journal": src.get("display_name") or "",
            "published": w.get("publication_date"),
            "doi": w.get("doi"),
            "pmid": pmid,
            "url": w.get("doi") or loc.get("landing_page_url") or w.get("id"),
            "is_preprint": src.get("type") == "repository" or w.get("type") == "preprint",
            "sources": ["OpenAlex"],
        })
    return out


# ------------------------------------------------------------------- RSS / Atom
def rss(http: Http, url: str, name: str, start: date) -> list[dict]:
    from email.utils import parsedate_to_datetime

    root = ET.fromstring(http.get(url).text)
    out = []
    atom = "{http://www.w3.org/2005/Atom}"
    items = root.iter("item") if root.find(".//item") is not None else root.iter(f"{atom}entry")
    for it in items:
        title = it.findtext("title") or it.findtext(f"{atom}title") or ""
        link = it.findtext("link") or ""
        if not link:
            el = it.find(f"{atom}link")
            link = el.get("href") if el is not None else ""
        raw_date = it.findtext("pubDate") or it.findtext(f"{atom}updated") or it.findtext(f"{atom}published") or ""
        pub = None
        try:
            pub = parsedate_to_datetime(raw_date).date() if "," in raw_date else date.fromisoformat(raw_date[:10])
        except (TypeError, ValueError):
            pass
        if pub and pub < start:
            continue
        out.append({
            "title": clean_text(title),
            "abstract": clean_text(it.findtext("description") or it.findtext(f"{atom}summary") or ""),
            "authors": [],
            "journal": name,
            "published": pub.isoformat() if pub else None,
            "doi": None,
            "pmid": None,
            "url": link,
            "is_preprint": False,
            "sources": [f"Feed: {name}"],
        })
    return out
