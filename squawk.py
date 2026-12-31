"""Poll adsb.lol for emergency squawks and publish factual alerts."""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
import os
from pathlib import Path
import re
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
    "7500": "possible unlawful interference",
    "7600": "radio communication failure",
    "7700": "general emergency",
}
API_BASE = "https://api.adsb.lol"
DISCLAIMER = "Transponder signal only. It does not confirm an incident."
GROUND_TYPES = {"TWR", "GND", "GRND", "SERV", "EMER"}  # fixed transmitters and vehicles
CONFIRM_SECONDS = 60          # a code must still be there after this long to be published
MIN_MINUTES = 5               # shorter codes are mostly typing mistakes: not published
GAP_SECONDS = 15 * 60         # out of sight for longer than this, the count starts again
REUSE_SECONDS = 1800          # a live video is made again only after this long
REPEAT_SECONDS = 12 * 3600    # same aircraft and code: a new alert only after this long without it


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


X_ICONS = {"7500": "⚠️", "7600": "📻", "7700": "🚨"}


def x_length(text: str) -> int:
    """Length as X counts it: emoji and symbols such as → count twice."""
    return sum(1 if ord(c) <= 4351 or 8192 <= ord(c) <= 8205 or 8208 <= ord(c) <= 8223 else 2 for c in text)


def x_message(aircraft: dict, code: str, now: datetime, follow_up: bool = False) -> str:
    """Caption for X. No link: X charges a post with a link about 13 times as much."""
    route = aircraft.get("_route") or {}
    airline = route.get("airline") or aircraft.get("_airline")
    ends = [(route.get(end) or {}).get("iata_code") for end in ("origin", "destination")]
    place = (aircraft.get("_place") or {}).get("en") or ""
    parts = place.split(", ")
    place = ", ".join(parts[:-1] if len(parts) > 2 else parts)   # the country goes when the region is there
    minutes, ending = aircraft.get("_duration_min"), aircraft.get("_ending")
    who = " · ".join(str(x) for x in (aircraft_identity(aircraft)[:12], airline,
                                      aircraft.get("_model_name") or field(aircraft.get("t"))) if x)
    short = " · ".join(x for x in (aircraft_identity(aircraft)[:12], field(aircraft.get("t"))) if x)
    tags = f"#SquawkRadar #Squawk{code}{aircraft_hashtags(aircraft)}"

    def compose(who: str, place: str, with_route: bool, ending: str) -> str:
        facts = [f"✈️ {who}",
                 f"🧭 {' → '.join(ends)} (route unconfirmed)" if with_route and all(ends) else "",
                 f"📍 Near {place}" if place else "",
                 f"🕒 {now:%d %b %Y, %H:%M} UTC" + (f" · held {minutes} min" if minutes else ""),
                 f"🛬 {ending}" if ending else ""]
        return "\n\n".join([f"{X_ICONS[code]} {'HOW IT ENDED · ' if follow_up else ''}SQUAWK {code} · {CODES[code].upper()}",
                            "\n".join(fact for fact in facts if fact),
                            "Signal only, incident unconfirmed.",
                            tags])

    # When the text is too long: first without the route, then the town alone, then short names.
    town = parts[0]
    for version in ((who, place, True), (who, place, False), (who, town, False), (short, place, False),
                    (short, town, False), (short, "", False)):
        for end in dict.fromkeys((ending or "", re.sub(r"(at|to) .*\((\w+(?:-\w+)?)\)", r"\1 \2", ending or ""))):   # then its code alone
            message = compose(*version, end)
            if x_length(message) <= 280:
                return message
    raise ValueError("X post exceeds 280 characters")


def aircraft_hashtags(aircraft: dict) -> str:
    """ICAO model, registration and ICAO address: " #B738 #EIDCL #4CA9C2".
    A tag needs a letter and takes no hyphen (EI-DCL)."""
    codes = [str(aircraft.get(key) or "").strip().upper().replace("-", "") for key in ("t", "r", "hex")]
    return "".join(f" #{code}" for code in codes
                   if code.isascii() and code.isalnum() and not code.isdigit())


