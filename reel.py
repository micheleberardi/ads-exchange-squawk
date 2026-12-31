"""Short vertical video (1080x1920, H.264) of an archived emergency squawk.

The aircraft moves only along positions that were really received; the part of the path
where the emergency code was on is drawn in the alert colour. Without a recorded path the
aircraft stays where it was observed. Needs ffmpeg.

    python reel.py --demo out.mp4      # made-up flight, labelled DEMO on every frame
"""
from __future__ import annotations

from bisect import bisect_right
from datetime import datetime, timezone
from math import atan2, cos, degrees, radians, sin
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import requests
from PIL import Image, ImageDraw, ImageOps

import voice
from map_image import (CODE_STYLE, DISCLAIMER, MUTED, NAVY, RADAR, TEXT, ascii_text, bold, card_stats,
                       fit, medium, mono, street_map, world_xy)

WIDTH, HEIGHT, FPS = 1080, 1920, 30
SECONDS = 10               # shortest reel; it grows when the narration needs longer
VOICE_START = 0.4
MAP_HEIGHT = 1400
FOCUS_Y = 805              # where the flight is centred: clear of the header and of the panel
START_ZOOM = 0.80          # the map starts this much smaller than it ends
MAX_SCALE = 1.7            # most the map tiles are enlarged, for bigger names and flight path
FLY_START, HOLD = 1.0, 2.5  # seconds before the flight moves, and still at the end
# Measured on an iPhone: Instagram fills the screen by cutting about 56 px from each side, and
# covers the top bar, the buttons on the right (from y 1190 down) and the caption at the bottom.
MARGIN = 112
SAFE_TOP, SAFE_BOTTOM = 250, 1560
SAFE_RIGHT = WIDTH - MARGIN        # above the buttons
RIGHT = 890                        # beside the buttons
FADE_TOP = 1040            # the map fades into the panel from here


