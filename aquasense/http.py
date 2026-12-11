"""Tiny HTTP helper: GET JSON with a User-Agent, simple on-disk TTL cache, and retry on 429/5xx.

Stdlib only. Safe to call from several threads at once (cache files are written atomically).
Swap for httpx + hishel once the project takes on more dependencies.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

from . import config


def build_url(url: str, params: dict | None = None) -> str:
    if not params:
        return url
    return f"{url}?{urllib.parse.urlencode({k: v for k, v in params.items() if v is not None}, doseq=True)}"


def get_json(url: str, params: dict | None = None, *, ttl: int = 600, headers: dict | None = None,
             retries: int = 3, timeout: float = 30, not_found_ok: bool = False) -> dict | list | None:
    """GET a JSON document.

    ttl: seconds to reuse the cached copy (0 = no cache).
    not_found_ok: return None on 404 (and cache that answer) instead of raising.
    """
    url = build_url(url, params)

    config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = config.CACHE_DIR / (hashlib.sha256(url.encode()).hexdigest()[:24] + ".json")
    if ttl > 0 and cache_file.exists() and time.time() - cache_file.stat().st_mtime < ttl:
        try:
            return json.loads(cache_file.read_text())
        except json.JSONDecodeError:
            pass  # torn/corrupt cache file: refetch

    req = urllib.request.Request(url, headers={"User-Agent": config.USER_AGENT,
                                               "Accept": "application/json", **(headers or {})})
    delay = 2.0
    body = None
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8")
            break
        except urllib.error.HTTPError as err:
            if err.code == 404 and not_found_ok:
                body = "null"
                break
            if err.code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(delay)
                delay *= 2
                continue
            raise
    data = json.loads(body)
    if ttl > 0:
        _atomic_write(cache_file, body)
    return data


def _atomic_write(path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
