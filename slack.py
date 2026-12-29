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
    number = lambda key, unit: f"{aircraft[key]:,.0f} {unit}" if isinstance(aircraft.get(key), (int, float)) else None
    route, place = aircraft.get("_route") or {}, (aircraft.get("_place") or {}).get("en")
    ends = [(route.get(k) or {}).get("iata_code") for k in ("origin", "destination")]
    company = route.get("airline") or aircraft.get("_airline")
    identity = [aircraft.get("flight"), aircraft.get("r"), aircraft.get("t"), f"ICAO {str(aircraft['hex']).upper()}"]
    height = "on the ground" if aircraft.get("alt_baro") == "ground" else number("alt_baro", "feet")
    lines = [("Aircraft", " · ".join(dict.fromkeys(_plain(v) for v in identity if v and str(v).strip()))), ("Airline", company),
             ("Scheduled route", " → ".join(ends) if all(ends) else None), ("Where", place),
             ("Altitude and speed", ", ".join(v for v in (height, number("gs", "knots")) if v))]
    return [f"• *{name}:* {value if name == 'Aircraft' else _plain(value)}" for name, value in lines if value]


def live_text(aircraft: dict, now: datetime) -> str:
    return "\n".join([
        "⚠️ *Squawk 7500 right now: to be reviewed* (not published)", *_details(aircraft),
        f"• *Seen:* {now:%b %d, %Y %H:%M} UTC",
        f"• *Map:* https://globe.adsb.lol/?icao={aircraft['hex']}",
        "_It may be a typing mistake: the signal alone does not confirm a hijacking. "
        "The exact duration arrives here tomorrow._"])


def archive_text(aircraft: dict, event: dict, day: str) -> str:
    start, end = (datetime.fromtimestamp(event[k], timezone.utc) for k in ("start", "end"))
    seconds = event["end"] - event["start"]
    length = f"{seconds / 60:.0f} minutes" if seconds >= 90 else f"{seconds:.0f} seconds"
    return "\n".join([
        "📋 *Squawk 7500 from the archive: do we publish it?*", *_details(aircraft),
        f"• *Code active:* {start:%b %d, %Y %H:%M}–{end:%H:%M} UTC, {length}",
        f"• *Track:* https://globe.adsb.lol/?icao={event['hex']}&amp;showTrace={day}",
        f"If it is real, it can be published from {end + WAIT:%b %d, %Y %H:%M} UTC, on the server:",
        f"```cd /var/www/html/ads-exchange-squawk && /usr/bin/python3 history.py --date {day} --only {event['hex']} --allow-7500 "
        "--publish-facebook --publish-instagram --publish-x --as-reels --reels-3d```"])


def too_early(event: dict, now: datetime) -> bool:
    return now < datetime.fromtimestamp(event["end"], timezone.utc) + WAIT
