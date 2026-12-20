"""Approximate place name under an aircraft, via OpenStreetMap Nominatim.

Nominatim usage policy: at most one request per second, an identifying
User-Agent, and results cached. Alerts are rare, so a small JSON cache keyed
by rounded coordinates is enough. The result describes the area below the
observed ADS-B position only; it says nothing about origin or destination.
"""
from __future__ import annotations

import json
from pathlib import Path
import time
import unicodedata

import requests

NOMINATIM_URL = "https://nominatim.openstreetmap.org/reverse"
USER_AGENT = "SquawkAlerts/1.0 (+https://github.com/micheleberardi/ads-exchange-squawk)"
_last_request = 0.0

LOCAL_KEYS = ("city", "town", "village", "municipality", "hamlet", "suburb", "county")
REGION_KEYS = ("state", "province", "region", "state_district")


def _ascii(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


def _label(address: dict) -> str | None:
    local = next((address[k] for k in LOCAL_KEYS if address.get(k)), None)
    region = next((address[k] for k in REGION_KEYS if address.get(k)), None)
    country = address.get("country")
    parts = [p for p in (local, region, country) if p]
    # Drop repeats such as "Monaco, Monaco".
    unique = [p for i, p in enumerate(parts) if p not in parts[:i]]
    return ", ".join(unique) or None


def _lookup(lat: float, lon: float, language: str, session: requests.Session) -> str | None:
    global _last_request
    wait = 1.1 - (time.monotonic() - _last_request)
    if wait > 0:
        time.sleep(wait)
    _last_request = time.monotonic()
    response = session.get(
        NOMINATIM_URL,
        params={"lat": f"{lat:.4f}", "lon": f"{lon:.4f}", "format": "jsonv2",
                "zoom": 10, "addressdetails": 1, "accept-language": language},
        headers={"User-Agent": USER_AGENT}, timeout=15,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or payload.get("error"):
        return None  # typically open sea or no data
    return _label(payload.get("address") or {})


def place_name(lat: object, lon: object, cache_file: Path,
               session: requests.Session | None = None) -> dict | None:
    """Return {"en": ..., "it": ...} for the area below lat/lon, or None."""
    if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
        return None
    key = f"{lat:.2f},{lon:.2f}"  # ~1 km grid
    cache: dict = {}
    if cache_file.exists():
        try:
            cache = json.loads(cache_file.read_text())
        except (OSError, ValueError):
            cache = {}
    if key in cache:
        return cache[key]
    session = session or requests.Session()
    try:
        english = _lookup(lat, lon, "en", session)
        italian = _lookup(lat, lon, "it", session) if english else None
    except (requests.RequestException, ValueError):
        return None  # do not cache failures; try again next cycle
    result = {"en": english, "it": italian or english} if english else None
    cache[key] = result
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(cache, ensure_ascii=False, indent=0))
    return result


def ascii_place(place: dict | None, language: str = "en") -> str | None:
    """Accent-free version for the image renderer's default font."""
    if not place or not place.get(language):
        return None
    return _ascii(place[language])
