"""Find and publish yesterday's emergency squawks from adsb.lol's daily open-data archive.

adsb.lol uploads one archive per day to GitHub (adsblol/globe_history_<year>), licensed
ODbL. It holds one trace file per aircraft; every few points a trace carries the
aircraft's details, including its squawk. This script streams the archive (about
3-4 GB, never written to disk), keeps only the aircraft that squawked 7500, 7600 or
7700, and saves those events to data/history/<date>.json. Publishing then reads that
file, so a failed post never needs another download.

Usage:
    python history.py                       # scan yesterday (UTC) and preview events
    python history.py --date 2026-12-20     # a specific day
    python history.py --publish-facebook --publish-instagram
    python history.py --map-preview         # also render the cards to data/maps/history/
    python history.py --reel-preview        # also render short vertical videos (needs ffmpeg)
"""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import gzip
import json
from pathlib import Path
import re
import sqlite3
import sys
import tarfile
import time

import requests

import extras
import jets
import slack
import squawk
import voice

USER_AGENT = "SquawkRadar/0.3 (https://github.com/micheleberardi/ads-exchange-squawk)"
CODES = set(squawk.CODES)
GROUND_TYPES = squawk.GROUND_TYPES
SQUAWK_RE = re.compile(rb'"squawk"\s*:\s*"(7500|7600|7700)"')
EPISODE_GAP = 30 * 60      # seconds without the code that end an episode
PATH_MARGIN = 45 * 60      # flight path kept before and after the episode
MAX_PATH_POINTS = 400
LANDING_GAP = 15 * 60      # seconds between the last point in the air and the first on the ground
LONGEST_FLIGHT = 12 * 3600 # after the code; a longer one is several aircraft sharing an address
LOW_FEET = 1500            # above the field: lower than this at an airport, it landed there
MIN_REEL_KM = 10           # a reel needs a flight to show; parked aircraft get no video


# ---------------------------------------------------------------- download

def release_links(day: date, session: requests.Session) -> list[str]:
    """Download links (split tar parts) of the preferred release for `day`."""
    tag = f"v{day:%Y.%m.%d}-"
    base = f"https://raw.githubusercontent.com/adsblol/globe_history_{day.year}/main/PREFERRED_RELEASES.txt"
    try:
        response = session.get(base, headers={"User-Agent": USER_AGENT}, timeout=30)
        response.raise_for_status()
        for line in response.text.splitlines():
            if tag in line and "mlatonly" not in line:
                return [link.strip() for link in line.split(",") if link.strip()]
    except requests.RequestException as exc:
        print(f"Could not read the release list: {exc}", file=sys.stderr)
    # Fallback: the prod release, if it exists yet.
    name = f"v{day:%Y.%m.%d}-planes-readsb-prod-0"
    root = f"https://github.com/adsblol/globe_history_{day.year}/releases/download/{name}/{name}.tar"
    links = []
    for suffix in ("aa", "ab", "ac"):
        url = f"{root}.{suffix}"
        head = session.head(url, allow_redirects=True, timeout=30, headers={"User-Agent": USER_AGENT})
        if head.status_code != 200:
            break
        links.append(url)
    return links


class ConcatStream:
    """File-like object that reads several HTTP downloads one after another."""

    def __init__(self, urls: list[str], session: requests.Session):
        self.urls, self.session = list(urls), session
        self.chunks = None
        self.buffer = b""
        self.done_bytes = 0
        self.last_report = time.monotonic()

    def _next_chunks(self):
        if not self.urls:
            return None
        url = self.urls.pop(0)
        response = self.session.get(url, stream=True, timeout=60, headers={"User-Agent": USER_AGENT})
        response.raise_for_status()
        print(f"Downloading {url.rsplit('/', 1)[-1]} "
              f"({int(response.headers.get('content-length', 0)) / 1e9:.1f} GB)", file=sys.stderr)
        return response.iter_content(chunk_size=1 << 20)

    def read(self, size: int = -1) -> bytes:
        while size < 0 or len(self.buffer) < size:
            if self.chunks is None:
                self.chunks = self._next_chunks()
                if self.chunks is None:
                    break
            try:
                chunk = next(self.chunks)
            except StopIteration:
                self.chunks = None
                continue
            self.buffer += chunk
            self.done_bytes += len(chunk)
            if time.monotonic() - self.last_report > 60:
                print(f"  ... {self.done_bytes / 1e9:.1f} GB read", file=sys.stderr)
                self.last_report = time.monotonic()
        if size < 0:
            data, self.buffer = self.buffer, b""
        else:
            data, self.buffer = self.buffer[:size], self.buffer[size:]
        return data


