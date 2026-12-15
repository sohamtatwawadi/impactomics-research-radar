"""Research assistant: retrieve from the stored database, fetch more papers live when the
database has too little, then (optionally) ask the local model for an analysis.

The answer keeps two clearly separated parts:
  papers       - published / preprint records with titles and links (facts)
  ai_analysis  - model-generated synthesis and recommendations (opinion)
"""
from __future__ import annotations

import math
import re
from collections import Counter
from datetime import date, timedelta

from . import scoring
from .llm import LLMUnavailable, Ollama
from .sources import others, pubmed
from .sources.http import Http, SourceError
from .store import Store, utcnow_iso

STOP = set("""what which who how why are is the a an of in on for to and or with latest recent new can
could would should about from compare comparison developments impactomics learn improve best between
does do tell me give list show papers paper research studies study""".split())

SYNONYMS = {
    "prioritisation": ["prioritization", "ranking"], "prioritization": ["prioritisation", "ranking"],
    "cnv": ["copy number"], "wgs": ["whole genome"], "wes": ["exome"], "ai": ["machine learning", "deep learning"],
    "ranking": ["prioritization"], "sv": ["structural variant"],
}

ASK_PROMPT = """You are the research assistant of ImpactOmics (clinical WGS/WES variant interpretation
and prioritisation software). Answer the question using ONLY the numbered papers below.
Cite papers as [n]. If the papers do not answer the question, say so plainly.

Write Markdown with two sections:
### What the papers report
(facts from the papers, each with a citation)
### Recommendations for ImpactOmics (AI-generated opinion)
(2-4 concrete suggestions; label them as suggestions)

QUESTION: {question}

PAPERS
{papers}
"""


def query_terms(question: str) -> list[str]:
    words = [w for w in re.findall(r"[a-z0-9][a-z0-9\-]+", question.lower()) if w not in STOP and len(w) > 1]
    terms = list(dict.fromkeys(words))
    for w in words:
        terms += SYNONYMS.get(w, [])
    return terms


def rank(store: Store, terms: list[str], limit: int = 12) -> list[tuple[float, dict]]:
    if not terms:
        return []
    n_docs = max(1, len(store.papers))
    df = Counter()
    texts = {}
    for p in store.papers.values():
        t = f"{p.get('title', '')} {p.get('title', '')} {p.get('abstract', '')} {(p.get('summary') or {}).get('text', '')}".lower()
        texts[p["id"]] = t
        for term in set(terms):
            if term in t:
                df[term] += 1
    scored = []
    for pid, t in texts.items():
        s = 0.0
        for term in set(terms):
            c = t.count(term)
            if c:
                s += (1 + math.log(c)) * math.log(1 + n_docs / (1 + df[term]))
        if s > 0:
            p = store.papers[pid]
            s *= 1 + p.get("relevance", 0) / 200  # prefer on-topic papers
            scored.append((s, p))
    scored.sort(key=lambda x: -x[0])
    return scored[:limit]


def live_search(store: Store, settings: dict, question: str, http: Http) -> tuple[int, list[str]]:
    """Fetch extra papers for the question from Europe PMC + PubMed (last 2 years)."""
    words = [w for w in query_terms(question) if " " not in w][:6]
    if not words:
        return 0, []
    q = " AND ".join(words[:4])
    end, start = date.today(), date.today() - timedelta(days=730)
    added, errors = 0, []
    for label, fn in (("Europe PMC", lambda: others.europepmc(http, q, start, end, 25)),
                      ("PubMed", lambda: pubmed.search(http, q, start, end, 20))):
        try:
            for raw in fn():
                sc = scoring.score_paper(raw, settings)
                _, is_new = store.upsert({**raw, **sc, "first_source": f"Assistant search ({label})"})
                added += is_new
        except (SourceError, ValueError) as e:
            errors.append(f"{label}: {e}")
    store.save()
    return added, errors


def answer(store: Store, settings: dict, question: str, http: Http | None = None, llm: Ollama | None = None,
           use_ai: bool = True, answer_id: str | None = None) -> dict:
    terms = query_terms(question)
    hits = rank(store, terms)
    fetched, errors = 0, []
    if len(hits) < 6 or hits[0][0] < 2:
        own = http is None
        http = http or Http()
        try:
            fetched, errors = live_search(store, settings, question, http)
        finally:
            if own:
                http.close()
        hits = rank(store, terms)
    papers = [p for _, p in hits[:10]]
    result = {
        "id": answer_id or f"ask-{utcnow_iso().replace(':', '').replace('-', '')}",
        "question": question,
        "created": utcnow_iso(),
        "status": "done",
        "search_terms": terms,
        "fetched_new_papers": fetched,
        "source_errors": errors,
        "papers": [{"n": i, "id": p["id"], "title": p["title"], "url": p.get("url"), "journal": p.get("journal"),
                    "published": p.get("published"), "is_preprint": p.get("is_preprint"),
                    "relevance": p.get("relevance"),
                    "summary": (p.get("summary") or {}).get("text") or (p.get("abstract") or "")[:400]}
                   for i, p in enumerate(papers, 1)],
        "ai_analysis": None, "ai_model": None, "ai_note": None,
    }
    if not papers:
        result["ai_note"] = "No matching papers were found in the database or in a live search."
    elif use_ai:
        llm = llm or Ollama(settings["ollama_model"])
        ok, why = llm.available()
        if not ok:
            result["ai_note"] = f"AI analysis skipped: {why}"
        else:
            lines = [f"[{x['n']}] {x['title']} ({x['journal'] or 'preprint'}, {x['published']}). {x['summary']}"
                     for x in result["papers"][:8]]
            try:
                result["ai_analysis"] = llm.generate(ASK_PROMPT.format(question=question, papers="\n".join(lines)), max_tokens=800)
                result["ai_model"] = f"ollama:{llm.model}"
            except LLMUnavailable as e:
                result["ai_note"] = f"AI analysis failed: {e}"
    store.save_answer(result)
    return result
