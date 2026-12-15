"""Command line entry point.

    python -m radar run latest|refresh_all|weekly|monthly|summarise
    python -m radar ask "What is new in CNV interpretation?"
    python -m radar tick                 # run the scheduled job if it is due
    python -m radar issue                # GitHub Actions: handle a dashboard request issue
    python -m radar settings-from-file f # validate + save settings JSON
    python -m radar serve [--lan]        # local dashboard at http://localhost:8000
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

from . import jobs
from .settings import load_settings, save_settings
from .store import Store

ISSUE_TITLE = re.compile(r"^\s*\[radar\]\s*([a-z_]+)", re.I)


def _print_job(job: dict) -> None:
    printable = {k: v for k, v in job.items() if k not in ("traceback", "source_results")}
    print(json.dumps(printable, indent=2))


def issue_comment(job: dict, store: Store, site_url: str) -> str:
    """Markdown posted back on the request issue."""
    icon = {"succeeded": "✅", "partial": "⚠️", "failed": "❌", "skipped": "⏭️"}.get(job["status"], "ℹ️")
    lines = [f"{icon} **{job['kind']}** finished with status **{job['status']}**.", ""]
    st = job.get("stats", {})
    if "new_papers" in st:
        lines.append(f"- New papers: **{st['new_papers']}** (seen {st.get('seen', 0)}, window {st.get('window')})")
        lines.append(f"- AI summaries: {st.get('summarised', 0)}" + (f" — {st['summary_note']}" if st.get("summary_note") else ""))
        lines.append(f"- Failed API requests: {job.get('failed_requests', 0)}")
    if st.get("report_id"):
        lines.append(f"- Report: {site_url}#/reports/{st['report_id']}")
    if st.get("answer_id"):
        ans = json.loads((store.dir / "answers" / f"{st['answer_id']}.json").read_text())
        lines += ["", "### Papers (published / preprint records)"]
        for p in ans["papers"]:
            tag = " *(preprint)*" if p.get("is_preprint") else ""
            lines.append(f"{p['n']}. [{p['title']}]({p.get('url')}) — {p.get('journal') or ''} {p.get('published') or ''}{tag}")
        lines += ["", "### AI-generated analysis (not peer-reviewed — verify against the papers)"]
        lines.append(ans.get("ai_analysis") or f"_{ans.get('ai_note') or 'No AI analysis.'}_")
        lines.append(f"\nOpen in dashboard: {site_url}#/assistant/{ans['id']}")
    for e in job.get("errors", [])[:10]:
        lines.append(f"- ⚠️ {e}")
    lines.append(f"\nDashboard: {site_url}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="radar")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("kind", choices=["latest", "refresh_all", "weekly", "monthly", "summarise"])
    r.add_argument("--ids", nargs="*")
    r.add_argument("--triggered-by", default="cli")
    a = sub.add_parser("ask")
    a.add_argument("question")
    a.add_argument("--answer-id")
    sub.add_parser("tick")
    sub.add_parser("issue")
    sf = sub.add_parser("settings-from-file")
    sf.add_argument("path")
    s = sub.add_parser("serve")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--lan", action="store_true", help="listen on all interfaces so your phone (same Wi-Fi) can connect")
    args = ap.parse_args(argv)

    if args.cmd == "serve":
        import uvicorn

        host = "0.0.0.0" if args.lan else args.host
        uvicorn.run("radar.server:app", host=host, port=args.port, log_level="info")
        return 0
    if args.cmd == "settings-from-file":
        data = json.loads(Path(args.path).read_text())
        save_settings(data)
        print("settings saved")
        return 0
    try:
        if args.cmd == "run":
            job = jobs.run_job(args.kind, paper_ids=args.ids, triggered_by=args.triggered_by)
        elif args.cmd == "ask":
            job = jobs.run_job("ask", question=args.question, answer_id=args.answer_id, triggered_by="cli")
        elif args.cmd == "tick":
            job = jobs.run_job("scheduled", triggered_by="schedule")
        else:  # issue
            title, body = os.environ.get("ISSUE_TITLE", ""), os.environ.get("ISSUE_BODY", "")
            m = ISSUE_TITLE.match(title)
            kind = m.group(1).lower() if m else ""
            num = os.environ.get("ISSUE_NUMBER", "0")
            if kind == "settings":
                raw = body.strip().strip("`").removeprefix("json").strip()
                save_settings(json.loads(raw))
                job = {"kind": "settings", "status": "succeeded", "stats": {}, "errors": []}
            elif kind == "ask":
                job = jobs.run_job("ask", question=body.strip()[:1000], answer_id=f"issue-{num}", triggered_by=f"issue #{num}")
            elif kind in ("latest", "refresh_all", "weekly", "monthly", "summarise"):
                ids = re.findall(r"\b[0-9a-f]{16}\b", body) if kind == "summarise" else None
                job = jobs.run_job(kind, paper_ids=ids or None, triggered_by=f"issue #{num}")
            else:
                job = {"kind": kind or "unknown", "status": "failed", "stats": {},
                       "errors": ["Unknown request. Title must start with [radar] latest|refresh_all|weekly|monthly|ask|summarise|settings"]}
            Path(os.environ.get("COMMENT_FILE", "comment.md")).write_text(
                issue_comment(job, Store(), os.environ.get("SITE_URL", "")), encoding="utf-8")
    except jobs.JobAlreadyRunning as e:
        print(f"Skipped: {e}", file=sys.stderr)
        if args.cmd == "issue":
            Path(os.environ.get("COMMENT_FILE", "comment.md")).write_text(f"⏳ {e}. Please retry when it finishes.")
        return 0
    _print_job(job)
    return 1 if job.get("status") == "failed" and args.cmd != "issue" else 0


if __name__ == "__main__":
    sys.exit(main())
