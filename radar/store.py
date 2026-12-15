"""File-based research database.

Data lives in plain JSON under data/ so it can be versioned in git and served as-is by
GitHub Pages:

    data/meta.json              schema version, last-run bookkeeping
    data/papers/YYYY-MM.json    papers, partitioned by the month they were discovered
    data/reports/<id>.json      weekly / monthly reports
    data/answers/<id>.json      research-assistant answers
    data/status.json            dashboard status (last run, next run, counters, job state)
    data/jobs.json              last 50 jobs with per-source results

Schema changes are applied by the numbered functions in radar/migrations.py.
"""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from . import config
from .dedup import norm_doi, norm_pmid, paper_id, title_key


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def write_json(path: Path, data) -> None:
    """Atomic write so a crash never leaves a half-written file behind."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, path)


def read_json(path: Path, default=None):
    if not path.exists():
        return default
    text = path.read_text(encoding="utf-8")
    return json.loads(text) if text.strip() else default


class Store:
    def __init__(self, data_dir: Path | None = None):
        self.dir = Path(data_dir or config.DATA_DIR)
        self.dir.mkdir(parents=True, exist_ok=True)
        from .migrations import migrate  # local import avoids a cycle

        migrate(self)
        self.papers: dict[str, dict] = {}
        self._dirty_months: set[str] = set()
        self._by_doi: dict[str, str] = {}
        self._by_pmid: dict[str, str] = {}
        self._by_title: dict[str, str] = {}
        self._load_papers()

    # ---------------------------------------------------------------- meta
    @property
    def meta_path(self) -> Path:
        return self.dir / "meta.json"

    def meta(self) -> dict:
        return read_json(self.meta_path, {}) or {}

    def update_meta(self, **kwargs) -> dict:
        m = self.meta()
        m.update(kwargs)
        write_json(self.meta_path, m)
        return m

    # -------------------------------------------------------------- papers
    def _load_papers(self) -> None:
        for f in sorted((self.dir / "papers").glob("*.json")):
            for p in read_json(f, []) or []:
                self._index(p)

    def _index(self, p: dict) -> None:
        self.papers[p["id"]] = p
        if p.get("doi"):
            self._by_doi[norm_doi(p["doi"])] = p["id"]
        if p.get("pmid"):
            self._by_pmid[norm_pmid(p["pmid"])] = p["id"]
        tk = title_key(p.get("title"))
        if len(tk) > 25:
            self._by_title[tk] = p["id"]

    def find_existing(self, p: dict) -> dict | None:
        for key, index in ((norm_doi(p.get("doi")), self._by_doi), (norm_pmid(p.get("pmid")), self._by_pmid)):
            if key and key in index:
                return self.papers[index[key]]
        tk = title_key(p.get("title"))
        if len(tk) > 25 and tk in self._by_title:
            return self.papers[self._by_title[tk]]
        return None

    def upsert(self, incoming: dict) -> tuple[dict, bool]:
        """Insert a new paper or merge it into a duplicate. Returns (paper, is_new)."""
        existing = self.find_existing(incoming)
        if existing is None:
            p = dict(incoming)
            p["id"] = paper_id(p)
            while p["id"] in self.papers:  # extremely unlikely hash collision
                p["id"] = p["id"] + "x"
            p.setdefault("discovered", utcnow_iso())
            p["sources"] = sorted(set(p.get("sources") or []))
            p.setdefault("summary", None)
            self._index(p)
            self._dirty_months.add(p["discovered"][:7])
            return p, True
        # merge: fill gaps, union of sources; never overwrite an existing summary
        changed = False
        for field in ("abstract", "doi", "pmid", "journal", "published", "url", "authors"):
            if not existing.get(field) and incoming.get(field):
                existing[field] = incoming[field]
                changed = True
        if incoming.get("abstract") and len(incoming["abstract"]) > len(existing.get("abstract") or "") + 50:
            existing["abstract"] = incoming["abstract"]
            changed = True
        merged = sorted(set(existing.get("sources") or []) | set(incoming.get("sources") or []))
        if merged != existing.get("sources"):
            existing["sources"] = merged
            changed = True
        if existing.get("is_preprint") and incoming.get("is_preprint") is False:
            existing["is_preprint"] = False  # the peer-reviewed version has appeared
            changed = True
        if changed:
            self._index(existing)
            self.mark_dirty(existing)
        return existing, False

    def mark_dirty(self, p: dict) -> None:
        self._dirty_months.add(p["discovered"][:7])

    def save(self) -> None:
        for month in sorted(self._dirty_months):
            rows = [p for p in self.papers.values() if p["discovered"][:7] == month]
            rows.sort(key=lambda p: (p.get("published") or "", p["id"]), reverse=True)
            write_json(self.dir / "papers" / f"{month}.json", rows)
        self._dirty_months.clear()
        months = sorted({p["discovered"][:7] for p in self.papers.values()}, reverse=True)
        write_json(self.dir / "papers_manifest.json", {"months": months, "count": len(self.papers)})

    # ------------------------------------------------------------- reports
    def save_report(self, report: dict) -> None:
        write_json(self.dir / "reports" / f"{report['id']}.json", report)
        self._rebuild_index("reports", ("id", "kind", "title", "created", "period_start", "period_end"))

    def save_answer(self, answer: dict) -> None:
        write_json(self.dir / "answers" / f"{answer['id']}.json", answer)
        self._rebuild_index("answers", ("id", "question", "created", "status"))

    def _rebuild_index(self, folder: str, fields: tuple[str, ...]) -> None:
        items = []
        for f in (self.dir / folder).glob("*.json"):
            if f.name == "index.json":
                continue
            d = read_json(f, {}) or {}
            items.append({k: d.get(k) for k in fields})
        items.sort(key=lambda d: d.get("created") or "", reverse=True)
        write_json(self.dir / folder / "index.json", items)

    # -------------------------------------------------------- status / jobs
    def status(self) -> dict:
        return read_json(self.dir / "status.json", {}) or {}

    def write_status(self, **kwargs) -> dict:
        s = self.status()
        s.update(kwargs)
        s["updated"] = utcnow_iso()
        write_json(self.dir / "status.json", s)
        return s

    def jobs(self) -> list[dict]:
        return read_json(self.dir / "jobs.json", []) or []

    def record_job(self, job: dict) -> None:
        jobs = [j for j in self.jobs() if j.get("id") != job["id"]]
        jobs.insert(0, job)
        write_json(self.dir / "jobs.json", jobs[:50])
