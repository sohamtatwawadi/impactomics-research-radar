"""Runtime configuration. Everything comes from environment variables (see .env.example)."""
from __future__ import annotations

import os
from pathlib import Path
from zoneinfo import ZoneInfo

try:  # optional: load a local .env file when present
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("RADAR_DATA_DIR", ROOT / "data"))
CONFIG_DIR = Path(os.environ.get("RADAR_CONFIG_DIR", ROOT / "config"))
WEB_DIR = ROOT / "web"

IST = ZoneInfo("Asia/Kolkata")

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434").rstrip("/")
OLLAMA_MODEL_ENV = os.environ.get("OLLAMA_MODEL", "")  # overrides settings.json when set
OLLAMA_TIMEOUT = float(os.environ.get("OLLAMA_TIMEOUT", "240"))

# Optional politeness / rate-limit settings for the public research APIs.
CONTACT_EMAIL = os.environ.get("CONTACT_EMAIL", "")
NCBI_API_KEY = os.environ.get("NCBI_API_KEY", "")

USER_AGENT = "ImpactOmicsResearchRadar/1.0" + (f" (mailto:{CONTACT_EMAIL})" if CONTACT_EMAIL else "")