def facebook_message(aircraft: dict, code: str, now: datetime, follow_up: bool = False) -> str:
    """English caption used for Facebook and Instagram."""
    meaning = CODES[code]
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
    lines = [f"✈️ {'HOW IT ENDED · ' if follow_up else ''}SQUAWK {code} · {meaning.upper()}", f"{flight} · {now:%d %b %Y, %H:%M} UTC",
             *([f"🛬 {aircraft['_ending']}"] if aircraft.get("_ending") else []), DISCLAIMER, ""]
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
    lines += ["", f"#SquawkRadar #Squawk{code} #Aviation #ADSB{aircraft_hashtags(aircraft)}"]
    return "\n".join(lines)


def x_client():
    import tweepy
    return tweepy.Client(
        consumer_key=os.environ["X_API_KEY"], consumer_secret=os.environ["X_API_SECRET"],
        access_token=os.environ["X_ACCESS_TOKEN"], access_token_secret=os.environ["X_ACCESS_TOKEN_SECRET"],
    )


def publish_x(message: str, media: Path) -> str:
    """Post an image or an .mp4 on X; returns the id of the post."""
    import tweepy
    api = tweepy.API(tweepy.OAuth1UserHandler(
        os.environ["X_API_KEY"], os.environ["X_API_SECRET"],
        os.environ["X_ACCESS_TOKEN"], os.environ["X_ACCESS_TOKEN_SECRET"],
    ))
    if media.suffix == ".mp4":
        uploaded = api.media_upload(filename=str(media), chunked=True, media_category="tweet_video")
        state = (getattr(uploaded, "processing_info", None) or {}).get("state", "succeeded")
        if state != "succeeded":
            raise RuntimeError(f"X could not process the video ({state})")
    else:
        uploaded = api.media_upload(filename=str(media))
    return str(x_client().create_tweet(text=message, media_ids=[uploaded.media_id]).data["id"])


def check_x() -> int:
    """Read-only: which account the X keys belong to."""
    if not configured("x"):
        print("Missing X credentials: the four X_... values in .env", file=sys.stderr)
        return 2
    try:
        print(f"X account: @{x_client().get_me(user_auth=True).data.username}")
    except Exception as exc:
        print(f"X: {redact(exc)}", file=sys.stderr)
        return 1
    return 0


# One Graph API version for every Meta call; override with GRAPH_API_VERSION in .env.
GRAPH = f"https://graph.facebook.com/{os.getenv('GRAPH_API_VERSION', 'v27.0')}"


def redact(error: object) -> str:
    """Error text without credentials: network errors can quote the full request URL."""
    text = str(error)
    for name, value in os.environ.items():
        if value and len(value) >= 8 and name.endswith(("_TOKEN", "_SECRET", "_KEY")):
            text = text.replace(value, "[hidden]").replace(quote(value, safe=""), "[hidden]")
    return text


def meta_get(session: requests.Session, path: str, fields: str, token: str) -> dict:
    """Graph API read with the token in a header, so it never becomes part of a URL."""
    response = session.get(f"{GRAPH}/{path}", params={"fields": fields},
                           headers={"Authorization": f"Bearer {token}"}, timeout=20)
    meta_check(response)
    return response.json()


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
    image_url = meta_get(session, photo_id, "images", token)["images"][0]["source"]
    response = session.post(f"{graph}/{ig_id}/media",
                            data={"image_url": image_url, "caption": message[:2200], "access_token": token},
                            timeout=45)
    meta_check(response)
    return _instagram_publish(response.json()["id"], token, session)


def _instagram_publish(container: str, token: str, session: requests.Session, checks: int = 12) -> str:
    """Wait until Instagram has processed the container (5 seconds per check), then publish it."""
    for _ in range(checks):
        status = meta_get(session, container, "status_code", token).get("status_code")
        if status == "FINISHED":
            break
        if status in ("ERROR", "EXPIRED"):
            raise ValueError(f"Instagram container {container} status {status}")
        time.sleep(5)
    else:
        raise ValueError(f"Instagram container {container} not ready")
    try:
        response = session.post(f"{GRAPH}/{os.environ['INSTAGRAM_USER_ID']}/media_publish",
                                data={"creation_id": container, "access_token": token}, timeout=45)
    except requests.RequestException:
        # The answer got lost, but the post may be out: ask before anyone retries and duplicates it.
        if meta_get(session, container, "status_code", token).get("status_code") == "PUBLISHED":
            return f"container {container}"
        raise
    meta_check(response)
    media_id = response.json().get("id")
    if not media_id:
        raise ValueError("Instagram did not return a media ID")
    return media_id


