"""Private notes about a few aircraft: each finished flight goes to the Slack channel, never to social media.

JETS in .env lists them as "name:ICAO hex", separated by commas; the list stays there, out of the code.
history.py keeps their points while it reads the day's archive, so a flight is told the day after it ended.

    python jets.py --test               # sends one invented flight to Slack
    python jets.py --date 2026-12-22    # prints that day's flights (about 4 GB to read); sends nothing
"""
from __future__ import annotations

import argparse
import csv
from datetime import date, datetime, timedelta, timezone
import json
from math import cos, radians
import os
from pathlib import Path
import re
import sqlite3
import tempfile
from zoneinfo import ZoneInfo

import requests

from flight_route import _km
import slack

AIRPORTS = Path(__file__).with_name("airports.csv")   # OurAirports, public domain
ZONE = ZoneInfo("America/New_York")
QUIET = 10 * 60             # seconds without points after which it may have landed
SLOW_KMH = 200              # slower than this across the silence: it was on the ground
TOUCH = 3 * 60              # a shorter stop is the same flight
MIN_FLIGHT = 10 * 60
AIRPORT_KM = 15
AIRPORT_FEET = 5000         # above the field: higher than this the flight's end was not seen
DAYS = 3                    # days read together, for flights over midnight UTC


def watched() -> dict[str, str]:
    """{ICAO hex: name}"""
    found = {}
    for entry in os.getenv("JETS", "").split(","):
        name, _, code = entry.rpartition(":")
        if name.strip() and re.fullmatch(r"[0-9a-fA-F]{6}", code.strip()):
            found[code.strip().lower()] = name.strip()
    return found


def points(trace_file: dict) -> dict:
    """What is kept of an aircraft's day: [time, latitude, longitude, feet or "ground"]."""
    base = float(trace_file.get("timestamp") or 0)
    return {"r": trace_file.get("r"), "desc": trace_file.get("desc") or trace_file.get("t"),
            "points": [[round(base + p[0]), p[1], p[2], p[3]] for p in trace_file.get("trace") or []
                       if isinstance(p, list) and len(p) > 3 and all(isinstance(v, (int, float)) for v in p[:3])]}


def flights(track: list[list]) -> list[list[list]]:
    """The points of each flight. A silence at cruise speed, over an ocean say, does not end one."""
    found: list[list[list]] = []
    last, on_ground = None, False
    for point in track:
        if point[3] == "ground":
            on_ground = True
            continue
        landed = last is None
        if last is not None:
            seconds = point[0] - last[0]
            landed = (on_ground and seconds > TOUCH) or (
                seconds > QUIET and _km(*last[1:3], *point[1:3]) / seconds * 3600 < SLOW_KMH)
        if landed:
            found.append([])
        found[-1].append(point)
        last, on_ground = point, False
    return [flight for flight in found if flight[-1][0] - flight[0][0] >= MIN_FLIGHT]


def airport(point: list, ceiling: int = AIRPORT_FEET, reach: float = AIRPORT_KM, strip_reach: float | None = None) -> str | None:
    """The nearest airport to where the flight was first or last seen, or None if that was too high or far.
    `strip_reach`: how close a field without a three-letter code must be."""
    _, lat, lon, feet = point
    best, name = reach, None
    with open(AIRPORTS, encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            a, b = float(row["lat"]), float(row["lon"])
            if abs(a - lat) > 0.2 or abs(b - lon) * cos(radians(lat)) > 0.2:
                continue
            km = _km(lat, lon, a, b)
            if strip_reach is not None and km > strip_reach and not re.fullmatch("[A-Z]{3}", row["code"]):
                continue
            if km < best and (feet is None or feet - float(row["feet"]) < ceiling):
                best, name = km, f"{row['name']} ({row['code']})" + (f", {row['city']}" if row["city"] else "")
    return name


def text(name: str, code: str, aircraft: dict, flight: list[list]) -> str:
    first, last = flight[0], flight[-1]
    start, end = (datetime.fromtimestamp(p[0], ZONE) for p in (first, last))
    minutes = round((last[0] - first[0]) / 60)
    km = sum(_km(*a[1:3], *b[1:3]) for a, b in zip(flight, flight[1:]))
    origin, destination = airport(first), airport(last)
    plain = slack._plain
    arrival = f"{end:%H:%M}" if end.date() == start.date() else f"{end:%b %d %H:%M}"
    partial = "" if origin and destination else " _(only the part received)_"
    model = " · ".join(plain(aircraft[k]) for k in ("r", "desc") if aircraft.get(k))
    return "\n".join([
        f"✈️ *Flight finished: {plain(name)}'s jet* (private, not published)",
        f"• *Aircraft:* {model or code.upper()}",
        f"• *From:* {plain(origin or 'departure not seen')}",
        f"• *To:* {plain(destination or 'arrival not seen')}",
        f"• *When:* {start:%b %d, %Y %H:%M} → {arrival}, New York time",
        f"• *Duration:* {minutes // 60} h {minutes % 60:02d} min, " + f"{km:,.0f} km" + partial,
        f"• *Track:* https://globe.adsb.lol/?icao={code}&amp;showTrace={datetime.fromtimestamp(first[0], timezone.utc):%Y-%m-%d}",
        "_We don't know who was on board._"])


def path(folder: Path, day: date) -> Path:
    return folder / "jets" / f"{day.isoformat()}.json"


def save(found: dict, folder: Path, day: date) -> None:
    file = path(folder, day)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(found))
    for old in file.parent.glob("*.json"):
        if old.stem < (day - timedelta(days=DAYS + 4)).isoformat():
            old.unlink()


