"""Posts beside the squawks, from the same daily archive: airliners that went back to the airport they had left,
special aircraft at work, and the week's squawks in one card.

history.py finds the first two while it reads the archive and saves them in data/extras/<day>.json.

    python extras.py returns --date 2026-12-29     # makes the videos and shows the texts; publishes nothing
    python extras.py special
    python extras.py weekly
    python extras.py returns --publish-facebook --publish-instagram --publish-x     # at most one a day
"""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sys

import requests
from PIL import Image, ImageDraw

import jets
from flight_route import _km

AIRLINER = re.compile(rb'"t"\s*:\s*"(A3\d\w|A2\dN|A1\dN|B7\w\w|B3\wM|BCS\d|E1[79]\w|E75\w|E29\d|CRJ\w|MD\d\d|AT[47]\d|DH8\w)"')
CALLSIGN = re.compile(r"[A-Z]{3}\d[A-Z0-9]*")
RETURN_MINUTES = (20, 240)
RETURN_FEET, RETURN_KM = 6000, 40   # it really left: this high and this far
MAX_SILENCE = 5 * 60                # a longer one may hide a landing somewhere else

# Registrations checked one by one: the "NA" ending alone also belongs to private and police aircraft.
SPECIAL = {
    "N42RF": "NOAA Hurricane Hunter", "N43RF": "NOAA Hurricane Hunter", "N49RF": "NOAA Hurricane Hunter jet",
    "N941NA": "NASA Super Guppy", "N926NA": "NASA WB-57 high-altitude research jet",
    "N927NA": "NASA WB-57 high-altitude research jet", "N928NA": "NASA WB-57 high-altitude research jet",
    "N806NA": "NASA ER-2 high-altitude research jet", "N809NA": "NASA ER-2 high-altitude research jet",
    "N612AX": "DC-10 firefighting tanker", "N522AX": "DC-10 firefighting tanker", "N17085": "DC-10 firefighting tanker",
}
SPECIAL_TYPES = {"BLCF": "Boeing Dreamlifter", "A3ST": "Airbus Beluga", "A337": "Airbus BelugaXL"}
NASA_T38 = "NASA T-38 astronaut training jet"
SPECIAL_RE = re.compile(rb'"r"\s*:\s*"(' + "|".join(SPECIAL).encode() + rb')"|"t"\s*:\s*"(BLCF|A3ST|A337|T38)"')
HEAD = 600                          # the aircraft's details are at the start of its file


def wanted(raw: bytes) -> bool:
    """Whether a trace is worth parsing; it is asked for every aircraft in the world."""
    return bool(AIRLINER.search(raw, 0, HEAD) or SPECIAL_RE.search(raw, 0, HEAD))


def special_name(trace_file: dict) -> str | None:
    registration, kind = str(trace_file.get("r") or ""), str(trace_file.get("t") or "")
    if kind == "T38":
        return NASA_T38 if re.fullmatch(r"N9\d\dNA", registration) else None
    return SPECIAL.get(registration) or SPECIAL_TYPES.get(kind)


