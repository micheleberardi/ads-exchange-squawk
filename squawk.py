"""Poll adsb.lol for emergency squawks and publish factual alerts."""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
import os
from pathlib import Path
import socket
import sqlite3
import sys
import time
from urllib.parse import quote

import requests
from dotenv import load_dotenv
import urllib3.util.connection as urllib3_connection

load_dotenv()

CODES = {
    "7500": ("possible unlawful interference", "possibile interferenza illecita"),
    "7600": ("radio communication failure", "guasto alle comunicazioni radio"),
    "7700": ("general emergency", "emergenza generale"),
}
API_BASE = "https://api.adsb.lol"


class RateLimited(Exception):
    def __init__(self, reset_seconds: int):
        super().__init__(f"adsb.lol rate limit reached; resets in {reset_seconds}s")
        self.reset_seconds = reset_seconds


# adsb.lol counts requests per IP: IPv4 and IPv6 each get their own daily quota.
# Use IPv4 first; when it is rate limited, remember until when and use IPv6.
_FAMILIES = {"ipv4": socket.AF_INET, "ipv6": socket.AF_INET6}
_blocked: dict[str, float] = {}  # family name -> unix time when its quota resets
_state_file: Path | None = None


def _load_blocked(path: Path) -> None:
    global _state_file
    _state_file = path
    try:
        saved = json.loads(path.read_text())
    except (OSError, ValueError):
        saved = {}
    now = time.time()
    _blocked.clear()
    _blocked.update({k: float(v) for k, v in saved.items() if k in _FAMILIES and float(v) > now})


def _save_blocked() -> None:
    if _state_file is not None:
        _state_file.parent.mkdir(parents=True, exist_ok=True)
        _state_file.write_text(json.dumps(_blocked))


def _get_with_family(url: str, headers: dict, family: int) -> requests.Response:
    original = urllib3_connection.allowed_gai_family
    urllib3_connection.allowed_gai_family = lambda: family
    try:
        with requests.Session() as fresh:  # fresh pool so the address family really applies
            return fresh.get(url, headers=headers, timeout=20)
    finally:
        urllib3_connection.allowed_gai_family = original


def fetch_aircraft(session: requests.Session, code: str) -> list[dict]:
    headers = {"X-API-Key": os.environ["ADSBLOL_API_KEY"]} if os.getenv("ADSBLOL_API_KEY") else {}
    url = f"{API_BASE}/v2/sqk/{code}"
    response = None
    for name, family in _FAMILIES.items():
        if _blocked.get(name, 0) > time.time():
            continue  # this family's quota is used up; don't waste a request on it
        try:
            response = _get_with_family(url, headers, family)
        except requests.ConnectionError:
            response = None  # e.g. no IPv6 route; try the other family
            continue
        if response.status_code == 429:
            reset = int(response.headers.get("x-ratelimit-reset", "600") or 600)
            _blocked[name] = time.time() + reset
            _save_blocked()
            print(f"adsb.lol: {name} quota used up, switching (resets in {reset // 60} min)", file=sys.stderr)
            response = None
            continue
        break
    if response is None:
        waits = [t - time.time() for t in _blocked.values()]
        raise RateLimited(int(min(waits)) if len(_blocked) == len(_FAMILIES) and waits else 600)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("ac"), list):
        raise ValueError(f"Unexpected ADS-B response for {code}")
    return payload["ac"]


def field(value: object, suffix: str = "") -> str | None:
    if value is None or str(value).strip() == "":
        return None
    return f"{str(value).strip()}{suffix}"


def aircraft_identity(aircraft: dict) -> str:
    return field(aircraft.get("flight")) or field(aircraft.get("r")) or str(aircraft["hex"]).upper()


def flight_url(icao: str, when: datetime | None = None) -> str:
    """Globe link to this aircraft; with `when`, it opens the trace at the alert time."""
    url = f"https://adsb.lol/?icao={quote(icao, safe='')}"
    if when is not None:
        when = when.astimezone(timezone.utc)
        url += f"&showTrace={when:%Y-%m-%d}&trackLabels&timestamp={int(when.timestamp())}"
    return url


