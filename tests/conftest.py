import json
import pytest


@pytest.fixture(autouse=True)
def isolated_dirs(tmp_path, monkeypatch):
    """Every test gets its own empty data/ and config/ folders."""
    from radar import config
    data, cfg = tmp_path / "data", tmp_path / "config"
    monkeypatch.setattr(config, "DATA_DIR", data)
    monkeypatch.setattr(config, "CONFIG_DIR", cfg)
    monkeypatch.setattr(config, "OLLAMA_MODEL_ENV", "")
    return data, cfg


class FakeLLM:
    model = "fake"

    def __init__(self, up=True):
        self.up = up
        self.calls = 0

    def available(self):
        return (True, "ok") if self.up else (False, "Ollama is not running")

    def summarise(self, paper):
        self.calls += 1
        return {"text": f"Summary of {paper['title'][:30]}", "key_findings": ["k1"], "why_it_matters": "useful",
                "model": "ollama:fake"}

    def generate(self, prompt, as_json=False, max_tokens=700):
        self.calls += 1
        return "### Key innovations\n- Something [1]"


@pytest.fixture
def fake_llm():
    return FakeLLM()


def make_paper(i, title=None, **kw):
    p = {"title": title or f"Deep learning variant prioritization for rare disease exome sequencing study {i}",
         "abstract": "We present a variant prioritization method for whole exome sequencing in rare disease "
                     "patients using the human phenotype ontology and ACMG classification.",
         "authors": ["Doe J"], "journal": "Genome Med", "published": "2026-12-10", "doi": f"10.1000/test.{i}",
         "pmid": str(1000 + i), "url": f"https://example.org/{i}", "is_preprint": False, "sources": ["PubMed"]}
    p.update(kw)
    return p