def find(trace_file: dict) -> list[dict]:
    """The day's stories in one aircraft's trace."""
    special = special_name(trace_file)
    track = jets.points(trace_file)["points"]
    # Cheap test first: most airliners never end a flight where it began.
    found = []
    for flight in jets.flights(track):
        first, last = flight[0], flight[-1]
        minutes = (last[0] - first[0]) / 60
        same_place = _km(*first[1:3], *last[1:3]) < 20
        if not special and not (same_place and RETURN_MINUTES[0] <= minutes <= RETURN_MINUTES[1]):
            continue
        origin, destination = jets.airport(first, 3000, 12, 0), jets.airport(last, 3000, 12, 0)
        top = max((p[3] for p in flight if isinstance(p[3], (int, float))), default=0)
        far = max(flight, key=lambda p: _km(*first[1:3], *p[1:3]))
        silence = max(b[0] - a[0] for a, b in zip(flight, flight[1:]))
        away = _km(*first[1:3], *far[1:3])
        if special:
            if not origin or not destination:
                continue
        elif not (origin and origin == destination and top >= RETURN_FEET and away >= RETURN_KM
                  and silence <= MAX_SILENCE and trace_file.get("r")):
            continue
        callsign = _callsign(trace_file, first[0], last[0])
        if not special and not CALLSIGN.fullmatch(callsign or ""):
            continue
        step = max(1, len(flight) // 400)
        path = flight[::step] + ([last] if (len(flight) - 1) % step else [])
        found.append({
            "kind": "special" if special else "return", "name": special, "hex": str(trace_file.get("icao", "")).lower(),
            "r": trace_file.get("r"), "t": trace_file.get("t"), "desc": trace_file.get("desc"), "flight": callsign,
            "start": first[0], "end": last[0], "from": origin, "to": destination, "top": top,
            "turned": far[0], "away": round(away), "lat": far[1], "lon": far[2],
            "path": [p[1:3] for p in path], "path_times": [p[0] for p in path]})
    return found


def _callsign(trace_file: dict, start: float, end: float) -> str | None:
    """The one callsign used in flight; None if it changed."""
    base, seen = float(trace_file.get("timestamp") or 0), set()
    for point in trace_file.get("trace") or []:
        if start <= base + point[0] <= end and len(point) > 8 and isinstance(point[8], dict) and point[8].get("flight"):
            seen.add(point[8]["flight"].strip())
    return seen.pop() if len(seen) == 1 else None


def path(folder: Path, day: date) -> Path:
    return folder / "extras" / f"{day.isoformat()}.json"


def save(stories: list[dict], folder: Path, day: date) -> None:
    file = path(folder, day)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(stories))
    for old in file.parent.glob("*.json"):
        if old.stem[:10] < (day - timedelta(days=10)).isoformat():
            old.unlink()


# ---------------------------------------------------------------- choosing

def pick_return(stories: list[dict], routes: Path, session: requests.Session) -> dict | None:
    """The one that went farthest among those whose scheduled route starts at that airport and ends elsewhere:
    this leaves out test, training and charter flights, which have no such route. The posts never name the
    scheduled destination: the database is often out of date (a flight seen going to Kansas City had Fort Dodge)."""
    from flight_route import flight_route
    for story in sorted((s for s in stories if s["kind"] == "return"), key=lambda s: -s["away"]):
        if story["flight"].startswith(("AIB", "BOE")):
            continue
        route = flight_route(story["flight"], *story["path"][0], routes, session)
        if route and route["origin"]["iata_code"] == code(story["from"]) != route["destination"]["iata_code"]:
            return {**story, "route": route}
    return None


def pick_special(stories: list[dict], recent: set[str]) -> dict | None:
    """The longest flight of an aircraft that had no post in the last week."""
    found = [s for s in stories if s["kind"] == "special" and s["name"] not in recent]
    return max(found, key=lambda s: s["end"] - s["start"], default=None)


# ---------------------------------------------------------------- words

RETURN_NOTE = "Observed flight path. The reason is not known."
SPECIAL_NOTE = "Observed flight path. The mission is not known."
BLUE, GREEN = "#5BB8FF", "#3DF5A0"


def code(airport: str) -> str:
    return re.search(r"\((\w{3})\)", airport).group(1)


def duration(seconds: float, spoken: bool = False) -> str:
    hours, minutes = divmod(max(1, round(seconds / 60)), 60)
    words = [f"{hours} {('hour' if hours == 1 else 'hours') if spoken else 'h'}"] * bool(hours)
    words += [f"{minutes} {('minute' if minutes == 1 else 'minutes') if spoken else 'min'}"] * bool(minutes)
    return " ".join(words)


def short(airport: str) -> str:
    """Denver International Airport (DEN), Denver -> Denver International Airport (DEN)"""
    return airport[:airport.index(")") + 1]