def x_message(aircraft: dict, code: str, now: datetime) -> str:
    flight = aircraft_identity(aircraft)[:12]
    meaning = CODES[code][0]
    place = (aircraft.get("_place") or {}).get("en")
    message = (f"✈️ {flight} · Squawk {code}: {meaning}.\n"
               + (f"Near {place}.\n" if place else "")
               + f"ADS-B signal; incident unconfirmed. {now:%Y-%m-%d %H:%M} UTC\n"
               f"{flight_url(str(aircraft['hex']).lower(), now)}")
    if len(message) > 280:
        message = message.replace(f"Near {place}.\n", "") if place else message
    if len(message) > 280:
        raise ValueError("X post exceeds 280 characters")
    return message


def facebook_message(aircraft: dict, code: str, now: datetime) -> str:
    """English caption used for Facebook and Instagram."""
    meaning = CODES[code][0]
    flight = aircraft_identity(aircraft)
    icao = str(aircraft["hex"]).upper()
    raw_altitude = aircraft.get("alt_baro")
    altitude = (f"{raw_altitude:,} ft" if isinstance(raw_altitude, (int, float))
                else field(raw_altitude))
    gs, track = aircraft.get("gs"), aircraft.get("track")
    latitude, longitude = aircraft.get("lat"), aircraft.get("lon")
    position = (f"{latitude:.3f}, {longitude:.3f}"
                if isinstance(latitude, (int, float)) and isinstance(longitude, (int, float)) else None)
    place = (aircraft.get("_place") or {}).get("en")
    lines = [f"✈️ SQUAWK {code} · {meaning.upper()}", f"{flight} · {now:%d %b %Y, %H:%M} UTC", ""]
    route = aircraft.get("_route") or {}
    origin, destination = route.get("origin") or {}, route.get("destination") or {}
    airline = route.get("airline") or aircraft.get("_airline")
    details = [
        ("Area below (approx.)", f"near {place}" if place else None),
        ("Position", position),
        ("Registration", field(aircraft.get("r"))),
        ("Aircraft", aircraft.get("_model_name") or field(aircraft.get("t"))),
        ("Operator", airline),
        ("Altitude", altitude),
        ("Ground speed", f"{gs:.0f} kt" if isinstance(gs, (int, float)) else field(gs)),
        ("Track", f"{track:.0f}°" if isinstance(track, (int, float)) else field(track)),
        ("Code held for", f"{aircraft['_duration_min']} min" if aircraft.get("_duration_min") else None),
        ("ICAO", icao),
    ]
    if origin and destination:
        start = origin.get("iata_code") or origin.get("icao_code") or origin.get("name")
        end = destination.get("iata_code") or destination.get("icao_code") or destination.get("name")
        if start and end:
            details.insert(5, ("Scheduled route (unconfirmed)", f"{start} → {end}"))
    lines += [f"{label}: {value}" for label, value in details if value]
    photo = aircraft.get("_photo") or {}
    if photo.get("source"):
        lines.append(f"Model photo: {photo['artist']} · {photo['license']} · {photo['source']}")
    lines += ["", f"#SquawkRadar #Squawk{code} #Aviation #ADSB"]
    return "\n".join(lines)


def publish_x(message: str, image: Path) -> None:
    import tweepy
    auth = tweepy.OAuth1UserHandler(
        os.environ["X_API_KEY"], os.environ["X_API_SECRET"],
        os.environ["X_ACCESS_TOKEN"], os.environ["X_ACCESS_TOKEN_SECRET"],
    )
    media = tweepy.API(auth).media_upload(filename=str(image))
    client = tweepy.Client(
        consumer_key=os.environ["X_API_KEY"], consumer_secret=os.environ["X_API_SECRET"],
        access_token=os.environ["X_ACCESS_TOKEN"], access_token_secret=os.environ["X_ACCESS_TOKEN_SECRET"],
    )
    client.create_tweet(text=message, media_ids=[media.media_id])


# One Graph API version for every Meta call; override with GRAPH_API_VERSION in .env.
GRAPH = f"https://graph.facebook.com/{os.getenv('GRAPH_API_VERSION', 'v27.0')}"


def meta_check(response: requests.Response) -> None:
    """Like raise_for_status, but keeps Meta's own error message (the reason for a 400)."""
    if response.ok:
        return
    try:
        error = response.json().get("error") or {}
        detail = (f"{error.get('message')} (code {error.get('code')}, "
                  f"subcode {error.get('error_subcode')}) {error.get('error_user_msg') or ''}").strip()
    except ValueError:
        detail = response.text[:300]
    raise requests.HTTPError(f"{response.status_code} from {response.url.split('?')[0]}: {detail}",
                             response=response)