RUPLOAD = "https://rupload.facebook.com"
COVER_MS = 4000  # reel frame used as the cover: by then all the text is on screen


def _upload_video(path: str, video: Path, token: str, session: requests.Session) -> None:
    """Send a local video straight to Meta; no public URL is needed."""
    with video.open("rb") as data:
        response = session.post(f"{RUPLOAD}/{path}", data=data, timeout=300, headers={
            "Authorization": f"OAuth {token}", "offset": "0", "file_size": str(video.stat().st_size),
            "Content-Type": "application/octet-stream"})
    meta_check(response)
    if not response.json().get("success"):
        raise ValueError(f"Meta refused the video: {response.text[:300]}")


def publish_instagram_reel(message: str, video: Path, session: requests.Session, synthetic: bool = True,
                           cover_ms: int = COVER_MS) -> str:
    """Upload and publish a reel; `synthetic` declares computer-made narration or images to Instagram."""
    token = os.environ["FACEBOOK_PAGE_ACCESS_TOKEN"]
    data = {"media_type": "REELS", "upload_type": "resumable", "caption": message[:2200],
            "thumb_offset": cover_ms, "access_token": token}
    if synthetic:
        data["is_ai_generated"] = "true"
    response = session.post(f"{GRAPH}/{os.environ['INSTAGRAM_USER_ID']}/media", data=data, timeout=45)
    meta_check(response)
    container = response.json()["id"]
    _upload_video(f"ig-api-upload/{GRAPH.rsplit('/', 1)[-1]}/{container}", video, token, session)
    return _instagram_publish(container, token, session, checks=60)  # video processing can take minutes


def publish_facebook_reel(message: str, video: Path, session: requests.Session) -> str:
    token = os.environ["FACEBOOK_PAGE_ACCESS_TOKEN"]
    url = f"{GRAPH}/{os.environ['FACEBOOK_PAGE_ID']}/video_reels"
    response = session.post(url, data={"upload_phase": "start", "access_token": token}, timeout=45)
    meta_check(response)
    video_id = response.json()["video_id"]
    _upload_video(f"video-upload/{GRAPH.rsplit('/', 1)[-1]}/{video_id}", video, token, session)

    def status() -> dict:
        return meta_get(session, video_id, "status", token).get("status") or {}

    try:
        response = session.post(url, data={"upload_phase": "finish", "video_id": video_id, "video_state": "PUBLISHED",
                                           "description": message, "access_token": token}, timeout=45)
    except requests.RequestException:
        if (status().get("publishing_phase") or {}).get("status", "not_started") == "not_started":
            raise
    else:
        meta_check(response)
        if not response.json().get("success"):
            raise ValueError(f"Facebook did not accept the reel: {response.text[:300]}")
    # Accepted: Facebook processes it on its own. Look a few times for an error, which means no reel.
    for _ in range(12):
        try:
            now = status()
        except (requests.RequestException, ValueError):
            break  # accepted already; a failed look must not cause a second post
        for phase in ("processing_phase", "publishing_phase"):
            error = (now.get(phase) or {}).get("error")
            if error:
                raise ValueError(f"Facebook could not publish reel {video_id}: {error}")
        if now.get("video_status") == "ready":
            break
        time.sleep(5)
    return video_id