def finished(folder: Path, day: date) -> list[tuple[str, dict, list[list]]]:
    """(ICAO hex, aircraft, points) of the flights that ended by the end of `day`. One still in the air
    at midnight UTC waits for the next day's points."""
    midnight = datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp()
    files = [path(folder, day - timedelta(days=back)) for back in reversed(range(DAYS))]
    days = [json.loads(file.read_text()) if file.exists() else {} for file in files]
    result = []
    for code in watched():
        seen = [d[code] for d in days if code in d]
        track = sorted((p for d in seen for p in d["points"]), key=lambda p: p[0])
        for flight in (all_flights := flights(track)):
            open_end = flight is all_flights[-1] and flight[-1][0] >= midnight and airport(flight[-1]) is None
            if not open_end:
                result.append((code, seen[-1], flight))
    return result


def report(folder: Path, day: date, db: sqlite3.Connection, session: requests.Session, preview: bool = False) -> None:
    """Send each finished flight once, oldest first; one that Slack refuses is tried again at the next run."""
    if not path(folder, day).exists() or not (preview or slack.configured()):
        return
    names = watched()
    midnight = datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp()
    for code, aircraft, flight in finished(folder, day):
        row = db.execute("SELECT sent_at FROM sent WHERE icao=? AND code='flight' AND platform='slack-jets'", (code,)).fetchone()
        if flight[-1][0] <= (float(row[0]) if row else midnight - 1):
            continue
        message = text(names[code], code, aircraft, flight)
        if preview:
            print(message + "\n")
        elif slack.send(message, session):
            print(f"Sent a finished flight of {code} to Slack")
            db.execute("INSERT OR REPLACE INTO sent VALUES (?, 'flight', 'slack-jets', ?)", (code, str(flight[-1][0])))
            db.commit()
        else:
            return


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--test", action="store_true", help="send one invented flight to Slack")
    what.add_argument("--date", type=date.fromisoformat, help="print the flights of this UTC day, send nothing")
    args = parser.parse_args()
    import history   # it reads .env
    session = requests.Session()
    if args.test:
        if not slack.configured():
            print("SLACK_WEBHOOK_URL is not in .env")
            return 2
        start = datetime(2026, 1, 1, 15, tzinfo=timezone.utc).timestamp()
        flight = [[start + 60 * n, 37.7213 - 3.7788 * n / 60, -122.2208 + 3.8127 * n / 60, 500 if n in (0, 60) else 35000]
                  for n in range(61)]
        sent = slack.send("🧪 *TEST, invented flight*\n" + text("Test", "000000", {"r": "N000XX"}, flight), session)
        print("Sent: look at the Slack channel" if sent else "Not sent")
        return 0 if sent else 1
    names = watched()
    if not names:
        print("JETS in .env is empty")
        return 2
    urls = history.release_links(args.date, session)
    if not urls:
        print(f"No archive for {args.date}")
        return 1
    found = dict.fromkeys(names)
    history.scan(urls, session, 60, found)
    with tempfile.TemporaryDirectory() as folder:
        save({code: day for code, day in found.items() if day}, Path(folder), args.date)
        done = finished(Path(folder), args.date)
    for code, aircraft, flight in done:
        print(text(names[code], code, aircraft, flight) + "\n")
    for code, name in names.items():
        if code not in {c for c, _, _ in done}:
            print(f"{name} ({code}): no finished flight on {args.date}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