def publish_facebook(message: str, image: Path, session: requests.Session) -> str:
    page_id = os.environ["FACEBOOK_PAGE_ID"]
    token = os.environ["FACEBOOK_PAGE_ACCESS_TOKEN"]
    with image.open("rb") as photo:
        response = session.post(
            f"{GRAPH}/{page_id}/photos",
            data={"message": message, "access_token": token},
            files={"source": (image.name, photo, "image/png")}, timeout=45,
        )
    meta_check(response)
    post_id = response.json().get("post_id")
    if not post_id:
        raise ValueError("Facebook did not return a post ID")
    return post_id


def instagram_image(image: Path) -> Path:
    """Instagram feed posts need a JPEG between 4:5 and 1.91:1; pad the tall card to 4:5."""
    from PIL import Image, ImageOps
    output = image.with_name(image.stem + "-instagram.jpg")
    with Image.open(image) as source:
        ImageOps.pad(source.convert("RGB"), (1080, 1350), color="#101d2e").save(output, quality=90)
    return output


def publish_instagram(message: str, image: Path, session: requests.Session) -> str:
    """Publish via the Instagram Graph API.

    Instagram fetches the image from a public URL, so the JPEG is first uploaded to the
    Facebook Page as an unpublished photo (it does not appear on the Page) and its
    fbcdn URL is handed to Instagram. Requires a Page access token with
    instagram_basic and instagram_content_publish.
    """
    graph = GRAPH
    page_id = os.environ["FACEBOOK_PAGE_ID"]
    token = os.environ["FACEBOOK_PAGE_ACCESS_TOKEN"]
    ig_id = os.environ["INSTAGRAM_USER_ID"]
    jpeg = instagram_image(image)
    with jpeg.open("rb") as photo:
        response = session.post(f"{graph}/{page_id}/photos",
                                data={"published": "false", "access_token": token},
                                files={"source": (jpeg.name, photo, "image/jpeg")}, timeout=45)
    meta_check(response)
    photo_id = response.json()["id"]
    response = session.get(f"{graph}/{photo_id}", params={"fields": "images", "access_token": token}, timeout=20)
    meta_check(response)
    image_url = response.json()["images"][0]["source"]
    response = session.post(f"{graph}/{ig_id}/media",
                            data={"image_url": image_url, "caption": message[:2200], "access_token": token},
                            timeout=45)
    meta_check(response)
    container = response.json()["id"]
    for _ in range(12):  # wait up to about a minute for Instagram to process the image
        response = session.get(f"{graph}/{container}", params={"fields": "status_code", "access_token": token}, timeout=20)
        meta_check(response)
        status = response.json().get("status_code")
        if status == "FINISHED":
            break
        if status in ("ERROR", "EXPIRED"):
            raise ValueError(f"Instagram container {container} status {status}")
        time.sleep(5)
    else:
        raise ValueError(f"Instagram container {container} not ready")
    response = session.post(f"{graph}/{ig_id}/media_publish",
                            data={"creation_id": container, "access_token": token}, timeout=45)
    meta_check(response)
    media_id = response.json().get("id")
    if not media_id:
        raise ValueError("Instagram did not return a media ID")
    return media_id


def configured(platform: str) -> bool:
    names = {
        "x": ("X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET"),
        "facebook": ("FACEBOOK_PAGE_ID", "FACEBOOK_PAGE_ACCESS_TOKEN"),
        "instagram": ("FACEBOOK_PAGE_ID", "FACEBOOK_PAGE_ACCESS_TOKEN", "INSTAGRAM_USER_ID"),
    }[platform]
    return all(os.getenv(name) for name in names)


def render_image(aircraft: dict, code: str, now: datetime, database: Path, session: requests.Session) -> Path:
    icao = str(aircraft["hex"]).lower()
    from map_image import render_map
    from photo_commons import model_name, model_photo
    aircraft['_model_name'] = model_name(aircraft.get('t'))
    try:
        aircraft['_photo'] = model_photo(aircraft.get('t'), database.parent / 'photo-cache', session)
    except (requests.RequestException, ValueError):
        aircraft['_photo'] = None
    if not aircraft.get('_photo'):
        reason = 'type code not in the model list' if not aircraft['_model_name'] else 'nothing suitable on Wikimedia Commons'
        print(f"No model photo for {icao} type {aircraft.get('t') or '?'}: {reason}", file=sys.stderr)
    try:
        return render_map(aircraft, code, now, database.parent / "maps" / f"{icao}-{code}.png",
                          database.parent / "tile-cache", session)
    except ValueError:
        from globe_image import capture_globe
        return capture_globe(icao, code, database.parent / "maps" / f"{icao}-{code}-globe.png")