def check_meta(session: requests.Session) -> int:
    """Read-only look at the configured Page and Instagram account; publishes nothing."""
    token = os.getenv("FACEBOOK_PAGE_ACCESS_TOKEN", "")
    failed = False
    for label, platform, path, fields in (
            ("Facebook Page", "facebook", os.getenv("FACEBOOK_PAGE_ID"), "name"),
            ("Instagram account", "instagram", os.getenv("INSTAGRAM_USER_ID"), "username"),
            ("Instagram posts in the last 24 hours", "instagram",
             f"{os.getenv('INSTAGRAM_USER_ID')}/content_publishing_limit", "quota_usage")):
        if not configured(platform):
            print(f"{label}: missing credentials", file=sys.stderr)
            failed = True
            continue
        try:
            answer = meta_get(session, path, fields, token)
            answer = (answer.get("data") or [answer])[0]
            print(f"{label}: {answer.get(fields)}")
        except (requests.RequestException, ValueError) as exc:
            print(f"{label}: {redact(exc)}", file=sys.stderr)
            failed = True
    return 1 if failed else 0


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
    aircraft['_model_name'] = model_name(aircraft.get('t'), aircraft.get('desc'))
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


def live_reel(aircraft: dict, code: str, now: datetime, database: Path, session: requests.Session) -> tuple:
    """Video with the 3D scenes for an alert that is on now: (file, caption, Instagram options)."""
    from history import make_reel
    from photo_commons import model_name
    import voice
    aircraft["_model_name"] = model_name(aircraft.get("t"), aircraft.get("desc"))
    event = {"hex": aircraft["hex"], "code": code, "start": now.timestamp(), "end": now.timestamp(),
             "lat": aircraft["lat"], "lon": aircraft["lon"], "live": True}
    output = database.parent / "reels" / "live" / f"{aircraft['hex']}-{code}.mp4"
    # When one platform refuses the post, the next runs try again with the same video.
    made = output.with_suffix(".post.json")
    if output.is_file() and made.is_file() and time.time() - made.stat().st_mtime < REUSE_SECONDS:
        return output, *json.loads(made.read_text())
    narrated = voice.available()
    video, message, options = make_reel(aircraft, event, database.parent, session, narrated, True, output)
    made.write_text(json.dumps([message, options]))
    return video, message, options


def live_post(aircraft: dict, code: str, now: datetime, database: Path, session: requests.Session, cards: bool) -> tuple:
    """What to publish for an alert: the video, or the still card if asked or if the video cannot be made."""
    if not cards:
        try:
            return live_reel(aircraft, code, now, database, session)
        except Exception as exc:  # the alert matters more than the video
            print(f"No video for {aircraft['hex']}, using the card: {redact(exc)}", file=sys.stderr)
    image = render_image(aircraft, code, now, database, session)
    return image, facebook_message(aircraft, code, now), {}


def publish(platform: str, media: Path, message: str, x_text: str, session: requests.Session, options: dict) -> str:
    """Post a card, or an .mp4 as a reel; returns the id of the post."""
    if platform == "x":
        return publish_x(x_text, media)
    if media.suffix == ".mp4":
        return (publish_facebook_reel(message, media, session) if platform == "facebook"
                else publish_instagram_reel(message, media, session, **options))
    return (publish_facebook if platform == "facebook" else publish_instagram)(message, media, session)


def airborne(aircraft: dict) -> bool:
    """False for fixed transmitters, vehicles and aircraft standing or taxiing on the ground."""
    if str(aircraft.get("t") or "").strip().upper() in GROUND_TYPES:
        return False
    gs = aircraft.get("gs")
    return aircraft.get("alt_baro") != "ground" or (isinstance(gs, (int, float)) and gs > 30)


def observe(session: requests.Session, codes) -> dict[tuple[str, str], dict]:
    """Airborne aircraft transmitting one of `codes` right now, by (ICAO hex, code)."""
    found = {}
    for code in codes:
        for aircraft in fetch_aircraft(session, code):
            icao = str(aircraft.get("hex") or "").strip().lower()
            if icao and str(aircraft.get("squawk") or "").zfill(4) == code and airborne(aircraft):
                found[(icao, code)] = aircraft
    return found


def open_log(database: Path) -> sqlite3.Connection:
    database.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(database)
    db.execute("CREATE TABLE IF NOT EXISTS sent (icao TEXT, code TEXT, platform TEXT, sent_at TEXT, "
               "PRIMARY KEY (icao, code, platform))")
    # When a posted alert was last still active, so one long emergency is posted only once.
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='seen'").fetchone():
        db.execute("CREATE TABLE IF NOT EXISTS seen (icao TEXT, code TEXT, platform TEXT, last_seen TEXT, "
                   "PRIMARY KEY (icao, code, platform))")
        # A log from before this table: count its alerts as just seen, so the first run after
        # an update does not repeat the ones that are still active.
        db.execute("INSERT OR IGNORE INTO seen SELECT icao, code, platform, ? FROM sent",
                   (datetime.now(timezone.utc).isoformat(),))
        db.commit()
    return db