# ---------------------------------------------------------------- parsing

def landing(track: list[list], start: float, end: float) -> dict | None:
    """Where the flight that carried the code landed; None unless it was seen on or close to the ground at an
    airport after the code came on. `back`: it is the airport it had left."""
    flight = next((f for f in jets.flights(track) if f[0][0] <= start <= f[-1][0]), None)
    if not flight:
        return None
    last = flight[-1]
    after = next((p for p in track if p[0] > last[0]), None)
    down = after if after and after[3] == "ground" and after[0] - last[0] <= LANDING_GAP else None
    # A point on the ground is worth more than the last one in the air, which may be over another field.
    name = (jets.airport([*down[:3], None], reach=6, strip_reach=2) if down
            else jets.airport(last, LOW_FEET, reach=10, strip_reach=2))
    if not name or (down or last)[0] - start > LONGEST_FLIGHT:
        return None
    return {"at": (down or last)[0], "airport": name, "back": name == jets.airport(flight[0])}


def ending_text(event: dict) -> str | None:
    """Returned to Cleveland Hopkins International Airport (CLE), 24 min after the code appeared"""
    ending = event.get("ending")
    if not ending:
        return None
    minutes = max(1, round((ending["at"] - event["start"]) / 60))
    took = f"{minutes} min" if minutes < 60 else f"{minutes // 60} h {minutes % 60:02d} min"
    name = ending["airport"].split("), ")[0].rstrip(")") + ")"
    return f"{'Returned to' if ending['back'] else 'Landed at'} {name}, {took} after the code appeared"


