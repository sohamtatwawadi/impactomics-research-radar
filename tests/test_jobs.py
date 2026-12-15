import json
from datetime import date

import pytest

from conftest import FakeLLM, make_paper
from radar import jobs, pipeline
from radar.settings import load_settings
from radar.sources.http import Http, SourceError
from radar.store import Store


def fake_tasks(papers_by_source, fail=()):
    def plan(mode, settings, start, end):
        tasks = []
        for label, papers in papers_by_source.items():
            if label in fail:
                def fn(h, label=label):
                    raise SourceError(f"HTTP 503 from {label}")
            else:
                def fn(h, papers=papers):
                    return [dict(p) for p in papers]
            tasks.append((label, "test query", fn))
        return tasks
    return plan


@pytest.fixture
def settings():
    s = load_settings()
    s["max_summaries_per_run"] = 2
    return s


def test_latest_job_dedupes_scores_summarises(monkeypatch, settings, fake_llm):
    monkeypatch.setattr(pipeline, "plan_queries", fake_tasks({
        "PubMed": [make_paper(1), make_paper(2), make_paper(9, title="Coral reef bleaching", abstract="ocean")],
        "Europe PMC": [make_paper(1, sources=["Europe PMC"])],  # duplicate of PubMed #1
    }))
    job = jobs.run_job("latest", settings=settings, llm=fake_llm)
    assert job["status"] == "succeeded"
    assert job["stats"]["new_papers"] == 2 and job["stats"]["discarded_low_relevance"] == 1
    assert job["stats"]["summarised"] == 2
    st = Store()
    assert len(st.papers) == 2
    merged = [p for p in st.papers.values() if p["doi"] == "10.1000/test.1"][0]
    assert merged["sources"] == ["Europe PMC", "PubMed"]
    status = st.status()
    assert status["last_run"]["new_papers"] == 2 and status["last_success"] and status["next_run"]
    assert jobs.current_job(st) is None  # lock released


def test_rerun_does_not_duplicate(monkeypatch, settings, fake_llm):
    monkeypatch.setattr(pipeline, "plan_queries", fake_tasks({"PubMed": [make_paper(1)]}))
    jobs.run_job("latest", settings=settings, llm=fake_llm)
    job2 = jobs.run_job("latest", settings=settings, llm=fake_llm)
    assert job2["stats"]["new_papers"] == 0 and len(Store().papers) == 1
    assert fake_llm.calls == 1  # already summarised paper is not re-summarised


def test_source_failure_is_reported_and_previous_data_kept(monkeypatch, settings, fake_llm):
    monkeypatch.setattr(pipeline, "plan_queries", fake_tasks({"PubMed": [make_paper(1)]}))
    jobs.run_job("latest", settings=settings, llm=fake_llm)
    monkeypatch.setattr(pipeline, "plan_queries", fake_tasks({"PubMed": [], "OpenAlex": [make_paper(5)]}, fail=("PubMed",)))
    job = jobs.run_job("refresh_all", settings=settings, llm=fake_llm)
    assert job["status"] == "partial" and "PubMed" in job["errors"][0]
    assert len(Store().papers) == 2
    monkeypatch.setattr(pipeline, "plan_queries", fake_tasks({"PubMed": []}, fail=("PubMed",)))
    job = jobs.run_job("latest", settings=settings, llm=fake_llm)
    assert job["status"] == "failed" and len(Store().papers) == 2  # nothing lost


def test_duplicate_job_is_rejected(monkeypatch, settings):
    st = Store()
    with jobs.job_lock(st, {"kind": "latest"}):
        with pytest.raises(jobs.JobAlreadyRunning):
            jobs.run_job("latest", store=st, settings=settings)


def test_stale_lock_is_recovered(settings, monkeypatch):
    st = Store()
    (st.dir / ".job.lock").write_text("{}")
    monkeypatch.setattr(jobs, "STALE_LOCK_SECONDS", -1)
    monkeypatch.setattr(pipeline, "plan_queries", fake_tasks({}))
    assert jobs.run_job("latest", store=st, settings=settings, llm=FakeLLM())["status"] in ("succeeded", "failed")


def test_no_ai_still_collects_papers(monkeypatch, settings):
    monkeypatch.setattr(pipeline, "plan_queries", fake_tasks({"PubMed": [make_paper(1)]}))
    job = jobs.run_job("latest", settings=settings, llm=FakeLLM(up=False))
    assert job["status"] == "succeeded" and job["stats"]["summarised"] == 0
    assert "not running" in job["stats"]["summary_note"]


def test_manual_summarise_specific_paper(monkeypatch, settings, fake_llm):
    settings["auto_summarise"] = False
    monkeypatch.setattr(pipeline, "plan_queries", fake_tasks({"PubMed": [make_paper(1)]}))
    jobs.run_job("latest", settings=settings, llm=fake_llm)
    pid = next(iter(Store().papers))
    assert Store().papers[pid]["summary"] is None
    job = jobs.run_job("summarise", settings=settings, paper_ids=[pid], llm=fake_llm)
    assert job["stats"]["summarised"] == 1 and Store().papers[pid]["summary"]["text"]


def test_scheduled_tick_runs_once_per_slot(monkeypatch, settings, fake_llm):
    from datetime import datetime
    from radar.config import IST
    monkeypatch.setattr(pipeline, "plan_queries", fake_tasks({"PubMed": [make_paper(1)]}))
    now = datetime(2026, 12, 16, 7, 10, tzinfo=IST)
    assert jobs.run_job("scheduled", settings=settings, llm=fake_llm, now=now)["status"] == "succeeded"
    assert jobs.run_job("scheduled", settings=settings, llm=fake_llm, now=now)["status"] == "skipped"


def test_reports_and_assistant(monkeypatch, settings, fake_llm):
    monkeypatch.setattr(pipeline, "plan_queries", fake_tasks({"PubMed": [make_paper(i) for i in range(8)]}))
    jobs.run_job("latest", settings=settings, llm=fake_llm)
    job = jobs.run_job("weekly", settings=settings, llm=fake_llm)
    rep = json.loads((Store().dir / "reports" / f"{job['stats']['report_id']}.json").read_text())
    assert rep["stats"]["papers"] == 8 and rep["ai_analysis"] and rep["top_papers"]
    assert json.loads((Store().dir / "reports" / "index.json").read_text())[0]["id"] == rep["id"]
    job = jobs.run_job("ask", settings=settings, llm=fake_llm, question="latest variant prioritization methods?", answer_id="a1",
                       http=Http(retries=0))
    ans = json.loads((Store().dir / "answers" / "a1.json").read_text())
    assert ans["papers"] and ans["papers"][0]["url"] and ans["ai_analysis"]
