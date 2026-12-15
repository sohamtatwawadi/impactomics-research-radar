"""Transparent keyword-based categorisation and 0-100 relevance score.

Score = category keyword hits (title hits weigh 3x abstract hits)
      + core ImpactOmics terms (clinical, germline, exome...)
      + small bonus for matching several categories or a competitor.
Deterministic and explainable: the matched terms are stored with every paper.
"""
from __future__ import annotations

import re
from functools import lru_cache

TITLE_HIT = 14
ABSTRACT_HIT = 5
CATEGORY_CAP = 45
CORE_HIT = 3
CORE_CAP = 20
CATEGORY_MIN = 10  # minimum per-category points for the paper to be tagged with it


@lru_cache(maxsize=2048)
def _pattern(term: str) -> re.Pattern:
    # word boundaries so "cnv" does not match inside other words; allow -/space variants
    parts = [re.escape(p) for p in re.split(r"[\s\-]+", term.lower().strip()) if p]
    body = r"[\s\-]{0,2}".join(parts)
    return re.compile(rf"(?<![a-z0-9]){body}s?(?![a-z0-9])")


def _hits(term: str, text: str) -> int:
    return len(_pattern(term).findall(text))


def score_paper(paper: dict, settings: dict) -> dict:
    title = (paper.get("title") or "").lower()
    abstract = (paper.get("abstract") or "").lower()
    total = 0
    categories: list[tuple[str, int]] = []
    matched: set[str] = set()
    for cat in settings["categories"]:
        pts = 0
        for kw in cat["keywords"]:
            t, a = _hits(kw, title), min(_hits(kw, abstract), 3)
            if t or a:
                matched.add(kw)
                pts += TITLE_HIT * min(t, 2) + ABSTRACT_HIT * a
        pts = min(pts, CATEGORY_CAP)
        if pts >= CATEGORY_MIN:
            categories.append((cat["name"], pts))
    categories.sort(key=lambda c: -c[1])
    if categories:
        total += categories[0][1] + sum(p for _, p in categories[1:3]) // 3

    core = 0
    for term in settings.get("core_terms", []):
        if _hits(term, title) or _hits(term, abstract):
            core += CORE_HIT
    total += min(core, CORE_CAP)

    competitors = []
    text = f"{title} {abstract}"
    for comp in settings.get("competitors", []):
        name_term = comp["name"].split("(")[0].strip().lower()
        if name_term and _hits(name_term, text):
            competitors.append(comp["name"])
    if competitors:
        total += 8
    if not abstract:
        total = int(total * 0.8)  # less evidence -> less confident

    return {
        "relevance": max(0, min(100, int(total))),
        "categories": [c for c, _ in categories],
        "matched": sorted(matched),
        "competitors": competitors,
    }
