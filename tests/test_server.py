import time

import pytest
from fastapi.testclient import TestClient

from conftest import make_paper


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("RADAR_DISABLE_SCHEDULER", "1")
    from radar import server
    with TestClient(server.app) as c:
        yield c


def test_ping_status_settings(client):
    assert client.get("/api/ping").json()["mode"] == "local"
    assert "next_run" in client.get("/api/status").json()
    s = client.get("/api/settings").json()
    s["schedule"]["time_ist"] = "08:30"
    assert client.put("/api/settings", json=s).json()["schedule"]["time_ist"] == "08:30"
    s["schedule"]["frequency"] = "hourly"
    assert client.put("/api/settings", json=s).status_code == 400
    assert client.get("/").status_code == 200 and "Research Radar" in client.get("/").text


def test_job_start_and_duplicate_prevention(client, monkeypatch):
    from radar import jobs, pipeline
    from conftest import FakeLLM

    def slow_plan(mode, settings, start, end):
        def fn(h):
            time.sleep(1.0)
            return [make_paper(1)]
        return [("PubMed", "q", fn)]
    monkeypatch.setattr(pipeline, "plan_queries", slow_plan)
    orig = jobs.run_job
    monkeypatch.setattr(jobs, "run_job", lambda kind, **kw: orig(kind, llm=FakeLLM(), **kw))
    assert client.post("/api/jobs", json={"kind": "latest"}).json()["started"]
    assert client.post("/api/jobs", json={"kind": "latest"}).status_code == 409  # double click
    for _ in range(50):
        if not client.get("/api/status").json().get("running"):
            break
        time.sleep(0.1)
    st = client.get("/api/status").json()
    assert st["job"]["status"] == "succeeded" and st["last_run"]["new_papers"] == 1
    assert client.get("/data/papers_manifest.json").json()["count"] == 1  # persisted + served


def test_password_protection(monkeypatch):
    from radar import server
    monkeypatch.setattr(server, "PASSWORD", "s3cret")
    with TestClient(server.app) as c:
        assert c.get("/api/ping").status_code == 401
        assert c.get("/api/ping", auth=("radar", "s3cret")).status_code == 200
