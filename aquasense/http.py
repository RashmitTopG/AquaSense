"""Tiny HTTP helper: GET JSON with a User-Agent, simple on-disk TTL cache, and retry on 429/5xx.

Swap for httpx + hishel once the project takes on dependencies.
"""
from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request

from . import config


def get_json(url: str, params: dict | None = None, *, ttl: int = 600, headers: dict | None = None,
             retries: int = 3) -> dict | list:
    if params:
        url = f"{url}?{urllib.parse.urlencode({k: v for k, v in params.items() if v is not None}, doseq=True)}"

    config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = config.CACHE_DIR / (hashlib.sha256(url.encode()).hexdigest()[:24] + ".json")
    if ttl > 0 and cache_file.exists() and time.time() - cache_file.stat().st_mtime < ttl:
        return json.loads(cache_file.read_text())

    req = urllib.request.Request(url, headers={"User-Agent": config.USER_AGENT,
                                               "Accept": "application/json", **(headers or {})})
    delay = 2.0
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = resp.read().decode("utf-8")
            break
        except urllib.error.HTTPError as err:
            if err.code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(delay)
                delay *= 2
                continue
            raise
    data = json.loads(body)
    if ttl > 0:
        cache_file.write_text(body)
    return data
