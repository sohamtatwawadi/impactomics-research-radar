"""Shared HTTP client: polite throttling per host + retries with exponential backoff."""
from __future__ import annotations

import threading
import time
from urllib.parse import urlparse

import httpx

from .. import config

RETRY_STATUS = {408, 425, 429, 500, 502, 503, 504}
MIN_INTERVAL = {"eutils.ncbi.nlm.nih.gov": 0.4 if not config.NCBI_API_KEY else 0.12}
DEFAULT_INTERVAL = 0.15


class SourceError(Exception):
    """Raised when a research API keeps failing after all retries."""


class Http:
    def __init__(self, timeout: float = 30.0, retries: int = 3, backoff: float = 1.5, client: httpx.Client | None = None):
        self.client = client or httpx.Client(timeout=timeout, headers={"User-Agent": config.USER_AGENT},
                                             follow_redirects=True)
        self.retries = retries
        self.backoff = backoff
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()
        self.request_count = 0
        self.failed_requests = 0

    def _throttle(self, host: str) -> None:
        with self._lock:
            wait = self._last.get(host, 0) + MIN_INTERVAL.get(host, DEFAULT_INTERVAL) - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last[host] = time.monotonic()

    def get(self, url: str, params: dict | None = None) -> httpx.Response:
        host = urlparse(url).hostname or ""
        last_err: Exception | None = None
        for attempt in range(self.retries + 1):
            self._throttle(host)
            self.request_count += 1
            r = None
            try:
                r = self.client.get(url, params=params)
                if r.status_code in RETRY_STATUS:
                    last_err = SourceError(f"HTTP {r.status_code} from {host}")
                else:
                    r.raise_for_status()
                    return r
            except httpx.HTTPStatusError as e:  # 4xx other than the retryable ones: give up now
                self.failed_requests += 1
                raise SourceError(f"HTTP {e.response.status_code} from {host}") from e
            except httpx.TransportError as e:
                last_err = SourceError(f"{type(e).__name__} contacting {host}")
            if attempt < self.retries:
                retry_after = 0.0
                try:
                    retry_after = min(float(r.headers.get("retry-after", 0)), 30.0) if r is not None else 0.0
                except ValueError:
                    pass
                time.sleep(max(retry_after, self.backoff * (2 ** attempt)))
        self.failed_requests += 1
        raise last_err or SourceError(f"request to {host} failed")

    def json(self, url: str, params: dict | None = None):
        return self.get(url, params).json()

    def close(self) -> None:
        self.client.close()