def words(story: dict, aircraft: dict) -> dict:
    """What the post says: on the video, in the narration, and under it."""
    import squawk
    import voice
    took, day = duration(story["end"] - story["start"]), datetime.fromtimestamp(story["start"], timezone.utc)
    model, airline = aircraft.get("_model_name") or story["t"], aircraft.get("_airline")
    place = (aircraft.get("_place") or {}).get("en")
    flight = story["flight"] or story["r"]
    tags = f"#SquawkRadar #Aviation{squawk.aircraft_hashtags(story)}"
    plain = lambda airport: re.sub(r" \(\w+\).*", "", airport)
    if story["kind"] == "return":
        title, note, color = "BACK WHERE IT STARTED", RETURN_NOTE, BLUE
        what = f"Left {short(story['from'])} and landed back there {took} later."
        facts = [("Farthest point", f"{story['away']:,} km away" + (f", near {place}" if place else ""))]
        brief = [f"🔄 {code(story['from'])} → {code(story['from'])} after {took}",
                 f"📍 Turned back about {story['away']:,} km away"]
        line = f"Left {code(story['from'])}, landed back there {took} later"
        spoken = (f"{voice.spell(flight)}. {airline or ''}. It left {plain(story['from'])}, flew {story['away']} kilometers, "
                  f"and landed back there {duration(story['end'] - story['start'], True)} later. The reason is not known.")
        stats = [("AIR TIME", took), ("FARTHEST", f"{story['away']:,} km"), ("MAX ALTITUDE", f"{story['top']:,} ft")]
        pill = "RETURNED"
    else:
        title, note, color = story["name"].upper(), SPECIAL_NOTE, GREEN
        same = story["from"] == story["to"]
        what = (f"{took} in the air, from {short(story['from'])}"
                + (" and back." if same else f" to {short(story['to'])}."))
        facts = [("Highest altitude", f"{story['top']:,} ft")]
        brief = [f"🧭 {code(story['from'])} → {code(story['to'])} · {took}", f"⬆️ Up to {story['top']:,} ft"]
        line = f"From {code(story['from'])} and back, {took}" if same else f"{code(story['from'])} to {code(story['to'])}, {took}"
        spoken = (f"{re.sub('NASA', 'Nasa', re.sub('NOAA', 'Noah', story['name']))}. {plain(story['from'])}"
                  f"{', and back' if same else ' to ' + plain(story['to'])}. {duration(story['end'] - story['start'], True)} in the air, "
                  f"up to {story['top']} feet. The mission is not known.")
        stats = [("AIR TIME", took), ("MAX ALTITUDE", f"{story['top']:,} ft")]
        pill = "SPECIAL"
    caption = "\n".join([f"✈️ {title}", f"{flight} · {day:%d %b %Y}", what, note, "",
                         *[f"{label}: {value}" for label, value in facts],
                         *[f"{label}: {value}" for label, value in (("Operator", airline), ("Aircraft", model),
                                                                   ("Registration", story["r"])) if value],
                         "Data: adsb.lol (ODbL)", "", f"{tags} #ADSB"])
    for who in ((flight, airline, model), (flight, model), (flight,)):
        x_text = "\n\n".join([f"✈️ {title}", "\n".join([" · ".join(w for w in who if w), *brief, f"🕒 {day:%d %b %Y}"]), note, tags])
        if squawk.x_length(x_text) <= 280:
            break
    else:
        raise ValueError("X post exceeds 280 characters")
    return {"caption": caption, "x": x_text, "script": re.sub(r"\. \.", ".", spoken),
            "style": {"title": title, "color": color, "pill": pill, "note": note, "line": line, "stats": stats}}


def make_video(story: dict, folder: Path, session: requests.Session) -> tuple[Path, str, str, dict]:
    """(file, caption, X text, options for Instagram). Made once: a refused post is tried again with the same."""
    import reel
    import voice
    from flight_route import airline_name
    from geo_place import place_name
    from photo_commons import model_name
    output = folder / "reels" / "extras" / f"{story['kind']}-{int(story['start'])}-{story['hex']}.mp4"
    made = output.with_suffix(".json")
    if output.is_file() and made.is_file():
        return output, *json.loads(made.read_text())
    aircraft = {**{k: story[k] for k in ("hex", "r", "t", "flight", "lat", "lon")}, "track": None,
                "_airline": (story.get("route") or {}).get("airline") or airline_name(story["flight"], folder / "airline-cache.json", session),
                "_model_name": model_name(story["t"], story["desc"]),
                "_place": place_name(story["lat"], story["lon"], folder / "geocode-cache.json", session)}
    if story["kind"] == "special":
        aircraft["_airline"] = None      # its name is already the title
    text = words(story, aircraft)
    # The coloured part of the path: the way back, or the whole flight.
    event = {"hex": story["hex"], "code": "", "start": story["turned"] if story["kind"] == "return" else story["start"],
             "end": story["end"], "lat": story["lat"], "lon": story["lon"], "path": story["path"],
             "path_times": story["path_times"], "style": text["style"], "script": text["script"]}
    narrated = voice.available()
    reel.render_reel(aircraft, event, output, folder / "tile-cache", session, narrated)
    options = {"synthetic": narrated}
    made.write_text(json.dumps([text["caption"], text["x"], options]))
    return output, text["caption"], text["x"], options


# ---------------------------------------------------------------- the week

