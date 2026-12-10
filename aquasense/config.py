"""Settings from environment variables, with an optional .env file (stdlib only, no python-dotenv needed)."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(ROOT / ".env")

USER_AGENT = os.environ.get("AQUASENSE_USER_AGENT") or "aquasense/0.1 (dev)"
USGS_API_KEY = os.environ.get("USGS_API_KEY") or None
CACHE_DIR = ROOT / (os.environ.get("AQUASENSE_CACHE_DIR") or "data/cache")
DB_PATH = ROOT / (os.environ.get("AQUASENSE_DB") or "data/aquasense.sqlite")