def ease(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def night(image: Image.Image) -> Image.Image:
    """Dark single-hue version of the street map, so only the flight has colour."""
    return ImageOps.colorize(ImageOps.invert(image.convert("L")), black="#0A1828", mid="#3A6488", white="#E6F1FA", midpoint=95)


def _draw_plane(draw: ImageDraw.ImageDraw, x: float, y: float, heading: float | None, color: str) -> None:
    if heading is None:  # direction unknown: a dot, not an aircraft pointing north
        draw.ellipse((x - 16, y - 16, x + 16, y + 16), fill=color, outline=TEXT, width=4)
        return
    a = radians(heading)
    shape = [(0, -40), (7, -24), (7, -10), (40, 14), (40, 23), (7, 12), (5, 30), (16, 38), (16, 44), (0, 39),
             (-16, 44), (-16, 38), (-5, 30), (-7, 12), (-40, 23), (-40, 14), (-7, -10), (-7, -24)]
    draw.polygon([(x + px * cos(a) - py * sin(a), y + px * sin(a) + py * cos(a)) for px, py in shape],
                 fill=TEXT, outline=NAVY, width=3)


class Scene:
    panel_at = (0.3, 0.9, 1.5)  # seconds at which the panel layers appear

    def __init__(self, aircraft: dict, event: dict, cache: Path, session: requests.Session,
                 seconds: float = SECONDS, narrated: bool = False):
        self.aircraft, self.event = aircraft, event
        self.fly_end, self.narrated = seconds - HOLD, narrated
        # `style`: the words and colour of a post that is not about a squawk (see extras.py).
        self.style = event.get("style") or {}
        self.title, self.color = (self.style["title"], self.style["color"]) if self.style else CODE_STYLE.get(event["code"], ("ADS-B ALERT", RADAR))
        path = [tuple(p[:2]) for p in event.get("path") or []]
        times = event.get("path_times") or []
        self.timed = len(path) > 1 and len(times) == len(path)
        self.path = path if len(path) > 1 else [(event["lat"], event["lon"])]
        self.times = times if self.timed else list(range(len(self.path)))
        # Largest zoom at which the whole path fits the clear part of the map.
        for zoom in range(8, 1, -1):
            pts = [world_xy(lat, lon, zoom) for lat, lon in self.path]
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            if max(xs) - min(xs) < WIDTH - 320 and max(ys) - min(ys) < 540:
                break
        room = min((WIDTH - 320) / max(1, max(xs) - min(xs)), 540 / max(1, max(ys) - min(ys)))
        self.end_scale = max(1.0, min(MAX_SCALE, room))
        self.start_scale = self.end_scale * START_ZOOM
        self.width, self.height = round(WIDTH / self.start_scale) + 2, round(MAP_HEIGHT / self.start_scale) + 2
        self.cx, self.cy = self.width / 2, self.height * FOCUS_Y / MAP_HEIGHT
        left, top = (max(xs) + min(xs)) / 2 - self.cx, (max(ys) + min(ys)) / 2 - self.cy
        self.points = [(x - left, y - top) for x, y in pts]
        self.base = night(street_map(left, top, zoom, self.width, self.height, session, cache))
        self.fade = Image.new("L", (1, HEIGHT), 0)
        for y in range(HEIGHT):
            down = ease((y - FADE_TOP) / (MAP_HEIGHT - 60 - FADE_TOP))
            up = 0.85 * (1 - ease((y - 420) / 150))
            self.fade.putpixel((0, y), round(255 * max(down, up)))
        self.fade = self.fade.resize((WIDTH, HEIGHT))
        self.header, self.panel = self._header(), self._panel()

    def _layer(self) -> tuple[Image.Image, ImageDraw.ImageDraw]:
        layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
        return layer, ImageDraw.Draw(layer)

    def _header(self) -> Image.Image:
        layer, draw = self._layer()
        draw.ellipse((MARGIN, 264, MARGIN + 22, 286), outline=RADAR, width=3)
        draw.ellipse((MARGIN + 7, 271, MARGIN + 15, 279), fill=RADAR)
        brand = "SQUAWK RADAR" + ("  DEMO" if self.aircraft.get("_demo") else "")
        draw.text((MARGIN + 33, 259), brand, fill=RADAR, font=mono(24))
        pill, pill_font = self.style.get("pill") or f"SQUAWK {self.event['code']}", mono(24)
        w = draw.textlength(pill, font=pill_font) + 36
        draw.rounded_rectangle((SAFE_RIGHT - w, 254, SAFE_RIGHT, 296), radius=21, fill=self.color)
        draw.text((SAFE_RIGHT - w + 18, 259), pill, fill=NAVY, font=pill_font)
        text, f = fit(draw, self.title, bold, 58, SAFE_RIGHT - MARGIN, 36)
        draw.text((MARGIN, 310), text, fill=self.color, font=f)
        text, f = fit(draw, self.style.get("note") or DISCLAIMER, medium, 27, SAFE_RIGHT - MARGIN, 20)
        draw.text((MARGIN, 384), text, fill=TEXT, font=f)
        return layer

    def _panel(self) -> list[Image.Image]:
        """Flight, place and figures: three layers that appear one after another."""
        a, limit = self.aircraft, RIGHT - MARGIN
        when = datetime.fromtimestamp(self.event["start"], timezone.utc)
        first, draw = self._layer()
        flight = ascii_text(str(a.get("flight") or a.get("r") or a.get("hex") or "").strip().upper())
        text, f = fit(draw, flight, bold, 64, limit, 40)
        draw.text((MARGIN, 1140), text, fill=TEXT, font=f)
        airline = (a.get("_route") or {}).get("airline") or a.get("_airline")
        # Operator (none for private aircraft) and model, the two things viewers ask first.
        y = 1218
        for value, color in ((airline, self.color), (a.get("_model_name") or a.get("t"), TEXT)):
            if value:
                text, f = fit(draw, ascii_text(value), bold, 36, limit, 24)
                draw.text((MARGIN, y), text, fill=color, font=f)
                y += 44
        draw.text((MARGIN, y + 6), f"{when:%d %b %Y, %H:%M} UTC", fill=MUTED, font=medium(26))
        second, draw = self._layer()
        place = (a.get("_place") or {}).get("en")
        seen = "Code seen" if self.event.get("live") else "Code first seen"   # live: it may have been on before
        text = f"{seen} near {ascii_text(place)}" if place else f"{seen} at {a['lat']:.2f}, {a['lon']:.2f}"
        if a.get("_ending"):   # it matters more; the place is on the map and in the narration
            text = re.sub(r"(at|to) .*\((\w+(?:-\w+)?)\)", r"\1 \2", a["_ending"]).replace(" after the code appeared", " later")
        text = ascii_text(self.style.get("line") or text)
        text, f = fit(draw, text, bold if a.get("_ending") else medium, 26, limit, 18)
        draw.text((MARGIN, 1346), text, fill=TEXT, font=f)
        third, draw = self._layer()
        stats = dict(card_stats(a))
        shown = self.style.get("stats") or [(k, stats[k]) for k in ("CODE HELD", "ALTITUDE", "GROUND SPEED") if stats.get(k) not in (None, "")]
        for i, (label, value) in enumerate(shown):
            x = MARGIN + i * (limit // 3)
            draw.text((x, 1398), label, fill=MUTED, font=mono(19))
            text, f = fit(draw, ascii_text(value), bold, 38, limit // 3 - 20, 24)
            draw.text((x, 1420), text, fill=self.color if label == "CODE HELD" else TEXT, font=f)
        draw.text((MARGIN, 1484), "© OpenStreetMap contributors  ·  Data: adsb.lol (ODbL)", fill=MUTED, font=medium(20))
        if self.narrated:
            draw.text((MARGIN, 1510), voice.LABEL, fill=MUTED, font=medium(20))
        return [first, second, third]

    def position(self, clock: float) -> tuple[int, float, float]:
        """Index of the last received point at `clock`, and the interpolated x, y."""
        i = min(max(bisect_right(self.times, clock) - 1, 0), len(self.points) - 1)
        x, y = self.points[i]
        if i + 1 < len(self.points) and self.times[i + 1] > self.times[i]:
            part = max(0.0, (clock - self.times[i]) / (self.times[i + 1] - self.times[i]))
            nx, ny = self.points[i + 1]
            x, y = x + (nx - x) * part, y + (ny - y) * part
        return i, x, y

    def frame(self, t: float) -> Image.Image:
        scale = self.start_scale + (self.end_scale - self.start_scale) * ease(t / self.fly_end)
        w, h = WIDTH / scale, MAP_HEIGHT / scale
        left, top = self.cx - w / 2, self.cy - h * FOCUS_Y / MAP_HEIGHT
        left, top = max(0, min(left, self.width - w)), max(0, min(top, self.height - h))
        frame = Image.new("RGB", (WIDTH, HEIGHT), NAVY)
        frame.paste(self.base.resize((WIDTH, MAP_HEIGHT), Image.Resampling.BICUBIC, (left, top, left + w, top + h)))

        clock = self.times[0] + (self.times[-1] - self.times[0]) * ease((t - FLY_START) / (self.fly_end - FLY_START))
        i, x, y = self.position(clock)
        to_screen = lambda p: ((p[0] - left) * scale, (p[1] - top) * scale)
        flown = [to_screen(p) for p in self.points[:i + 1]] + [to_screen((x, y))]
        # Flight and rings at double size, then reduced: smooth edges and no jitter.
        art = Image.new("RGBA", (WIDTH * 2, MAP_HEIGHT * 2), (0, 0, 0, 0))
        draw = ImageDraw.Draw(art)
        double = lambda pts: [(2 * px, 2 * py) for px, py in pts]
        if len(self.points) > 1:
            draw.line(double([to_screen(p) for p in self.points]), fill=(143, 166, 188, 90), width=5, joint="curve")
            draw.line(double(flown), fill=TEXT, width=11, joint="curve")
            if self.timed:
                active = [p for p, at in zip(flown, self.times[:i + 1] + [clock])
                          if self.event["start"] <= at <= self.event["end"]]
                if len(active) > 1:
                    draw.line(double(active), fill=self.color, width=17, joint="curve")
        px, py = to_screen((x, y))
        if not self.timed or self.event["start"] <= clock <= self.event["end"]:
            rgb = tuple(int(self.color[k:k + 2], 16) for k in (1, 3, 5))
            for phase in (0, 0.5):
                age = (t / 1.6 + phase) % 1
                r = 2 * (36 + 90 * age)
                draw.ellipse((2 * px - r, 2 * py - r, 2 * px + r, 2 * py + r),
                             outline=(*rgb, round(255 * (1 - age))), width=9)
        heading = self.aircraft.get("track")
        if len(self.points) > 1:
            # Direction between points far enough apart to ignore position noise.
            ax, ay = self.points[max(0, i - 3)]
            bx, by = self.points[min(len(self.points) - 1, i + 3)]
            if (ax, ay) != (bx, by):
                heading = degrees(atan2(bx - ax, ay - by))
        _draw_plane(draw, 2 * px, 2 * py, heading, self.color)
        art = art.resize((WIDTH, MAP_HEIGHT), Image.Resampling.BOX)
        frame.paste(art, (0, 0), art)

        frame.paste(NAVY, (0, 0), self.fade)
        frame.paste(self.header, (0, 0), self.header)
        for layer, start in zip(self.panel, self.panel_at):
            shown = ease((t - start) / 0.5)
            if shown > 0:
                alpha = layer.getchannel("A").point(lambda v: round(v * shown))
                frame.paste(layer, (0, round(24 * (1 - shown))), alpha)
        return frame


def render_reel(aircraft: dict, event: dict, output: Path, cache: Path,
                session: requests.Session | None = None, narrate: bool = True) -> Path:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise FileNotFoundError("ffmpeg not found; install it with: brew install ffmpeg")
    if narrate and not voice.available():
        print("No narration: set PIPER_MODEL, or use macOS (see voice.py)", file=sys.stderr)
        narrate = False
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        seconds = SECONDS
        # Without narration, a silent track: some players and upload checks expect one.
        sound = ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        if narrate:
            spoken = voice.record(voice.script(aircraft, event), Path(folder))
            seconds = max(SECONDS, VOICE_START + voice.seconds(spoken) + 0.8)
            sound = ["-i", str(spoken), "-af", f"adelay={round(VOICE_START * 1000)}:all=1,apad"]
        scene = Scene(aircraft, event, cache, session or requests.Session(), seconds, narrate)
        _encode(scene, round(FPS * seconds), sound, output, ffmpeg)
    return output


def _encode(scene: Scene, frames: int, sound: list[str], output: Path, ffmpeg: str) -> None:
    partial = output.with_name(output.stem + ".partial.mp4")
    command = [ffmpeg, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS), "-i", "-", *sound, "-t", f"{frames / FPS:.3f}",
               "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-colorspace", "bt709", "-color_primaries", "bt709",
               "-color_trc", "bt709", "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-g", str(2 * FPS),
               "-pix_fmt", "yuv420p", "-use_editlist", "0",  # Instagram: closed GOP, no edit lists
              
               "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(partial)]
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=errors)
        try:
            for n in range(frames):
                process.stdin.write(scene.frame(n / FPS).tobytes())
            process.stdin.close()
        except BrokenPipeError:
            pass  # ffmpeg stopped; its message is reported below
        except BaseException:
            process.kill()
            process.wait()
            partial.unlink(missing_ok=True)
            raise
        if process.wait() != 0:
            errors.seek(0)
            partial.unlink(missing_ok=True)
            raise RuntimeError(f"ffmpeg failed: {errors.read().decode(errors='replace')[-400:]}")
    partial.replace(output)


def demo_flight() -> tuple[dict, dict]:
    """A made-up flight: normal cruise, code 7700, turn back and descent."""
    start = datetime(2026, 12, 27, 10, 0, tzinfo=timezone.utc).timestamp()
    path, lat, lon, heading = [], 42.9, 11.2, 128.0
    for n in range(121):
        path.append((lat, lon))
        if 55 <= n < 85:
            heading += 6.3
        lat += 0.045 * cos(radians(heading))
        lon += 0.045 * sin(radians(heading)) / cos(radians(lat))
    times = [start + 30 * n for n in range(121)]
    first = path[48]
    event = {"hex": "abc123", "code": "7700", "start": times[48], "end": times[-1], "lat": first[0], "lon": first[1],
             "path": path, "path_times": times}
    aircraft = {"hex": "abc123", "flight": "DEMO123", "t": "B738", "_model_name": "Boeing 737-800", "lat": first[0],
                "lon": first[1], "alt_baro": 36000, "gs": 447, "track": 128, "_demo": True, "_airline": "Example Airlines",
                "_duration_min": round((times[-1] - times[48]) / 60), "_place": {"en": "Frosinone, Lazio, Italy"}}
    return aircraft, event


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--demo", type=Path, metavar="OUT.mp4", required=True)
    parser.add_argument("--silent", action="store_true", help="no narration")
    args = parser.parse_args()
    demo_aircraft, demo_event = demo_flight()
    print(render_reel(demo_aircraft, demo_event, args.demo, Path("data/tile-cache"),
                      narrate=not args.silent))