def week_end(today: date) -> date:
    """The last Friday whose archive is certainly out: on Sundays, two days before."""
    day = today - timedelta(days=2)
    return day - timedelta(days=(day.weekday() - 4) % 7)


def week_events(folder: Path, last: date) -> tuple[list[dict], list[date]]:
    """The week's squawks held long enough to be published, and the days that are missing."""
    import squawk
    events, missing = [], []
    for back in reversed(range(7)):
        day = last - timedelta(days=back)
        file = folder / "history" / f"{day.isoformat()}.json"
        if not file.exists():
            missing.append(day)
            continue
        events += [e for e in json.loads(file.read_text())
                   if e["code"] in squawk.CODES and not e["hex"].startswith("0000")
                   and e["end"] - e["start"] >= squawk.MIN_MINUTES * 60]
    return events, missing


def weekly(events: list[dict], last: date, folder: Path, session: requests.Session) -> tuple[Path, str, str, dict]:
    from map_image import (CODE_STYLE, HEIGHT, MUTED, NAVY, RADAR, TEXT, WIDTH, ascii_text, bold, fit, medium, mono,
                           street_map, world_xy)
    from photo_commons import model_name
    from reel import night
    first = last - timedelta(days=6)
    dates = f"{first:%d %b} - {last:%d %b %Y}"
    counts = {code: sum(e["code"] == code for e in events) for code in ("7700", "7600", "7500")}
    # A 7500 is only counted, never named: most are typing mistakes, and each is reviewed before it is published.
    named = [e for e in events if e["code"] != "7500"]
    longest = max(named, key=lambda e: e["end"] - e["start"])
    who = (longest.get("flight") or longest.get("r") or longest["hex"]).strip().upper()
    model = model_name(longest.get("t"), longest.get("desc")) or longest.get("t") or ""
    held = duration(longest["end"] - longest["start"])
    # Days read by an older version do not say where the flights ended.
    landed = sum(bool(e["ending"]) for e in named) if all("ending" in e for e in named) else 0

    card = Image.new("RGB", (WIDTH, HEIGHT), NAVY)
    top, height, zoom = 230, 600, 2
    left, up = world_xy(0, 0, zoom)[0] - WIDTH / 2, world_xy(28, 0, zoom)[1] - height / 2
    card.paste(night(street_map(left, up, zoom, WIDTH, height, session, folder / "tile-cache")), (0, top))
    draw = ImageDraw.Draw(card)
    for e in sorted(events, key=lambda e: e["code"]):
        x, y = world_xy(e["lat"], e["lon"], zoom)
        x, y = x - left, y - up + top
        if top + 12 < y < top + height - 12:
            draw.ellipse((x - 11, y - 11, x + 11, y + 11), fill=CODE_STYLE[e["code"]][1], outline=TEXT, width=2)
    draw.ellipse((48, 44, 68, 64), outline=RADAR, width=3)
    draw.ellipse((54, 50, 62, 58), fill=RADAR)
    draw.text((80, 38), "SQUAWK RADAR", fill=RADAR, font=mono(24))
    draw.text((48, 82), "THE WEEK IN SQUAWKS", fill=TEXT, font=bold(64))
    draw.text((48, 164), dates, fill=MUTED, font=medium(34))
    draw.text((WIDTH - 16, top + height - 26), "© OpenStreetMap contributors  ·  Data: adsb.lol (ODbL)", fill=TEXT,
              font=medium(17), anchor="ra", stroke_width=2, stroke_fill=NAVY)
    for x, code_ in ((48, "7700"), (400, "7600"), (752, "7500")):
        name, color = CODE_STYLE[code_]
        draw.text((x, 850), str(counts[code_]), fill=color, font=bold(120))
        draw.text((x, 990), f"SQUAWK {code_}", fill=TEXT, font=mono(28))
        draw.text((x, 1028), {"7700": "General emergency", "7600": "Radio failure",
                               "7500": "Hijack code, unverified"}[code_], fill=MUTED, font=medium(26))
    draw.text((48, 1096), "LONGEST", fill=MUTED, font=mono(22))
    text, f = fit(draw, ascii_text("  ·  ".join(w for w in (who, model, held) if w)), bold, 40, WIDTH - 96, 24)
    draw.text((48, 1126), text, fill=CODE_STYLE[longest["code"]][1], font=f)
    if landed:
        draw.text((48, 1200), f"{landed} of these {len(named)} 7700 and 7600 were then seen landing at an airport", fill=TEXT, font=medium(30))
    note = "Codes held at least 5 minutes. Signals only, incidents unconfirmed."
    draw.text((48, HEIGHT - 60), note, fill=TEXT, font=medium(26))
    output = folder / "maps" / "weekly" / f"{last.isoformat()}.png"
    output.parent.mkdir(parents=True, exist_ok=True)
    card.save(output)

    lines = [f"🚨 7700 general emergency: {counts['7700']}", f"📻 7600 radio failure: {counts['7600']}",
             f"⚠️ 7500 hijack code: {counts['7500']}" + (" (unverified, often a mistake)" if counts["7500"] else ""),
             f"⏱️ Longest: {who}, {held}"] + [f"🛬 Seen landing: {landed} of {len(named)}"] * bool(landed)
    body = [f"📊 THE WEEK IN SQUAWKS\n{dates}", "\n".join(lines)]
    return (output, "\n\n".join([*body, note, "Data: adsb.lol (ODbL)", "#SquawkRadar #Squawk7700 #Squawk7600 #Squawk7500 #Aviation #ADSB"]),
            "\n\n".join([*body, "Signals only, incidents unconfirmed.", "#SquawkRadar #Squawk7700 #Squawk7600 #Squawk7500"]), {})


