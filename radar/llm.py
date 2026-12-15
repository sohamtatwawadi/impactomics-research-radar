"""Free, local AI via Ollama (https://ollama.com). Everything degrades gracefully when it is
not running: papers are still collected, scored and shown - just without AI summaries."""
from __future__ import annotations

import json

import httpx

from . import config

SUMMARY_PROMPT = """You are a genomics research analyst for ImpactOmics, a company building clinical
variant-interpretation and variant-prioritisation software for WGS/WES (rare disease, ACMG
classification, CNV interpretation).

Summarise the paper below using ONLY the title and abstract. Do not invent results.
Return JSON with exactly these keys:
  "summary": 2-3 sentence plain-English summary of what was done and found,
  "key_findings": list of up to 3 short bullet strings (facts stated in the abstract),
  "why_it_matters": 1-2 sentences on how this could matter for ImpactOmics products
                    (this part is your opinion, keep it concrete).

Title: {title}
Journal: {journal} ({published})
Abstract: {abstract}
"""


class LLMUnavailable(Exception):
    pass


class Ollama:
    def __init__(self, model: str, url: str | None = None, timeout: float | None = None):
        self.model = model
        self.url = url or config.OLLAMA_URL
        self.timeout = timeout or config.OLLAMA_TIMEOUT

    def available(self) -> tuple[bool, str]:
        try:
            r = httpx.get(f"{self.url}/api/tags", timeout=3)
            r.raise_for_status()
        except Exception:
            return False, f"Ollama is not running at {self.url}"
        names = {m.get("name") for m in r.json().get("models", [])}
        if self.model not in names and f"{self.model}:latest" not in names:
            return False, f"Ollama model '{self.model}' is not downloaded (run: ollama pull {self.model})"
        return True, "ok"

    def generate(self, prompt: str, as_json: bool = False, max_tokens: int = 700) -> str:
        body = {"model": self.model, "prompt": prompt, "stream": False,
                "options": {"temperature": 0.2, "num_predict": max_tokens, "num_ctx": 8192}}
        if as_json:
            body["format"] = "json"
        try:
            r = httpx.post(f"{self.url}/api/generate", json=body, timeout=self.timeout)
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise LLMUnavailable(f"Ollama request failed: {e}") from e
        return r.json().get("response", "").strip()

    def summarise(self, paper: dict) -> dict:
        prompt = SUMMARY_PROMPT.format(title=paper.get("title"), journal=paper.get("journal") or "unknown",
                                       published=paper.get("published") or "n.d.",
                                       abstract=(paper.get("abstract") or "(no abstract available)")[:6000])
        raw = self.generate(prompt, as_json=True, max_tokens=450)
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            data = {"summary": raw[:800]}
        findings = data.get("key_findings") or []
        if isinstance(findings, str):
            findings = [findings]
        return {
            "text": str(data.get("summary") or "").strip(),
            "key_findings": [str(f).strip() for f in findings if str(f).strip()][:3],
            "why_it_matters": str(data.get("why_it_matters") or "").strip(),
            "model": f"ollama:{self.model}",
        }
