"""User-editable settings, stored in config/settings.json (safe to commit: no secrets)."""
from __future__ import annotations

import copy
import json
from pathlib import Path

from . import config

FREQUENCIES = ("daily", "weekdays", "twice_daily", "weekly", "manual")

DEFAULT_SETTINGS: dict = {
    "schedule": {
        "frequency": "daily",  # daily | weekdays | twice_daily | weekly | manual
        "time_ist": "07:00",  # HH:MM, Asia/Kolkata
        "weekly_day": "mon",  # used when frequency == weekly
    },
    "lookback_days": 7,  # publication window for "Refresh all sources"
    "min_relevance": 50,  # papers at/above this score are summarised + highlighted
    "keep_threshold": 20,  # papers below this score are discarded as off-topic
    "auto_summarise": True,  # False = summarise only when you click "Summarise"
    "max_summaries_per_run": 12,
    "max_results_per_query": 40,
    "ollama_model": "llama3.2:3b",
    "sources": {
        "pubmed": True,
        "europepmc": True,
        "biorxiv": True,
        "medrxiv": True,
        "crossref": True,
        "openalex": True,
        "competitors": True,
    },
    "categories": [
        {
            "name": "Variant prioritisation & ranking",
            "query": '"variant prioritization" OR "variant prioritisation" OR "variant ranking" OR "gene prioritization"',
            "keywords": ["variant prioritization", "variant prioritisation", "variant ranking", "gene prioritization",
                         "gene prioritisation", "candidate variant", "exomiser", "lirical", "phen2gene"],
        },
        {
            "name": "AI pathogenicity prediction",
            "query": '"pathogenicity prediction" OR "variant effect prediction" OR "missense variant" AND ("deep learning" OR "machine learning" OR "language model")',
            "keywords": ["pathogenicity prediction", "variant effect prediction", "alphamissense", "revel", "cadd",
                         "deleteriousness", "missense", "protein language model", "deep learning", "machine learning"],
        },
        {
            "name": "CNV & structural variants",
            "query": '"copy number variant" OR "copy number variation" OR "structural variant" AND (interpretation OR detection OR calling)',
            "keywords": ["copy number variant", "copy number variation", "cnv", "structural variant", "sv calling",
                         "deletion", "duplication", "cnv interpretation", "classifycnv"],
        },
        {
            "name": "Clinical WGS / WES pipelines",
            "query": '"whole genome sequencing" OR "whole exome sequencing" OR "exome sequencing" AND (clinical OR diagnostic OR pipeline)',
            "keywords": ["whole genome sequencing", "whole-genome sequencing", "whole exome sequencing", "exome sequencing",
                         "wgs", "wes", "diagnostic yield", "variant calling", "bioinformatics pipeline", "reanalysis"],
        },
        {
            "name": "Rare disease & phenotype (HPO)",
            "query": '"rare disease" AND (diagnosis OR phenotype OR "human phenotype ontology")',
            "keywords": ["rare disease", "human phenotype ontology", "hpo", "phenotype-driven", "mendelian",
                         "undiagnosed", "deep phenotyping", "genetic diagnosis"],
        },
        {
            "name": "ACMG/AMP variant classification",
            "query": '"ACMG" OR "variant classification" OR "variant interpretation" OR "variants of uncertain significance"',
            "keywords": ["acmg", "amp guidelines", "variant classification", "variant interpretation", "clingen",
                         "variant of uncertain significance", "variants of uncertain significance", "vus", "clinvar"],
        },
        {
            "name": "Splicing & non-coding variants",
            "query": '"splicing variant" OR "splice variant" OR "non-coding variant" OR "noncoding variant" OR SpliceAI',
            "keywords": ["spliceai", "splicing", "splice variant", "non-coding variant", "noncoding variant",
                         "regulatory variant", "deep intronic", "rna-seq"],
        },
        {
            "name": "Long-read sequencing",
            "query": '"long-read sequencing" OR "nanopore sequencing" OR "PacBio HiFi"',
            "keywords": ["long-read", "long read sequencing", "nanopore", "pacbio", "hifi", "optical genome mapping"],
        },
        {
            "name": "Genomic foundation models & LLMs",
            "query": '("large language model" OR "foundation model" OR "genomic language model") AND (genomics OR variant OR clinical genetics)',
            "keywords": ["large language model", "llm", "foundation model", "genomic language model", "gpt",
                         "transformer", "dna language model", "agent"],
        },
    ],
    "competitors": [
        {"name": "Exomiser", "query": "Exomiser"},
        {"name": "Emedgene (Illumina)", "query": "Emedgene"},
        {"name": "Franklin (Genoox)", "query": "Franklin Genoox"},
        {"name": "Fabric Genomics", "query": "\"Fabric Genomics\" OR \"Fabric GEM\""},
        {"name": "Moon (Diploid/Invitae)", "query": "\"Moon\" AND \"Diploid\" AND variant"},
        {"name": "Varsome / Saphetor", "query": "VarSome"},
        {"name": "QIAGEN Clinical Insight", "query": "\"QIAGEN Clinical Insight\" OR \"QCI Interpret\""},
    ],
    "rss_feeds": [],  # optional extra competitor/news feeds: [{"name": "...", "url": "https://..."}]
    "core_terms": ["clinical", "diagnostic", "patients", "germline", "rare disease", "exome", "genome",
                   "variant", "interpretation", "pathogenic", "benchmark"],
}


def settings_path() -> Path:
    return config.CONFIG_DIR / "settings.json"


def _merge(defaults: dict, override: dict) -> dict:
    out = copy.deepcopy(defaults)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load_settings() -> dict:
    path = settings_path()
    data = {}
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8") or "{}")
    merged = _merge(DEFAULT_SETTINGS, data)
    if config.OLLAMA_MODEL_ENV:
        merged["ollama_model"] = config.OLLAMA_MODEL_ENV
    return validate(merged)


def validate(s: dict) -> dict:
    sched = s["schedule"]
    if sched.get("frequency") not in FREQUENCIES:
        raise ValueError(f"schedule.frequency must be one of {FREQUENCIES}")
    hh, mm = str(sched.get("time_ist", "07:00")).split(":")
    if not (0 <= int(hh) <= 23 and 0 <= int(mm) <= 59):
        raise ValueError("schedule.time_ist must be HH:MM")
    sched["time_ist"] = f"{int(hh):02d}:{int(mm):02d}"
    for key, lo, hi in (("lookback_days", 1, 365), ("min_relevance", 0, 100), ("keep_threshold", 0, 100),
                        ("max_summaries_per_run", 0, 200), ("max_results_per_query", 5, 200)):
        s[key] = int(s[key])
        if not lo <= s[key] <= hi:
            raise ValueError(f"{key} must be between {lo} and {hi}")
    for cat in s["categories"]:
        if not cat.get("name") or not cat.get("keywords"):
            raise ValueError("each category needs a name and at least one keyword")
        cat.setdefault("query", " OR ".join(f'"{k}"' for k in cat["keywords"][:4]))
        cat["keywords"] = [k.strip().lower() for k in cat["keywords"] if k.strip()]
    return s


def save_settings(s: dict) -> dict:
    s = validate(_merge(DEFAULT_SETTINGS, s))
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(s, indent=2) + "\n", encoding="utf-8")
    return s