def minutes_on(db: sqlite3.Connection, icao: str, code: str, now: datetime) -> float:
    """Minutes since the checks first saw this code on this aircraft; notes that it is on now."""
    db.execute("CREATE TABLE IF NOT EXISTS active (icao TEXT, code TEXT, since TEXT, last TEXT, PRIMARY KEY (icao, code))")
    row = db.execute("SELECT since, last FROM active WHERE icao=? AND code=?", (icao, code)).fetchone()
    since = now
    if row and (now - datetime.fromisoformat(row[1])).total_seconds() <= GAP_SECONDS:
        since = datetime.fromisoformat(row[0])
    db.execute("INSERT OR REPLACE INTO active VALUES (?, ?, ?, ?)", (icao, code, since.isoformat(), now.isoformat()))
    db.commit()
    return (now - since).total_seconds() / 60


def recently_sent(db: sqlite3.Connection, icao: str, code: str, platform: str, now: datetime) -> bool:
    """True if this alert is already out and the code has not been away for REPEAT_SECONDS."""
    rows = db.execute("SELECT sent_at FROM sent WHERE icao=? AND code=? AND platform=? UNION ALL "
                      "SELECT last_seen FROM seen WHERE icao=? AND code=? AND platform=?",
                      (icao, code, platform) * 2).fetchall()
    return any((now - datetime.fromisoformat(when)).total_seconds() < REPEAT_SECONDS for (when,) in rows)


def mark_seen(db: sqlite3.Connection, icao: str, code: str, platform: str, now: datetime) -> None:
    """Only for alerts already posted: marking an unposted one would suppress it."""
    db.execute("INSERT OR REPLACE INTO seen VALUES (?, ?, ?, ?)", (icao, code, platform, now.isoformat()))
    db.commit()


def add_details(aircraft: dict, database: Path, session: requests.Session) -> None:
    from geo_place import place_name
    from flight_route import airline_name, flight_route
    aircraft["_airline"] = airline_name(aircraft.get("flight"), database.parent / "airline-cache.json", session)
    aircraft["_place"] = place_name(aircraft.get("lat"), aircraft.get("lon"),
                                    database.parent / "geocode-cache.json", session)
    aircraft["_route"] = flight_route(aircraft.get("flight"), aircraft.get("lat"), aircraft.get("lon"),
                                      database.parent / "route-cache.json", session)


def review_7500(candidates: dict, db: sqlite3.Connection, database: Path, session: requests.Session, now: datetime) -> None:
    """Every 7500 goes to the Slack channel once, for people to look at."""
    import slack
    for (icao, code), aircraft in candidates.items():
        if code != "7500" or not slack.configured():
            continue
        if not recently_sent(db, icao, code, "slack", now):
            try:
                add_details(aircraft, database, session)
            except (requests.RequestException, ValueError) as exc:
                print(f"Details missing for {icao}: {type(exc).__name__}", file=sys.stderr)
            if not slack.send(slack.live_text(aircraft, now), session):
                continue
            print(f"Sent {icao} squawk 7500 to Slack for review")
            db.execute("INSERT OR REPLACE INTO sent VALUES (?, ?, ?, ?)", (icao, code, "slack", now.isoformat()))
        mark_seen(db, icao, code, "slack", now)


