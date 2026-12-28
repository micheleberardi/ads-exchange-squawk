"""Reel with a 3D opening: the card as cover, an airliner, its empty cockpit, then the real map.

The 3D clips are made once with Blender (see scripts/scene3d) and reused for every flight, so
this file only needs ffmpeg. They are illustrations and are labelled as such: no airline
livery, no crew, nothing about what happened on board. Aircraft that look like neither of
the two models get the usual reel.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

import requests
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

import reel
import voice
from map_image import MUTED, NAVY, TEXT, fit, medium, render_map
from reel import FPS, HEIGHT, MARGIN, WIDTH, ease

LABEL_3D = "3D illustration, not real footage"
COVER_MS = 1000                              # for Instagram: a moment when the card is on screen
# Type codes -> (what is shown, exterior clip, cockpit clip, credit)
MODELS_3D = (
    (r"B73[0-9]|B3[789]M|A19N|A2[01]N|A31[89]|A32[01]|A33\d|A35[9K]|BCS[13]|B7[5678]\d|B78X|B77[LW]|E1[79]\d|E75[LS]|E29[05]",
     "Boeing 737-800", "airliner", "cockpit737", "FlightGear 737-800YV"),
    (r"C1[57][02]|C17[057R]|C72R|C18[0256]|C20[567]", "Cessna 172", "cessna", "cockpit172", "FlightGear c172p"),
)
BLEND = 0.35
COVER, CLIP = 2.0, 5.0 - BLEND               # seconds of cover, and of each 5-second clip on its own
MAP_AT = COVER + 2 * CLIP
MAP_SECONDS = 8.0                            # at least
KEYS_AT, ALERT_AT = (1.9, 2.2, 2.5, 2.8), 3.05   # as in scripts/scene3d/common.py


def scenes(aircraft: dict, code: str, clips: Path) -> dict | None:
    """Clips that suit this aircraft and code, if there are any."""
    for types, shown, outside, inside, credit in MODELS_3D:
        if re.fullmatch(types, str(aircraft.get("t") or "").upper()):
            found = {"plane": clips / f"{outside}.mp4", "cockpit": clips / f"{inside}-{code}.mp4"}
            if all(path.is_file() for path in found.values()):
                return {**found, "shown": shown, "credit": f"3D model: {credit} (GPL-2.0)"}
    return None


class Clip:
    """Frames of a video, read in order."""

    def __init__(self, path: Path):
        self.process = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-i", str(path), "-f", "rawvideo",
                                         "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
        self.image, self.index = None, -1

    def at(self, t: float) -> Image.Image:
        while self.index < max(0, round(t * FPS)):
            data = self.process.stdout.read(WIDTH * HEIGHT * 3)
            self.index += 1
            if len(data) == WIDTH * HEIGHT * 3:  # after the end, the last frame stays
                self.image = Image.frombytes("RGB", (WIDTH, HEIGHT), data)
        return self.image

    def close(self):
        self.process.stdout.close()
        self.process.kill()
        self.process.wait()


class MapScene(reel.Scene):
    panel_at = (-1, 0.5, 1.0)  # the flight's name is already on screen


class Scene3D:
    def __init__(self, card: Path, clips: dict, tail: MapScene):
        self.tail, self.plane, self.cockpit = tail, Clip(clips["plane"]), Clip(clips["cockpit"])
        art = Image.open(card).convert("RGB")
        back = ImageEnhance.Brightness(art.resize((round(HEIGHT * art.width / art.height), HEIGHT))).enhance(0.35)
        left = (back.width - WIDTH) // 2
        self.back = back.crop((left, 0, left + WIDTH, HEIGHT)).filter(ImageFilter.GaussianBlur(40))
        self.card = art
        shade = Image.new("L", (1, HEIGHT))
        for y in range(HEIGHT):  # darker behind the words, clear in the middle
            shade.putpixel((0, y), round(255 * max(0.72 * (1 - ease((y - 330) / 230)), 0.88 * ease((y - 980) / 260))))
        self.shade = shade.resize((WIDTH, HEIGHT))
        self.words = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
        self.words.alpha_composite(tail.header)
        self.words.alpha_composite(tail.panel[0])
        draw = ImageDraw.Draw(self.words)
        text, font = fit(draw, f"{LABEL_3D} (shown: {clips['shown']})", medium, 26, reel.RIGHT - MARGIN, 20)
        draw.text((MARGIN, 1376), text, fill=TEXT, font=font)
        draw.text((MARGIN, 1484), clips["credit"], fill=MUTED, font=medium(20))
        if tail.narrated:
            draw.text((MARGIN, 1510), voice.LABEL, fill=MUTED, font=medium(20))

    def _cover(self, t: float) -> Image.Image:
        frame = self.back.copy()
        w = round(800 * (1 + 0.05 * ease(t / COVER)))
        h = round(w * self.card.height / self.card.width)
        x, y = (WIDTH - w) // 2, 800 - h // 2
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), 28, fill=255)
        frame.paste(self.card.resize((w, h), Image.Resampling.LANCZOS), (x, y), mask)
        if self.tail.narrated:
            ImageDraw.Draw(frame).text((MARGIN, 1510), voice.LABEL, fill=MUTED, font=medium(20))
        return frame

    def _3d(self, image: Image.Image) -> Image.Image:
        frame = image.copy()
        frame.paste(NAVY, (0, 0), self.shade)
        frame.paste(self.words, (0, 0), self.words)
        return frame

    def frame(self, t: float) -> Image.Image:
        parts = [(0, lambda: self._cover(t)), (COVER, lambda: self._3d(self.plane.at(t - COVER + BLEND))),
                 (COVER + CLIP, lambda: self._3d(self.cockpit.at(t - COVER - CLIP + BLEND))),
                 (MAP_AT, lambda: self.tail.frame(max(0, t - MAP_AT)))]
        now = max(i for i, (start, _) in enumerate(parts) if t >= start - (BLEND if i else 0))
        image, start = parts[now][1](), parts[now][0]
        if now and t < start:  # one scene melts into the next just before its start time
            image = Image.blend(parts[now - 1][1](), image, ease((t - start + BLEND) / BLEND))
        return image


def soundtrack(spoken: Path | None, voice_at: float, seconds: float, output: Path) -> Path:
    """Narration over a quiet cabin rumble, with a click for each key and a soft chime."""
    cabin = COVER + CLIP - BLEND
    inputs = ["-f", "lavfi", "-i", f"anoisesrc=r=48000:color=brown:amplitude=0.5:seed=2:d={seconds}"]
    graph = [f"[0:a]highpass=f=50,lowpass=f=420,volume='0.20*min(1,max(0,(t-1.6)/0.8))*(1-0.75*min(1,max(0,(t-{MAP_AT})/0.8)))':eval=frame[rumble]"]
    mix = ["[rumble]"]
    for i, at in enumerate(KEYS_AT):
        graph.append(f"anoisesrc=r=48000:color=white:amplitude=0.35:seed={i + 11}:d=0.025,bandpass=f=2600:w=1800,"
                     f"adelay={round((cabin + at) * 1000)}:all=1[key{i}]")
        mix.append(f"[key{i}]")
    for i, (tone, late) in enumerate(((880, 0), (660, 0.28))):
        graph.append(f"sine=f={tone}:r=48000:d=0.9,volume='0.55*exp(-5*t)':eval=frame,"
                     f"adelay={round((cabin + ALERT_AT + late) * 1000)}:all=1[chime{i}]")
        mix.append(f"[chime{i}]")
    if spoken:
        inputs += ["-i", str(spoken)]
        graph.append(f"[1:a]adelay={round(voice_at * 1000)}:all=1,aformat=channel_layouts=mono[voice]")
        mix.append("[voice]")
    graph.append(f"{''.join(mix)}amix=inputs={len(mix)}:normalize=0:duration=first,alimiter=limit=0.85:level=false,"
                 f"afade=t=out:st={seconds - 0.4}:d=0.4,aformat=channel_layouts=stereo[out]")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", ";".join(graph),
                    "-map", "[out]", "-t", str(seconds), str(output)], check=True)
    return output


def render_reel(aircraft: dict, event: dict, clips: dict, output: Path, cache: Path,
                session: requests.Session, narrate: bool = True) -> Path:
    """`clips` comes from scenes()."""
    narrated = narrate and voice.available()
    # Without an airline to name, the voice gets to the code sooner: start later, to stay with the picture.
    voice_at = 0.4 if (aircraft.get("_route") or {}).get("airline") or aircraft.get("_airline") else 1.8
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        # No model photo on the cover: it often shows the colours of another airline.
        card = render_map({**aircraft, "_photo": None}, event["code"], datetime.fromtimestamp(event["start"], timezone.utc),
                          Path(folder) / "card.png", cache, session, trace=[tuple(p) for p in event.get("path") or []])
        spoken = voice.record(voice.script(aircraft, event), Path(folder)) if narrated else None
        seconds = max(MAP_AT + MAP_SECONDS, voice_at + voice.seconds(spoken) + 0.8 if spoken else 0)
        sound = soundtrack(spoken, voice_at, seconds, Path(folder) / "mix.wav")
        scene = Scene3D(card, clips, MapScene(aircraft, event, cache, session, seconds - MAP_AT, narrated))
        try:
            reel._encode(scene, round(FPS * seconds), ["-i", str(sound)], output, shutil.which("ffmpeg"))
        finally:
            scene.plane.close()
            scene.cockpit.close()
    return output
