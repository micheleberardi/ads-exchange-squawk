"""Scheduled route for a callsign, from the free adsbdb.com API.

adsbdb maps a callsign to the route it is normally flown on (origin, destination,
airline). That is a schedule, not a live flight plan: callsigns are reused and
flights divert. So a route is kept only when the aircraft's observed position fits
it, i.e. lies reasonably close to the line between the two airports; otherwise it is
dropped. Callers should still label it "scheduled, unconfirmed".
"""
from __future__ import annotations

import json
from math import asin, cos, radians, sin, sqrt
from pathlib import Path
import re
import time

import requests

ADSBDB_URL = "https://api.adsbdb.com/v0/callsign/{callsign}"
AIRLINE_URL = "https://api.adsbdb.com/v0/airline/{code}"
AIRLINE_CACHE_SECONDS = 30 * 86400
USER_AGENT = "SquawkRadar/0.2 (https://github.com/micheleberardi/ads-exchange-squawk)"
CACHE_SECONDS = 24 * 3600


def _km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dlat, dlon = radians(lat2 - lat1), radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return 2 * 6371 * asin(sqrt(a))


def _airport(raw: dict) -> dict | None:
    lat, lon = raw.get("latitude"), raw.get("longitude")
    if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
        return None
    return {"iata_code": raw.get("iata_code"), "icao_code": raw.get("icao_code"),
            "name": raw.get("name"), "municipality": raw.get("municipality"),
            "latitude": float(lat), "longitude": float(lon)}


def _fits(route: dict, lat: float, lon: float) -> bool:
    o, d = route["origin"], route["destination"]
    direct = _km(o["latitude"], o["longitude"], d["latitude"], d["longitude"])
    via_aircraft = (_km(o["latitude"], o["longitude"], lat, lon)
                    + _km(lat, lon, d["latitude"], d["longitude"]))
    # Allow normal routing plus holding or a diversion area near either end.
    return via_aircraft <= direct * 1.35 + 250


def _lookup(callsign: str, session: requests.Session) -> dict | None:
    response = session.get(ADSBDB_URL.format(callsign=callsign),
                           headers={"User-Agent": USER_AGENT}, timeout=15)
    if response.status_code == 404:
        return None  # unknown callsign
    response.raise_for_status()
    flightroute = (response.json().get("response") or {}).get("flightroute")
    if not isinstance(flightroute, dict):
        return None
    origin = _airport(flightroute.get("origin") or {})
    destination = _airport(flightroute.get("destination") or {})
    if not origin or not destination:
        return None
    airline = (flightroute.get("airline") or {}).get("name")
    return {"origin": origin, "destination": destination, "airline": airline}


def flight_route(callsign: object, lat: object, lon: object, cache_file: Path,
                 session: requests.Session | None = None) -> dict | None:
    """Return {"origin", "destination", "airline"} when known and plausible, else None."""
    callsign = str(callsign or "").strip().upper()
    if not callsign or not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
        return None
    cache: dict = {}
    if cache_file.exists():
        try:
            cache = json.loads(cache_file.read_text())
        except (OSError, ValueError):
            cache = {}
    entry = cache.get(callsign)
    if entry and time.time() - entry.get("at", 0) < CACHE_SECONDS:
        route = entry.get("route")
    else:
        try:
            route = _lookup(callsign, session or requests.Session())
        except (requests.RequestException, ValueError):
            return None  # not cached: try again next cycle
        cache[callsign] = {"at": time.time(), "route": route}
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(cache))
    if route and _fits(route, lat, lon):
        return route
    return None


def airline_name(callsign: object, cache_file: Path, session: requests.Session | None = None) -> str | None:
    """Operator from an airline callsign (RUK31TD -> Ryanair UK).

    Private aircraft transmit their registration instead, so they get None: the name of a
    private owner is never looked up.
    """
    match = re.fullmatch(r"([A-Z]{3})\d[A-Z0-9]*", str(callsign or "").strip().upper())
    if not match:
        return None
    code = match.group(1)
    try:
        cache = json.loads(cache_file.read_text())
    except (OSError, ValueError):
        cache = {}
    entry = cache.get(code)
    if entry and time.time() - entry.get("at", 0) < AIRLINE_CACHE_SECONDS:
        return entry.get("name")
    try:
        response = (session or requests.Session()).get(AIRLINE_URL.format(code=code),
                                                       headers={"User-Agent": USER_AGENT}, timeout=15)
        if response.status_code != 404:
            response.raise_for_status()
        found = response.json().get("response") if response.ok else None
    except (requests.RequestException, ValueError):
        return None  # not cached: try again next time
    # Several airlines can share a code over the years; name one only when it is unambiguous.
    name = found[0].get("name") if isinstance(found, list) and len(found) == 1 else None
    cache[code] = {"at": time.time(), "name": name}
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(cache))
    return name
