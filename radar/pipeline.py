"""The research pipeline: search -> dedupe -> categorise/score -> summarise -> store."""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta, timezone
from typing import Callable

from . import scoring
from .llm import LLMUnavailable, Ollama
from .sources import others, pubmed
from .sources.http import Http, SourceError
from .store import Store, utcnow_iso

Progress = Callable[[int, str], None]


def _noop(pct: int, msg: str) -> None:  # pragma: no cover
    pass


def window(mode: str, settings: dict, store: Store, today: date | None = None) -> tuple[date, date]:
    """latest: since the last successful run (2-day overlap, capped at lookback_days).
    refresh_all: the full lookback window."""
    today = today or datetime.now(timezone.utc).date()
    lookback = settings["lookback_days"]
    start = today - timedelta(days=lookback)
    last = store.meta().get("last_success")
    if mode == "latest" and last:
        since = datetime.fromisoformat(last).date() - timedelta(days=2)
        start = max(start, since)
    return start, today


def plan_queries(mode: str, settings: dict, start: date, end: date) -> list[tuple[str, str, Callable[[Http], list[dict]]]]:
    """Return (source_label, description, fetch_fn) tasks."""
    src = settings["sources"]
    limit = settings["max_results_per_query"]
    tasks = []
    for cat in settings["categories"]:
        q = cat["query"]
        if src.get("pubmed"):
            tasks.append(("PubMed", cat["name"], lambda h, q=q: pubmed.search(h, q, start, end, limit)))
        if src.get("europepmc"):
            tasks.append(("Europe PMC", cat["name"], lambda h, q=q: others.europepmc(h, q, start, end, limit)))
        if src.get("openalex"):
            tasks.append(("OpenAlex", cat["name"], lambda h, q=q: others.openalex(h, q, start, end, limit)))
        if src.get("crossref") and mode == "refresh_all":
            tasks.append(("Crossref", cat["name"], lambda h, q=q: others.crossref(h, q, start, end, limit)))
    if src.get("biorxiv"):
        tasks.append(("bioRxiv", "genomics/bioinformatics/genetics", lambda h: others.rxiv(h, "biorxiv", start, end)))
    if src.get("medrxiv"):
        tasks.append(("medRxiv", "genetic & genomic medicine", lambda h: others.rxiv(h, "medrxiv", start, end)))
    if src.get("competitors") and mode == "refresh_all":
        comp_start = end - timedelta(days=max(30, settings["lookback_days"]))  # competitors publish rarely
        for comp in settings.get("competitors", []):
            tasks.append(("Competitors", comp["name"],
                          lambda h, q=comp["query"]: others.europepmc(h, q, comp_start, end, 25, label="Competitor watch")))
        for feed in settings.get("rss_feeds", []):
            tasks.append(("Feeds", feed["name"], lambda h, f=feed: others.rss(h, f["url"], f["name"], start)))
    return tasks


def collect(mode: str, settings: dict, store: Store, http: Http, progress: Progress = _noop) -> dict:
    start, end = window(mode, settings, store)
    tasks = plan_queries(mode, settings, start, end)
    results: list[dict] = []  # per source/query outcome for the job log
    new_ids, seen_ids = [], set()
    kept = discarded = 0
    for i, (label, desc, fn) in enumerate(tasks):
        progress(5 + int(60 * i / max(1, len(tasks))), f"Searching {label}: {desc}")
        t0 = time.monotonic()
        try:
            found = fn(http)
            outcome = {"source": label, "query": desc, "status": "ok", "found": len(found)}
        except (SourceError, ValueError, KeyError) as e:  # ValueError covers bad JSON/XML
            results.append({"source": label, "query": desc, "status": "failed", "found": 0, "error": str(e)[:300],
                            "seconds": round(time.monotonic() - t0, 1)})
            continue
        except Exception as e:  # never let one source kill the run; keep previous data
            results.append({"source": label, "query": desc, "status": "failed", "found": 0,
                            "error": f"{type(e).__name__}: {e}"[:300], "seconds": round(time.monotonic() - t0, 1)})
            continue
        new_here = 0
        for raw in found:
            if not raw.get("title"):
                continue
            sc = scoring.score_paper(raw, settings)
            existing = store.find_existing(raw)
            if existing is None and sc["relevance"] < settings["keep_threshold"]:
                discarded += 1
                continue
            paper, is_new = store.upsert({**raw, **sc} if existing is None else raw)
            if not is_new:  # re-score merged record (abstract may have improved)
                rescored = scoring.score_paper(paper, settings)
                if rescored["relevance"] != paper.get("relevance") or rescored["categories"] != paper.get("categories"):
                    paper.update(rescored)
                    store.mark_dirty(paper)
            if is_new:
                paper["first_source"] = label
                new_ids.append(paper["id"])
                new_here += 1
                kept += 1
            seen_ids.add(paper["id"])
        outcome.update({"new": new_here, "seconds": round(time.monotonic() - t0, 1)})
        results.append(outcome)
    return {"window": [start.isoformat(), end.isoformat()], "source_results": results, "new_ids": new_ids,
            "seen": len(seen_ids), "discarded_low_relevance": discarded}


def summarise(store: Store, settings: dict, ids: list[str] | None = None, progress: Progress = _noop,
              llm: Ollama | None = None, force: bool = False) -> dict:
    """Summarise the given papers (or the top unsummarised high-relevance ones)."""
    llm = llm or Ollama(settings["ollama_model"])
    ok, why = llm.available()
    if not ok:
        return {"summarised": 0, "skipped_reason": why, "failed": 0}
    if ids is None:
        candidates = [p for p in store.papers.values()
                      if not p.get("summary") and p.get("relevance", 0) >= settings["min_relevance"]]
        candidates.sort(key=lambda p: (-p.get("relevance", 0), p.get("published") or ""))
        candidates = candidates[: settings["max_summaries_per_run"]]
    else:
        candidates = [store.papers[i] for i in ids if i in store.papers and (force or not store.papers[i].get("summary"))]
    done = failed = 0
    for i, p in enumerate(candidates):
        progress(70 + int(28 * i / max(1, len(candidates))), f"AI summary {i + 1}/{len(candidates)}: {p['title'][:70]}")
        try:
            s = llm.summarise(p)
            if not s["text"]:
                raise LLMUnavailable("empty response")
            s["generated"] = utcnow_iso()
            p["summary"] = s
            store.mark_dirty(p)
            done += 1
            if done % 3 == 0:
                store.save()  # checkpoint: a crash keeps finished summaries
        except LLMUnavailable:
            failed += 1
    store.save()
    return {"summarised": done, "failed": failed, "skipped_reason": None}
