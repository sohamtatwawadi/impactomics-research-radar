"""Local mode: serve the dashboard + a small API on your laptop, with a built-in scheduler.

The dashboard detects this API (GET /api/ping) and then runs jobs directly here instead of
through GitHub. Same data folder, same pipeline.
"""
from __future__ import annotations

import base64
import hmac
import os
import threading
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config, jobs
from .settings import load_settings, save_settings
from .store import Store

PASSWORD = os.environ.get("RADAR_PASSWORD", "")
app = FastAPI(title="ImpactOmics Research Radar (local)", docs_url="/api/docs")
_store_lock = threading.Lock()
_worker: threading.Thread | None = None


@app.middleware("http")
async def basic_auth(request: Request, call_next):
    """Required when RADAR_PASSWORD is set (always set it before using --lan)."""
    if PASSWORD:
        header = request.headers.get("authorization", "")
        ok = False
        if header.lower().startswith("basic "):
            try:
                _, _, pw = base64.b64decode(header[6:]).decode().partition(":")
                ok = hmac.compare_digest(pw, PASSWORD)
            except Exception:
                ok = False
        if not ok:
            return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="Research Radar"'})
    return await call_next(request)


class JobRequest(BaseModel):
    kind: str
    question: str | None = None
    ids: list[str] | None = None


def _start(kind: str, **kwargs) -> dict:
    global _worker
    store = Store()
    running = jobs.current_job(store)
    if running or (_worker and _worker.is_alive()):
        raise HTTPException(409, detail={"message": "A job is already running", "job": running})
    answer_id = kwargs.pop("answer_id", None)

    def work():
        with _store_lock:
            try:
                jobs.run_job(kind, triggered_by="dashboard (local)", answer_id=answer_id, **kwargs)
            except jobs.JobAlreadyRunning:
                pass

    _worker = threading.Thread(target=work, daemon=True, name=f"job-{kind}")
    _worker.start()
    time.sleep(0.3)
    return {"started": True, "kind": kind, "answer_id": answer_id}


@app.get("/api/ping")
def ping():
    return {"mode": "local", "ok": True}


@app.get("/api/status")
def status():
    store = Store()
    s = store.status()
    s["running"] = jobs.current_job(store)
    s["next_run"] = jobs.next_run_iso(load_settings())
    return s


@app.post("/api/jobs")
def create_job(req: JobRequest):
    if req.kind not in ("latest", "refresh_all", "weekly", "monthly", "summarise", "ask"):
        raise HTTPException(400, "unknown job kind")
    if req.kind == "ask":
        if not (req.question or "").strip():
            raise HTTPException(400, "question is required")
        return _start("ask", question=req.question.strip()[:1000], answer_id=f"ask-{int(time.time())}")
    return _start(req.kind, paper_ids=req.ids or None)


@app.get("/api/settings")
def get_settings():
    return load_settings()


@app.put("/api/settings")
def put_settings(body: dict):
    try:
        return save_settings(body)
    except (ValueError, KeyError, TypeError) as e:
        raise HTTPException(400, str(e))


@app.get("/config/settings.json")
def settings_file():
    return JSONResponse(load_settings())


def _scheduler_loop():
    """Ticks every minute; runs the scheduled job when due (see radar/schedule.py)."""
    while True:
        try:
            store = Store()
            if not jobs.current_job(store):
                with _store_lock:
                    jobs.run_job("scheduled", store=store, triggered_by="schedule (local)")
        except jobs.JobAlreadyRunning:
            pass
        except Exception as e:  # keep the scheduler alive no matter what
            print(f"[scheduler] {type(e).__name__}: {e}")
        time.sleep(60)


@app.on_event("startup")
def _startup():
    Store()  # applies migrations
    if os.environ.get("RADAR_DISABLE_SCHEDULER") != "1":
        threading.Thread(target=_scheduler_loop, daemon=True, name="scheduler").start()


@app.get("/data/{path:path}")
def data_file(path: str):
    base = config.DATA_DIR.resolve()
    target = (base / path).resolve()
    if base not in target.parents or target.suffix != ".json" or not target.is_file():
        raise HTTPException(404, "not found")
    return FileResponse(target, media_type="application/json", headers={"Cache-Control": "no-store"})


@app.get("/")
def index():
    return FileResponse(config.WEB_DIR / "index.html")


app.mount("/", StaticFiles(directory=config.WEB_DIR), name="web")
