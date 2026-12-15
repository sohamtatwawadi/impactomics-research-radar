from datetime import datetime

from conftest import make_paper
from radar import schedule
from radar.config import IST
from radar.dedup import norm_doi, paper_id, title_key
from radar.migrations import SCHEMA_VERSION
from radar.scoring import score_paper
from radar.settings import load_settings, save_settings
from radar.store import Store


def test_doi_normalisation_and_biorxiv_versions():
    assert norm_doi("https://doi.org/10.1101/2026.01.01.123456v2") == "10.1101/2026.01.01.123456"
    assert norm_doi("DOI: 10.1000/ABC.") == "10.1000/abc"
    assert norm_doi(None) is None


def test_title_key_ignores_markup_and_case():
    assert title_key("A <i>Novel</i> CNV caller!") == title_key("a novel cnv caller")


def test_paper_id_is_stable():
    p = make_paper(1)
    assert paper_id(p) == paper_id(dict(p, title="other"))  # DOI wins


def test_scoring_relevant_vs_irrelevant():
    s = load_settings()
    good = score_paper(make_paper(1), s)
    bad = score_paper({"title": "Coral reef bleaching in the Pacific", "abstract": "Ocean temperatures rose."}, s)
    assert good["relevance"] >= 50
    assert "Variant prioritisation & ranking" in good["categories"]
    assert bad["relevance"] < 20 and bad["categories"] == []


def test_scoring_detects_competitors_and_hyphen_variants():
    s = load_settings()
    r = score_paper({"title": "Benchmarking Exomiser on long read sequencing data", "abstract": "long-read nanopore"}, s)
    assert "Exomiser" in r["competitors"]
    assert "Long-read sequencing" in r["categories"]


def test_store_dedup_merges_sources_and_persists():
    st = Store()
    a, new_a = st.upsert(make_paper(1, sources=["PubMed"], abstract=""))
    b, new_b = st.upsert(make_paper(1, sources=["Europe PMC"], doi="https://doi.org/10.1000/TEST.1"))
    c, new_c = st.upsert(make_paper(2, doi=None, pmid=None, title="Exactly the same long title about CNV calling methods"))
    d, new_d = st.upsert(make_paper(3, doi=None, pmid=None, title="exactly the same long title about cnv calling methods."))
    assert (new_a, new_b, new_c, new_d) == (True, False, True, False)
    assert a["sources"] == ["Europe PMC", "PubMed"] and a["abstract"]  # abstract filled in by merge
    st.save()
    again = Store()
    assert len(again.papers) == 2
    assert again.meta()["schema_version"] == SCHEMA_VERSION


def test_settings_validation_roundtrip():
    s = load_settings()
    s["schedule"]["time_ist"] = "6:5"
    saved = save_settings(s)
    assert saved["schedule"]["time_ist"] == "06:05"
    s["min_relevance"] = 500
    try:
        save_settings(s)
        raise AssertionError("should reject")
    except ValueError:
        pass


def _t(h, m=0, day=16):
    return datetime(2026, 12, day, h, m, tzinfo=IST)  # 16 Dec 2026 is a Wednesday


def test_schedule_daily_due_once_and_catch_up():
    sch = {"frequency": "daily", "time_ist": "07:00"}
    assert schedule.is_due(sch, None, _t(6, 59)) is None  # yesterday 07:00 is >20h old: skipped, not run late
    slot = schedule.is_due(sch, None, _t(7, 5))
    assert slot == _t(7)
    assert schedule.is_due(sch, slot.isoformat(), _t(9)) is None  # never twice
    assert schedule.is_due(sch, _t(7, day=15).isoformat(), _t(13)) == _t(7)  # laptop woke late: catch up
    assert schedule.next_slot(sch, _t(8)) == _t(7, day=17)


def test_schedule_weekdays_manual_weekly_twice():
    assert schedule.next_slot({"frequency": "weekdays", "time_ist": "07:00"}, _t(8, day=18)).day == 21  # Fri -> Mon
    assert schedule.is_due({"frequency": "manual", "time_ist": "07:00"}, None, _t(8)) is None
    assert schedule.next_slot({"frequency": "weekly", "time_ist": "07:00", "weekly_day": "mon"}, _t(8)).day == 21
    tw = {"frequency": "twice_daily", "time_ist": "07:00"}
    assert schedule.next_slot(tw, _t(8)) == _t(19)