def run(platforms: list[str], database: Path, map_preview: bool = False, allow_7500: bool = False,
        cards: bool = False, min_minutes: float = MIN_MINUTES) -> int:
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
    try:
        candidates = observe(session, CODES)
    except RateLimited as exc:
        print(f"{exc}; pausing checks until then", file=sys.stderr)
        return 1
    except (requests.RequestException, ValueError) as exc:
        print(f"adsb.lol fetch failed: {exc}", file=sys.stderr)
        return 1
    if not platforms:
        for aircraft in candidates.values():
            add_details(aircraft, database, session)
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
    failed = False
    db = open_log(database)
    try:
        todo: dict[tuple[str, str], list[str]] = {}
        for (icao, code), aircraft in candidates.items():
            minutes = minutes_on(db, icao, code, now)
            for platform in platforms:
                if recently_sent(db, icao, code, platform, now):
                    mark_seen(db, icao, code, platform, now)
                elif code == "7500" and not allow_7500:
                    print(f"Held for review (7500 is not published automatically): {icao} "
                          f"{aircraft_identity(aircraft)} on {platform} - rerun with --allow-7500 to post it")
                elif minutes < min_minutes:
                    print(f"Waiting: {icao} on {code} for {minutes:.0f} min, published on {platform} after {min_minutes:g}")
                else:
                    todo.setdefault((icao, code), []).append(platform)
        if not allow_7500:
            review_7500(candidates, db, database, session, now)
        if not todo:
            return 0
        # A code dialled in by mistake is usually gone within a minute: look again before posting.
        time.sleep(CONFIRM_SECONDS)
        now = datetime.now(timezone.utc)
        try:
            confirmed = observe(session, sorted({code for _, code in todo}))
        except (RateLimited, requests.RequestException, ValueError) as exc:
            print(f"Could not confirm the alerts, nothing published: {exc}", file=sys.stderr)
            return 1
        for (icao, code), pending in todo.items():
            aircraft = confirmed.get((icao, code))
            if aircraft is None:
                print(f"Not published: {icao} stopped transmitting {code} within {CONFIRM_SECONDS}s")
                continue
            try:
                add_details(aircraft, database, session)
                media, message, options = live_post(aircraft, code, now, database, session, cards)
                x_text = x_message(aircraft, code, now) if "x" in pending else ""
            except Exception as exc:  # keep going with the other alerts
                failed = True
                print(f"Preparing {icao} squawk {code} failed: {redact(exc)}", file=sys.stderr)
                continue
            for platform in pending:
                try:
                    post_id = publish(platform, media, message, x_text, session, options)
                    print(f"Published {icao} squawk {code} to {platform}: {post_id}")
                    # A video also counts as the reel of this event, so history.py does not post another one.
                    for key in [platform] + [f"{platform}-reel"] * (media.suffix == ".mp4"):
                        db.execute("INSERT OR REPLACE INTO sent VALUES (?, ?, ?, ?)", (icao, code, key, now.isoformat()))
                    mark_seen(db, icao, code, platform, now)
                except Exception as exc:
                    failed = True
                    print(f"Publishing {icao} to {platform} failed: {redact(exc)}", file=sys.stderr)
    finally:
        db.close()
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--publish", action="store_true", help="Publish to X")
    parser.add_argument("--publish-facebook", action="store_true", help="Publish to the Facebook Page")
    parser.add_argument("--publish-instagram", action="store_true", help="Publish to the linked Instagram account")
    parser.add_argument("--map-preview", action="store_true", help="Save images for current alerts")
    parser.add_argument("--min-minutes", type=float, default=MIN_MINUTES,
                        help="publish only codes that stay on at least this long (default: %(default)s)")
    parser.add_argument("--cards", action="store_true", help="publish still cards instead of videos with the 3D scenes")
    parser.add_argument("--allow-7500", action="store_true",
                        help="also publish 7500 (hijack) alerts; by default they are only listed for review")
    parser.add_argument("--check-meta", action="store_true",
                        help="Check the Facebook and Instagram credentials (read-only) and exit")
    parser.add_argument("--check-x", action="store_true", help="Check the X credentials (read-only) and exit")
    parser.add_argument("--database", type=Path, default=Path("data/sent.sqlite3"))
    args = parser.parse_args()
    if args.check_meta:
        return check_meta(requests.Session())
    if args.check_x:
        return check_x()
    platforms = ((["x"] if args.publish else []) + (["facebook"] if args.publish_facebook else [])
                 + (["instagram"] if args.publish_instagram else []))
    return run(platforms, args.database, args.map_preview, args.allow_7500, args.cards, args.min_minutes)


if __name__ == "__main__":
    raise SystemExit(main())
