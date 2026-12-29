"""Tells a Slack channel about squawk 7500, which is never published by itself: people look at it first.

Needs SLACK_WEBHOOK_URL in .env, an "incoming webhook" of the channel; without it nothing is sent.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os

import requests

WAIT = timedelta(hours=24)                   # a 7500 is published only this long after it ended


def configured() -> bool:
    return bool(os.getenv("SLACK_WEBHOOK_URL"))


def send(text: str, session: requests.Session) -> bool:
    """False if Slack did not take it; the webhook's address is a secret, so it is never printed."""
    try:
        response = session.post(os.environ["SLACK_WEBHOOK_URL"], json={"text": text, "unfurl_links": False}, timeout=15)
        if response.status_code == 200:
            return True
        print(f"Slack refused the message: HTTP {response.status_code}")
    except requests.RequestException as exc:
        print(f"Slack not reached: {type(exc).__name__}")
    return False


def _plain(value: object) -> str:
    """Received text cannot add links or mentions to the message."""
    return str(value).strip().replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _details(aircraft: dict) -> list[str]:
    number = lambda key, unit: f"{aircraft[key]:,.0f} {unit}".replace(",", ".") if isinstance(aircraft.get(key), (int, float)) else None
    route, place = aircraft.get("_route") or {}, (aircraft.get("_place") or {}).get("it")
    ends = [(route.get(k) or {}).get("iata_code") for k in ("origin", "destination")]
    company = route.get("airline") or aircraft.get("_airline")
    identity = [aircraft.get("flight"), aircraft.get("r"), aircraft.get("t"), f"ICAO {str(aircraft['hex']).upper()}"]
    height = "a terra" if aircraft.get("alt_baro") == "ground" else number("alt_baro", "piedi")
    lines = [("Aereo", " · ".join(dict.fromkeys(_plain(v) for v in identity if v and str(v).strip()))), ("Compagnia", company),
             ("Rotta prevista", " → ".join(ends) if all(ends) else None), ("Dove", place),
             ("Quota e velocità", ", ".join(v for v in (height, number("gs", "nodi")) if v))]
    return [f"• *{name}:* {value if name == 'Aereo' else _plain(value)}" for name, value in lines if value]


def live_text(aircraft: dict, now: datetime) -> str:
    return "\n".join([
        "⚠️ *Squawk 7500 in questo momento: da valutare* (non pubblicato)", *_details(aircraft),
        f"• *Visto:* {now:%d/%m/%Y %H:%M} UTC",
        f"• *Mappa:* https://globe.adsb.lol/?icao={aircraft['hex']}",
        "_Può essere un errore di digitazione: il segnale da solo non conferma un dirottamento. "
        "Domani arriva qui la durata esatta._"])


def archive_text(aircraft: dict, event: dict, day: str) -> str:
    start, end = (datetime.fromtimestamp(event[k], timezone.utc) for k in ("start", "end"))
    seconds = event["end"] - event["start"]
    length = f"{seconds / 60:.0f} minuti" if seconds >= 90 else f"{seconds:.0f} secondi"
    return "\n".join([
        "📋 *Squawk 7500 dall'archivio: lo pubblichiamo?*", *_details(aircraft),
        f"• *Codice attivo:* {start:%d/%m/%Y %H:%M}–{end:%H:%M} UTC, {length}",
        f"• *Traccia:* https://globe.adsb.lol/?icao={event['hex']}&amp;showTrace={day}",
        f"Se è vero, si può pubblicare dal {end + WAIT:%d/%m/%Y %H:%M} UTC, sul server:",
        f"```cd /var/www/html/ads-exchange-squawk && /usr/bin/python3 history.py --date {day} --only {event['hex']} --allow-7500 "
        "--publish-facebook --publish-instagram --publish-x --as-reels --reels-3d```"])


def too_early(event: dict, now: datetime) -> bool:
    return now < datetime.fromtimestamp(event["end"], timezone.utc) + WAIT