def run(platforms: list[str], database: Path, map_preview: bool = False) -> int:
    for platform in platforms:
        if not configured(platform):
            print(f"Missing {platform} credentials", file=sys.stderr)
            return 2
    session = requests.Session()
    now = datetime.now(timezone.utc)
    _load_blocked(database.parent / "ratelimit.json")
    if len(_blocked) == len(_FAMILIES):
        minutes = round((min(_blocked.values()) - time.time()) / 60)
        print(f"adsb.lol rate limited on IPv4 and IPv6; skipping check for about {minutes} more min")
        return 0
    candidates: dict[tuple[str, str], dict] = {}
    try:
        for code in CODES:
            for aircraft in fetch_aircraft(session, code):
                icao = str(aircraft.get("hex") or "").strip().lower()
                if icao and str(aircraft.get("squawk") or "").zfill(4) == code:
                    candidates[(icao, code)] = aircraft
    except RateLimited as exc:
        print(f"{exc}; pausing checks until then", file=sys.stderr)
        return 1
    except (requests.RequestException, ValueError) as exc:
        print(f"adsb.lol fetch failed: {exc}", file=sys.stderr)
        return 1
    from geo_place import place_name
    from flight_route import flight_route
    for aircraft in candidates.values():
        aircraft["_place"] = place_name(aircraft.get("lat"), aircraft.get("lon"),
                                        database.parent / "geocode-cache.json", session)
        aircraft["_route"] = flight_route(aircraft.get("flight"), aircraft.get("lat"), aircraft.get("lon"),
                                          database.parent / "route-cache.json", session)
    if not platforms:
        print(f"Preview: {len(candidates)} aircraft; Facebook configured: {configured('facebook')}; "
              f"Instagram configured: {configured('instagram')}; X configured: {configured('x')}")
        for (icao, code), aircraft in candidates.items():
            print("\n" + facebook_message(aircraft, code, now))
            if map_preview:
                try:
                    print(f"Image: {render_image(aircraft, code, now, database, session)}")
                except (ValueError, requests.RequestException) as exc:
                    print(f"Image unavailable for {icao}: {exc}", file=sys.stderr)
        return 0
    database.parent.mkdir(parents=True, exist_ok=True)
    failed = False
    with sqlite3.connect(database) as db:
        db.execute("CREATE TABLE IF NOT EXISTS sent (icao TEXT, code TEXT, platform TEXT, sent_at TEXT, PRIMARY KEY (icao, code, platform))")
        for (icao, code), aircraft in candidates.items():
            for platform in platforms:
                if db.execute("SELECT 1 FROM sent WHERE icao=? AND code=? AND platform=?", (icao, code, platform)).fetchone():
                    continue
                try:
                    image = render_image(aircraft, code, now, database, session)
                    if platform == "facebook":
                        post_id = publish_facebook(facebook_message(aircraft, code, now), image, session)
                        print(f"Published {icao} squawk {code} to Facebook: {post_id}")
                    elif platform == "instagram":
                        media_id = publish_instagram(facebook_message(aircraft, code, now), image, session)
                        print(f"Published {icao} squawk {code} to Instagram: {media_id}")
                    else:
                        publish_x(x_message(aircraft, code, now), image)
                        print(f"Published {icao} squawk {code} to X")
                    db.execute("INSERT INTO sent VALUES (?, ?, ?, ?)", (icao, code, platform, now.isoformat()))
                    db.commit()
                except Exception as exc:
                    failed = True
                    print(f"Publishing {icao} to {platform} failed: {exc}", file=sys.stderr)
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--publish", action="store_true", help="Publish to X")
    parser.add_argument("--publish-facebook", action="store_true", help="Publish to the Facebook Page")
    parser.add_argument("--publish-instagram", action="store_true", help="Publish to the linked Instagram account")
    parser.add_argument("--map-preview", action="store_true", help="Save images for current alerts")
    parser.add_argument("--database", type=Path, default=Path("data/sent.sqlite3"))
    args = parser.parse_args()
    platforms = ((["x"] if args.publish else []) + (["facebook"] if args.publish_facebook else [])
                 + (["instagram"] if args.publish_instagram else []))
    return run(platforms, args.database, args.map_preview)


if __name__ == "__main__":
    raise SystemExit(main())
