"""Schema migrations for the JSON research database.

Each migration is a function `mNNNN_description(store_dir)`; they run in order and the
applied version is recorded in data/meta.json -> "schema_version". Add new migrations at
the end of MIGRATIONS and never edit one that has shipped.
"""
from __future__ import annotations

from pathlib import Path


def m0001_initial(data_dir: Path) -> None:
    for folder in ("papers", "reports", "answers"):
        (data_dir / folder).mkdir(parents=True, exist_ok=True)


def m0002_paper_defaults(data_dir: Path) -> None:
    """Ensure every stored paper has the fields the dashboard relies on."""
    from .store import read_json, write_json

    defaults = {"sources": [], "categories": [], "competitors": [], "matched": [], "relevance": 0,
                "summary": None, "is_preprint": False, "starred": False}
    for f in (data_dir / "papers").glob("*.json"):
        rows = read_json(f, []) or []
        changed = False
        for p in rows:
            for k, v in defaults.items():
                if k not in p:
                    p[k] = v
                    changed = True
        if changed:
            write_json(f, rows)


MIGRATIONS = [m0001_initial, m0002_paper_defaults]
SCHEMA_VERSION = len(MIGRATIONS)


def migrate(store) -> int:
    from .store import read_json, write_json

    meta = read_json(store.dir / "meta.json", {}) or {}
    current = int(meta.get("schema_version", 0))
    for i, fn in enumerate(MIGRATIONS, start=1):
        if i > current:
            fn(store.dir)
            meta["schema_version"] = i
            write_json(store.dir / "meta.json", meta)
    return int(meta.get("schema_version", 0))
