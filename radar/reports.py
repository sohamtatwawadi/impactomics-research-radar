"""Weekly / monthly reports.

The data sections (counts, top papers, trends, competitor mentions) are computed directly
from the database - they are facts about the collected literature. The optional
"AI analysis" section is produced by the local Ollama model and is labelled as such.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timedelta, timezone

from .llm import LLMUnavailable, Ollama
from .store import Store, utcnow_iso

STOP = set("""a an and are as at be by for from has have in into is it its of on or our that the their this to
using via was we were which with within based study analysis new novel approach data patients patient
results using use used between among across towards toward large scale""".split())

REPORT_PROMPT = """You are advising the product team of ImpactOmics (clinical WGS/WES variant
interpretation and prioritisation software for rare disease, ACMG classification, CNV analysis).

Below are the most relevant papers collected during {period}, with short summaries, plus
topic trend statistics. Write a concise {kind} briefing in Markdown with these sections:

### Key innovations
(3-5 bullets, each citing the paper number in square brackets like [3])
### Emerging technologies and trends
(2-4 bullets grounded in the trend statistics and papers)
### Product opportunities for ImpactOmics
(3-5 concrete, actionable bullets{roadmap})

Only refer to findings that appear below. Do not invent papers or numbers.

TREND STATISTICS
{trends}

PAPERS
{papers}
"""


def _terms(title: str) -> list[str]:
    words = [w for w in re.findall(r"[a-z][a-z0-9\-]+", title.lower()) if w not in STOP and len(w) > 2]
    return words + [f"{a} {b}" for a, b in zip(words, words[1:])]


def _in_period(p: dict, start: datetime, end: datetime) -> bool:
    d = p.get("discovered") or ""
    return start.isoformat() <= d <= end.isoformat()


def build_report(store: Store, settings: dict, kind: str, llm: Ollama | None = None, now: datetime | None = None) -> dict:
    assert kind in ("weekly", "monthly")
    now = now or datetime.now(timezone.utc)
    days = 7 if kind == "weekly" else 30
    start, prev_start = now - timedelta(days=days), now - timedelta(days=2 * days)
    current = [p for p in store.papers.values() if _in_period(p, start, now)]
    previous = [p for p in store.papers.values() if _in_period(p, prev_start, start)]
    current.sort(key=lambda p: -p.get("relevance", 0))

    cat_now = Counter(c for p in current for c in p.get("categories", []))
    cat_prev = Counter(c for p in previous for c in p.get("categories", []))
    categories = [{"name": c["name"], "count": cat_now.get(c["name"], 0), "previous": cat_prev.get(c["name"], 0)}
                  for c in settings["categories"]]

    terms_now = Counter(t for p in current for t in set(_terms(p.get("title", ""))))
    terms_prev = Counter(t for p in previous for t in set(_terms(p.get("title", ""))))
    emerging = sorted(((t, n, terms_prev.get(t, 0)) for t, n in terms_now.items() if n >= 2),
                      key=lambda x: (-(x[1] - x[2]), -x[1]))[:12]

    competitors = Counter(c for p in current for c in p.get("competitors", []))
    top = current[:15]
    high = [p for p in current if p.get("relevance", 0) >= settings["min_relevance"]]
    report = {
        "id": f"{kind}-{now.strftime('%Y%m%d-%H%M%S')}",
        "kind": kind,
        "title": f"{kind.capitalize()} research report - {now.strftime('%d %b %Y')}",
        "created": utcnow_iso(),
        "period_start": start.date().isoformat(),
        "period_end": now.date().isoformat(),
        "stats": {"papers": len(current), "previous_period_papers": len(previous), "high_relevance": len(high),
                  "preprints": sum(1 for p in current if p.get("is_preprint")),
                  "summarised": sum(1 for p in current if p.get("summary"))},
        "categories": categories,
        "emerging_terms": [{"term": t, "count": n, "previous": prev} for t, n, prev in emerging],
        "competitor_mentions": [{"name": n, "count": c} for n, c in competitors.most_common()],
        "top_papers": [{"id": p["id"], "title": p["title"], "url": p.get("url"), "journal": p.get("journal"),
                        "published": p.get("published"), "relevance": p.get("relevance"),
                        "categories": p.get("categories", []), "is_preprint": p.get("is_preprint"),
                        "summary": (p.get("summary") or {}).get("text")} for p in top],
        "ai_analysis": None,
        "ai_model": None,
        "ai_note": None,
    }

    llm = llm or Ollama(settings["ollama_model"])
    ok, why = llm.available()
    if not ok:
        report["ai_note"] = f"AI analysis skipped: {why}"
    elif not top:
        report["ai_note"] = "AI analysis skipped: no papers collected in this period yet."
    else:
        paper_lines = []
        for i, p in enumerate(top[:12], 1):
            s = (p.get("summary") or {}).get("text") or (p.get("abstract") or "")[:500]
            paper_lines.append(f"[{i}] {p['title']} ({p.get('journal') or 'preprint'}, {p.get('published')}). "
                               f"Categories: {', '.join(p.get('categories', []))}. {s}")
        trend_lines = [f"- {c['name']}: {c['count']} papers (previous period {c['previous']})" for c in categories]
        trend_lines += [f"- term '{t}': {n} titles (previous {prev})" for t, n, prev in emerging[:8]]
        prompt = REPORT_PROMPT.format(
            period=f"{report['period_start']} to {report['period_end']}", kind=kind, trends="\n".join(trend_lines),
            papers="\n".join(paper_lines),
            roadmap=", framed as roadmap items for the next 1-2 quarters" if kind == "monthly" else "")
        try:
            report["ai_analysis"] = llm.generate(prompt, max_tokens=900)
            report["ai_model"] = f"ollama:{llm.model}"
            report["ai_refs"] = [{"n": i, "title": p["title"], "url": p.get("url")} for i, p in enumerate(top[:12], 1)]
        except LLMUnavailable as e:
            report["ai_note"] = f"AI analysis failed: {e}"
    store.save_report(report)
    return report