def episodes(trace_file: dict, min_seconds: int) -> list[dict]:
    """Emergency-squawk episodes in one aircraft's daily trace."""
    base = float(trace_file.get("timestamp") or 0)
    points = trace_file.get("trace") or []
    found, current = [], None
    squawk_now, flight_now = None, None
    for point in points:
        if not isinstance(point, list) or len(point) < 8:
            continue
        details = point[8] if len(point) > 8 and isinstance(point[8], dict) else None
        if details:
            squawk_now = str(details.get("squawk") or squawk_now or "") or None
            flight_now = (details.get("flight") or flight_now or "").strip() or flight_now
        t = base + float(point[0])
        if squawk_now in CODES:
            if current and (current["code"] != squawk_now or t - current["end"] > EPISODE_GAP):
                found.append(current)
                current = None
            if current is None:
                current = {"code": squawk_now, "start": t, "end": t, "flight": flight_now,
                           "first": point, "ground_only": True}
            current["end"] = t
            if point[3] != "ground" or (isinstance(point[4], (int, float)) and point[4] > 30):
                current["ground_only"] = False
        elif current and t - current["end"] > EPISODE_GAP:
            found.append(current)
            current = None
    if current:
        found.append(current)
    result = []
    flown = jets.points(trace_file)["points"] if found else []
    for ep in found:
        if ep["ground_only"] or ep["end"] - ep["start"] < min_seconds:
            continue
        first, ending = ep["first"], landing(flown, ep["start"], ep["end"])
        until = max(ep["end"] + PATH_MARGIN, ending["at"] if ending else 0)
        path = [(p[1], p[2], base + float(p[0])) for p in points
                if isinstance(p, list) and len(p) > 2
                and ep["start"] - PATH_MARGIN <= base + float(p[0]) <= until
                and isinstance(p[1], (int, float)) and isinstance(p[2], (int, float))]
        step = max(1, len(path) // MAX_PATH_POINTS)
        path = path[::step] + ([path[-1]] if path and len(path) % step else [])
        result.append({
            "hex": str(trace_file.get("icao", "")).lower(),
            "r": trace_file.get("r"), "t": trace_file.get("t"), "desc": trace_file.get("desc"),
            "flight": ep["flight"], "code": ep["code"],
            "start": ep["start"], "end": ep["end"],
            "lat": first[1], "lon": first[2],
            "alt_baro": first[3], "gs": first[4], "track": first[5],
            "ending": ending,
            "path": [(lat, lon) for lat, lon, _ in path],
            "path_times": [round(t) for _, _, t in path],  # the reel uses them to show when the code was on
        })
    return result


def scan(urls: list[str], session: requests.Session, min_seconds: int, watched: dict | None = None,
         stories: list | None = None) -> list[dict]:
    """The day's episodes. `watched` ({ICAO hex: None}) gets the points of those aircraft, `stories` what
    extras.py publishes."""
    events, files, hits = [], 0, 0
    with tarfile.open(fileobj=ConcatStream(urls, session), mode="r|") as archive:
        for member in archive:
            if not member.isfile() or "trace_full" not in member.name:
                continue
            handle = archive.extractfile(member)
            if handle is None:
                continue
            raw = handle.read()
            files += 1
            if raw[:2] == b"\x1f\x8b":
                try:
                    raw = gzip.decompress(raw)
                except OSError:
                    continue
            code = member.name.rsplit("_", 1)[-1].split(".")[0].lower()
            if watched is not None and code in watched:
                try:
                    watched[code] = jets.points(json.loads(raw))
                except ValueError:
                    pass
            if stories is not None and extras.wanted(raw):
                try:
                    stories += extras.find(json.loads(raw))
                except (ValueError, TypeError, IndexError):
                    pass
            if not SQUAWK_RE.search(raw):
                continue  # most traces: no emergency code, skip without parsing
            try:
                trace_file = json.loads(raw)
            except ValueError:
                continue
            if str(trace_file.get("t") or "").upper() in GROUND_TYPES:
                continue
            found = episodes(trace_file, min_seconds)
            hits += bool(found)
            events.extend(found)
    print(f"Scanned {files:,} aircraft traces; {hits} with emergency squawks", file=sys.stderr)
    return sorted(events, key=lambda e: e["start"])


# ---------------------------------------------------------------- publishing

def already_sent(db: sqlite3.Connection, event: dict, platform: str) -> bool:
    """True if this aircraft/code went out on `platform` around this time (live or history)."""
    rows = db.execute("SELECT sent_at FROM sent WHERE icao=? AND code=? AND platform=?",
                      (event["hex"], event["code"], platform)).fetchall()
    for (sent_at,) in rows:
        try:
            when = datetime.fromisoformat(sent_at).timestamp()
        except ValueError:
            continue
        if event["start"] - 12 * 3600 <= when <= event["end"] + 12 * 3600:
            return True
    return False


def as_aircraft(event: dict, data_dir: Path, session: requests.Session) -> dict:
    from flight_route import airline_name, flight_route
    from geo_place import place_name
    from photo_commons import model_name, model_photo
    aircraft = {k: event.get(k) for k in ("hex", "r", "t", "flight", "lat", "lon", "alt_baro", "gs", "track")}
    aircraft["_duration_min"] = max(1, round((event["end"] - event["start"]) / 60))
    aircraft["_place"] = place_name(event["lat"], event["lon"], data_dir / "geocode-cache.json", session)
    aircraft["_route"] = flight_route(event.get("flight"), event["lat"], event["lon"],
                                      data_dir / "route-cache.json", session)
    aircraft["_airline"] = airline_name(event.get("flight"), data_dir / "airline-cache.json", session)
    aircraft["_model_name"] = model_name(event.get("t"), event.get("desc"))
    try:
        aircraft["_photo"] = model_photo(event.get("t"), data_dir / "photo-cache", session)
    except (requests.RequestException, ValueError):
        aircraft["_photo"] = None
    aircraft["_ending"] = ending_text(event)
    aircraft["_data_source"] = "adsb.lol open data (ODbL)"
    return aircraft


def render(aircraft: dict, event: dict, data_dir: Path, session: requests.Session) -> Path:
    from map_image import render_map
    when = datetime.fromtimestamp(event["start"], timezone.utc)
    out = data_dir / "maps" / "history" / f"{when:%Y%m%d-%H%M}-{event['hex']}-{event['code']}.png"
    return render_map(aircraft, event["code"], when, out, data_dir / "tile-cache", session,
                      trace=[tuple(p) for p in event.get("path") or []])


def km_flown(event: dict) -> float:
    from flight_route import _km
    path = event.get("path") or []
    return sum(_km(*a, *b) for a, b in zip(path, path[1:]))


def reel_path(event: dict, data_dir: Path) -> Path:
    when = datetime.fromtimestamp(event["start"], timezone.utc)
    return data_dir / "reels" / f"{when:%Y%m%d-%H%M}-{event['hex']}-{event['code']}.mp4"


def reel_caption(aircraft: dict, event: dict, follow_up: bool = False) -> str:
    """The usual caption, without the photo credit: reels show no photo. What the video is made with
    (3D illustration, synthetic voice, the model's licence) is written on the video itself."""
    when = datetime.fromtimestamp(event["start"], timezone.utc)
    return squawk.facebook_message({**aircraft, "_photo": None}, event["code"], when, follow_up)


def make_reel(aircraft: dict, event: dict, data_dir: Path, session: requests.Session, narrated: bool,
              in_3d: bool, output: Path | None = None, follow_up: bool = False) -> tuple[Path, str, dict]:
    """The video, its caption, and the options for publishing it on Instagram."""
    import reel
    import reel3d
    output, cache = output or reel_path(event, data_dir), data_dir / "tile-cache"
    message = reel_caption(aircraft, event, follow_up)
    clips = reel3d.scenes(aircraft, event["code"], data_dir / "scene3d") if in_3d else None
    if not clips:
        return reel.render_reel(aircraft, event, output, cache, session, narrated), message, {"synthetic": narrated}
    return (reel3d.render_reel(aircraft, event, clips, output, cache, session, narrated), message,
            {"synthetic": True, "cover_ms": reel3d.COVER_MS})


def posted_live(db: sqlite3.Connection, event: dict, platform: str) -> bool:
    """True if this event's video went out while it was happening. A post from the archive is saved with the
    event's own start, a live one with the time it was posted."""
    start = datetime.fromtimestamp(event["start"], timezone.utc).isoformat()
    row = db.execute("SELECT sent_at FROM sent WHERE icao=? AND code=? AND platform=?",
                     (event["hex"], event["code"], f"{platform}-reel")).fetchone()
    return bool(row) and row[0] != start and already_sent(db, event, f"{platform}-reel")


def review_7500(events: list[dict], day: date, db: sqlite3.Connection, data_dir: Path, session: requests.Session) -> None:
    """Every 7500 of the day goes to the Slack channel once, with how long it lasted and how to publish it."""
    for e in events:
        if e["code"] != "7500" or not slack.configured() or already_sent(db, e, "slack-archive"):
            continue
        try:
            text = slack.archive_text(as_aircraft(e, data_dir, session), e, day.isoformat())
        except (requests.RequestException, ValueError) as exc:
            print(f"7500 of {e['hex']} not sent to Slack: {type(exc).__name__}", file=sys.stderr)
            continue
        if slack.send(text, session):
            print(f"Sent {e['hex']} squawk 7500 to Slack for review")
            db.execute("INSERT OR REPLACE INTO sent VALUES (?, ?, ?, ?)", (e["hex"], e["code"], "slack-archive",
                       datetime.fromtimestamp(e["start"], timezone.utc).isoformat()))
            db.commit()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--date", help="UTC day to process, YYYY-MM-DD (default: yesterday)")
    parser.add_argument("--publish-facebook", action="store_true")
    parser.add_argument("--publish-instagram", action="store_true")
    parser.add_argument("--publish-x", action="store_true")
    parser.add_argument("--map-preview", action="store_true", help="render cards without publishing")
    parser.add_argument("--reel-preview", action="store_true", help="render vertical videos without publishing")
    parser.add_argument("--as-reels", action="store_true",
                        help="with --publish-...: publish vertical videos instead of cards")
    parser.add_argument("--reels-3d", action="store_true",
                        help="reels open with the 3D clips in data/scene3d")
    parser.add_argument("--silent", action="store_true", help="reels without narration")
    parser.add_argument("--dry-run", action="store_true",
                        help="with --publish-...: prepare the posts and show them, publish nothing")
    parser.add_argument("--only", metavar="FLIGHT", help="only this callsign, registration or ICAO hex")
    parser.add_argument("--max-posts", type=int, default=10, help="most events to publish per day")
    parser.add_argument("--per-run", type=int, default=1,
                        help="most events to publish per run (cron hourly spreads them through the day)")
    parser.add_argument("--allow-7500", action="store_true",
                        help="also publish 7500 (hijack) events; by default they are listed for review only")
    parser.add_argument("--min-seconds", type=int, default=60, help="shortest squawk worth keeping")
    parser.add_argument("--min-minutes", type=float, default=squawk.MIN_MINUTES,
                        help="publish only codes held at least this long; not used with --only (default: %(default)s)")
    parser.add_argument("--rescan", action="store_true", help="download again even if already scanned")
    parser.add_argument("--database", type=Path, default=Path("data/sent.sqlite3"))
    args = parser.parse_args()

    day = date.fromisoformat(args.date) if args.date else (datetime.now(timezone.utc) - timedelta(days=1)).date()
    data_dir = args.database.parent
    narrated = not args.silent and voice.available()
    saved = data_dir / "history" / f"{day.isoformat()}.json"
    session = requests.Session()

    if saved.exists() and not args.rescan:
        events = json.loads(saved.read_text())
    else:
        urls = release_links(day, session)
        if not urls:
            print(f"No archive published yet for {day}; try again later.")
            return 0
        watched = dict.fromkeys(jets.watched())
        stories: list[dict] = []
        events = scan(urls, session, args.min_seconds, watched, stories)
        extras.save(stories, data_dir, day)
        if watched:
            jets.save({code: day_points for code, day_points in watched.items() if day_points}, data_dir, day)
        saved.parent.mkdir(parents=True, exist_ok=True)
        saved.write_text(json.dumps(events))

    platforms = (["facebook"] if args.publish_facebook else []) + (["instagram"] if args.publish_instagram else [])
    platforms += ["x"] if args.publish_x else []
    for platform in platforms:
        if not squawk.configured(platform):
            print(f"Missing {platform} credentials", file=sys.stderr)
            return 2

    # A reel is a post of its own: the live card of the same event does not block it.
    keys = {p: f"{p}-reel" if args.as_reels else p for p in platforms}

    # Longest episodes first: they are the least likely to be a mis-set transponder.
    ranked = sorted(events, key=lambda e: e["end"] - e["start"], reverse=True)
    if args.only:
        wanted = args.only.strip().upper()
        ranked = [e for e in ranked if wanted in {str(e.get(k) or "").strip().upper() for k in ("flight", "r", "hex")}]
        if not ranked:
            print(f"{args.only} is not among the events of {day}", file=sys.stderr)
            return 2
    else:
        ranked = [e for e in ranked if e["code"] == "7500" or e["end"] - e["start"] >= args.min_minutes * 60]
    if args.as_reels:
        # Without times a reel cannot show when the code was on; such a scan is from an older version.
        if any(not e.get("path_times") for e in ranked):
            print(f"The saved scan of {day} is too old for reels; --rescan makes a new one", file=sys.stderr)
        ranked = [e for e in ranked if e.get("path_times") and km_flown(e) >= MIN_REEL_KM]
        ranked.sort(key=km_flown, reverse=True)  # the longest flights make the best videos
    print(f"{day}: {len(events)} emergency squawk events")
    for e in events:
        when = datetime.fromtimestamp(e["start"], timezone.utc)
        print(f"  {when:%H:%M} UTC  {e['code']}  {(e.get('flight') or e['hex']).upper():<9} "
              f"{e.get('r') or '?':<8} {e.get('t') or '?':<5} {round((e['end'] - e['start']) / 60):>4} min  "
              f"{e['lat']:.2f},{e['lon']:.2f}")

    if not platforms:
        if args.map_preview or args.reel_preview:
            for e in ranked[:args.max_posts]:
                aircraft = as_aircraft(e, data_dir, session)
                if args.map_preview:
                    print(f"Image: {render(aircraft, e, data_dir, session)}")
                if args.reel_preview:
                    print(f"Reel: {make_reel(aircraft, e, data_dir, session, narrated, args.reels_3d)[0]}")
        return 0

    failed = False
    with closing(squawk.open_log(args.database)) as db:
        if not (args.allow_7500 or args.dry_run or args.only):
            review_7500(events, day, db, data_dir, session)
            try:
                jets.report(data_dir, day, db, session)
            except (OSError, ValueError, KeyError) as exc:   # the posts go out anyway
                print(f"Finished flights not sent to Slack: {type(exc).__name__}", file=sys.stderr)
        # Count this day's events already out, so hourly runs never go past --max-posts in total.
        out = [any(already_sent(db, e, keys[p]) for p in platforms) for e in ranked]
        posted = sum(out)
        # Events not out anywhere first: one that a single platform keeps refusing (X without
        # credit, say) is tried again after them, and never holds the others back.
        ranked = [e for e, sent in zip(ranked, out) if not sent] + [e for e, sent in zip(ranked, out) if sent]
        this_run = 0
        # How an alert posted live ended: a post of its own, first of all and outside --max-posts.
        ended = [e for e in ranked if args.as_reels and e.get("ending") and e["code"] != "7500"
                 and any(posted_live(db, e, p) for p in platforms)]
        # One that a platform keeps refusing goes last, as above.
        again = [any(already_sent(db, e, f"{p}-ending") for p in platforms) for e in ended]
        for e, follow_up in ([(e, True) for e, sent in zip(ended, again) if not sent] + [(e, False) for e in ranked]
                             + [(e, True) for e, sent in zip(ended, again) if sent]):
            keys = {p: f"{p}-ending" if follow_up else f"{p}-reel" if args.as_reels else p for p in platforms}
            todo = [p for p in platforms if not already_sent(db, e, keys[p]) and (not follow_up or posted_live(db, e, p))]
            if not todo:
                continue
            if e["code"] == "7500" and not args.allow_7500:
                print(f"Held for review (7500 is not published automatically): {e['hex']} "
                      f"{e.get('r') or ''} {(e.get('flight') or '').strip()}  - rerun with --allow-7500 to post it")
                continue
            if e["code"] == "7500" and not args.dry_run and slack.too_early(e, datetime.now(timezone.utc)):
                print(f"Not published: {e['hex']} squawked 7500 less than 24 hours ago")
                continue
            if this_run >= args.per_run:
                break
            if posted >= args.max_posts and not follow_up:
                continue
            this_run += 1
            aircraft = as_aircraft(e, data_dir, session)
            when = datetime.fromtimestamp(e["start"], timezone.utc)
            try:
                if args.as_reels:
                    media, message, options = make_reel(aircraft, e, data_dir, session, narrated, args.reels_3d,
                                                        follow_up=follow_up)
                else:
                    media = render(aircraft, e, data_dir, session)
                    message = squawk.facebook_message(aircraft, e["code"], when)
            except Exception as exc:  # keep going with the other events
                print(f"Rendering failed for {e['hex']} {e.get('r') or '?'}: {exc}", file=sys.stderr)
                failed = True
                continue
            x_text = ""
            if "x" in todo:
                x_text = squawk.x_message(aircraft, e["code"], when, follow_up)
            if args.dry_run:
                print(f"\nDRY RUN, not published. {media} -> {', '.join(keys[p] for p in todo)}\n{message}\n"
                      + (f"\nOn X:\n{x_text}\n" if x_text else ""))
                posted += not follow_up
                continue
            for platform in todo:
                try:
                    result = squawk.publish(platform, media, message, x_text, session, options if args.as_reels else {})
                    print(f"Published {e['hex']} {e.get('r') or '?'} {e['code']} to {keys[platform]}: {result}")
                    db.execute("INSERT OR REPLACE INTO sent VALUES (?, ?, ?, ?)",
                               (e["hex"], e["code"], keys[platform], when.isoformat()))
                    db.commit()
                except Exception as exc:  # keep going with the other events
                    failed = True
                    print(f"Publishing {e['hex']} {e.get('r') or '?'} to {platform} failed: {squawk.redact(exc)}", file=sys.stderr)
            posted += not follow_up
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