# ---------------------------------------------------------------- command line

def main() -> int:
    import squawk   # it reads .env
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=("returns", "special", "weekly"))
    parser.add_argument("--date", type=date.fromisoformat, help="UTC day; for weekly, the last of the seven")
    parser.add_argument("--publish-facebook", action="store_true")
    parser.add_argument("--publish-instagram", action="store_true")
    parser.add_argument("--publish-x", action="store_true")
    parser.add_argument("--database", type=Path, default=Path("data/sent.sqlite3"))
    args = parser.parse_args()
    folder, session = args.database.parent, requests.Session()
    platforms = [p for p in ("facebook", "instagram", "x") if getattr(args, f"publish_{p}")]
    for platform in platforms:
        if not squawk.configured(platform):
            print(f"Missing {platform} credentials", file=sys.stderr)
            return 2
    today = datetime.now(timezone.utc).date()
    day = args.date or (week_end(today) if args.what == "weekly" else today - timedelta(days=1))
    with closing(squawk.open_log(args.database)) as db:
        sent = {row[0] for row in db.execute("SELECT platform FROM sent WHERE icao=? AND code=?", (day.isoformat(), args.what))}
        todo = [p for p in platforms if p not in sent]
        if platforms and not todo:
            return 0
        if args.what == "weekly":
            events, missing = week_events(folder, day)
            if missing:
                print(f"Days not read yet: {', '.join(map(str, missing))}")
            if all(e["code"] == "7500" for e in events) or (missing and platforms):
                return 0
            post = weekly(events, day, folder, session)
        else:
            file = path(folder, day)
            if not file.exists():
                print(f"The archive of {day} was not read yet")
                return 0
            stories = json.loads(file.read_text())
            if args.what == "returns":
                story = pick_return(stories, folder / "route-cache.json", session)
            else:
                recent = {row[0] for row in db.execute("SELECT icao FROM sent WHERE code='special-name' AND sent_at > ? AND sent_at < ?",
                                                       ((day - timedelta(days=7)).isoformat(), day.isoformat()))}
                story = pick_special(stories, recent)
            if not story:
                print(f"Nothing for {args.what} on {day}")
                return 0
            post = make_video(story, folder, session)
        media, caption, x_text, options = post
        if not platforms:
            print(f"Not published. {media}\n\n{caption}\n\nOn X:\n{x_text}")
            return 0
        failed = False
        for platform in todo:
            try:
                print(f"Published {args.what} of {day} to {platform}: "
                      f"{squawk.publish(platform, media, caption, x_text, session, options)}")
            except Exception as exc:   # the other platforms go on
                failed = True
                print(f"Publishing {args.what} to {platform} failed: {squawk.redact(exc)}", file=sys.stderr)
                continue
            db.execute("INSERT OR REPLACE INTO sent VALUES (?, ?, ?, ?)", (day.isoformat(), args.what, platform, day.isoformat()))
            if args.what == "special":
                db.execute("INSERT OR REPLACE INTO sent VALUES (?, 'special-name', ?, ?)", (story["name"], platform, day.isoformat()))
            db.commit()
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
