"""Job runner with duplicate-job protection, progress tracking and status reporting.

Used by both the CLI (GitHub Actions) and the local server. A lock file in data/ prevents
two research jobs running at once; stale locks (crashed process) expire automatically.
"""
from __future__ import annotations

import json
import os
import socket
import time
import traceback
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from . import assistant, pipeline, reports, schedule
from .config import IST
from .settings import load_settings
from .sources.http import Http
from .store import Store, utcnow_iso

STALE_LOCK_SECONDS = 2 * 3600
KINDS = ("latest", "refresh_all", "weekly", "monthly", "summarise", "ask", "scheduled")


class JobAlreadyRunning(Exception):
    def __init__(self, info: dict):
        super().__init__(f"A job is already running: {info.get('kind')} (started {info.get('started')})")
        self.info = info


def _lock_path(store: Store) -> Path:
    return store.dir / ".job.lock"


@contextmanager
def job_lock(store: Store, info: dict):
    path = _lock_path(store)
    if path.exists():
        try:
            current = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            current = {}
        if time.time() - path.stat().st_mtime < STALE_LOCK_SECONDS:
            raise JobAlreadyRunning(current)
        path.unlink(missing_ok=True)  # stale: previous process died
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)  # atomic create
    except FileExistsError:
        raise JobAlreadyRunning({"kind": "unknown"})
    with os.fdopen(fd, "w") as fh:
        json.dump(info, fh)
    try:
        yield
    finally:
        path.unlink(missing_ok=True)


def current_job(store: Store) -> dict | None:
    path = _lock_path(store)
    if not path.exists() or time.time() - path.stat().st_mtime > STALE_LOCK_SECONDS:
        return None
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None


def next_run_iso(settings: dict) -> str | None:
    n = schedule.next_slot(settings["schedule"])
    return n.isoformat() if n else None


def run_job(kind: str, store: Store | None = None, settings: dict | None = None, *, triggered_by: str = "manual",
            question: str | None = None, paper_ids: list[str] | None = None, answer_id: str | None = None,
            http: Http | None = None, llm=None, now: datetime | None = None) -> dict:
    if kind not in KINDS:
        raise ValueError(f"unknown job kind {kind}")
    store = store or Store()
    settings = settings or load_settings()
    job = {"id": uuid.uuid4().hex[:12], "kind": kind, "status": "running", "progress": 0, "message": "Starting",
           "triggered_by": triggered_by, "started": utcnow_iso(), "finished": None, "host": socket.gethostname()[:40],
           "stats": {}, "errors": []}
    scheduled_slot = None
    if kind == "scheduled":
        scheduled_slot = schedule.is_due(settings["schedule"], store.meta().get("last_scheduled_slot"), now)
        if scheduled_slot is None:
            return {"id": None, "kind": kind, "status": "skipped", "message": "Nothing scheduled right now",
                    "next_run": next_run_iso(settings)}

    def progress(pct: int, msg: str) -> None:
        job.update(progress=pct, message=msg)
        store.write_status(job=job)
        try:
            os.utime(_lock_path(store))  # heartbeat keeps the lock fresh
        except OSError:
            pass

    with job_lock(store, {"id": job["id"], "kind": kind, "started": job["started"]}):
        own_http = http is None
        http = http or Http()
        store.write_status(job=job, next_run=next_run_iso(settings))
        try:
            if kind in ("latest", "refresh_all", "scheduled"):
                mode = "latest" if kind == "scheduled" else kind
                res = pipeline.collect(mode, settings, store, http, progress)
                store.save()
                job["stats"].update(window=res["window"], new_papers=len(res["new_ids"]), seen=res["seen"],
                                    discarded_low_relevance=res["discarded_low_relevance"],
                                    queries=len(res["source_results"]),
                                    failed_queries=sum(r["status"] == "failed" for r in res["source_results"]))
                job["source_results"] = res["source_results"]
                job["errors"] = [f"{r['source']} ({r['query']}): {r['error']}" for r in res["source_results"]
                                 if r["status"] == "failed"]
                if settings["auto_summarise"]:
                    progress(70, "Generating AI summaries")
                    sres = pipeline.summarise(store, settings, None, progress, llm=llm)
                    job["stats"].update(summarised=sres["summarised"], summary_failures=sres["failed"])
                    if sres["skipped_reason"]:
                        job["stats"]["summary_note"] = sres["skipped_reason"]
                all_failed = res["source_results"] and all(r["status"] == "failed" for r in res["source_results"])
                job["status"] = "failed" if all_failed else ("partial" if job["errors"] else "succeeded")
                if job["status"] != "failed":
                    store.update_meta(last_success=utcnow_iso())
                if scheduled_slot is not None:
                    store.update_meta(last_scheduled_slot=scheduled_slot.isoformat())
            elif kind == "summarise":
                sres = pipeline.summarise(store, settings, paper_ids, progress, llm=llm, force=bool(paper_ids))
                job["stats"].update(summarised=sres["summarised"], summary_failures=sres["failed"])
                job["status"] = "failed" if sres["skipped_reason"] else "succeeded"
                if sres["skipped_reason"]:
                    job["errors"].append(sres["skipped_reason"])
            elif kind in ("weekly", "monthly"):
                progress(30, f"Building {kind} report")
                rep = reports.build_report(store, settings, kind, llm=llm)
                job["stats"].update(report_id=rep["id"], papers=rep["stats"]["papers"])
                job["status"] = "succeeded"
                if rep.get("ai_note"):
                    job["stats"]["note"] = rep["ai_note"]
            elif kind == "ask":
                progress(20, "Searching the research database")
                ans = assistant.answer(store, settings, question or "", http=http, llm=llm, answer_id=answer_id)
                job["stats"].update(answer_id=ans["id"], papers=len(ans["papers"]), fetched=ans["fetched_new_papers"])
                job["status"] = "succeeded"
        except Exception as e:  # record the failure; previously stored research is untouched
            job["status"] = "failed"
            job["errors"].append(f"{type(e).__name__}: {e}")
            job["traceback"] = traceback.format_exc()[-2000:]
        finally:
            if own_http:
                http.close()
            job["progress"] = 100
            job["finished"] = utcnow_iso()
            job["message"] = {"succeeded": "Completed", "partial": "Completed with some source failures",
                              "failed": "Failed"}.get(job["status"], job["status"])
            job["http_requests"] = http.request_count
            job["failed_requests"] = http.failed_requests
            store.record_job(job)
            _write_dashboard_status(store, settings, job)
    return job


def _write_dashboard_status(store: Store, settings: dict, job: dict) -> None:
    meta = store.meta()
    prev = store.status()
    upd = {"job": job, "next_run": next_run_iso(settings), "last_success": meta.get("last_success"),
           "total_papers": len(store.papers),
           "summarised_total": sum(1 for p in store.papers.values() if p.get("summary")),
           "schedule": settings["schedule"], "timezone": "Asia/Kolkata"}
    if job["kind"] in ("latest", "refresh_all", "scheduled"):
        upd.update(last_run={"kind": job["kind"], "finished": job["finished"], "status": job["status"],
                             "new_papers": job["stats"].get("new_papers", 0),
                             "summarised": job["stats"].get("summarised", 0),
                             "failed_requests": job.get("failed_requests", 0),
                             "failed_queries": job["stats"].get("failed_queries", 0),
                             "errors": job["errors"][:20]})
    else:
        upd["last_run"] = prev.get("last_run")
    store.write_status(**upd)


def now_ist() -> str:
    return datetime.now(timezone.utc).astimezone(IST).isoformat()
