"""Spoken summary for a reel: a synthetic voice with a cockpit-radio sound.

It narrates the received data in the third person. It never speaks as the crew and never
says things like "mayday": on a real flight that would pass for a genuine recording.
Uses the macOS `say` command and ffmpeg, nothing online.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess

from map_image import ascii_text

VOICE = os.getenv("REEL_VOICE", "Daniel")
WORDS_PER_MINUTE = 210
LABEL = "Synthetic narration, not a cockpit or radio recording"
DIGITS = "zero one two three four five six seven eight nine".split()
NATO = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", (
    "Alfa Bravo Charlie Delta Echo Foxtrot Golf Hotel India Juliett Kilo Lima Mike November Oscar Papa "
    "Quebec Romeo Sierra Tango Uniform Victor Whiskey X-ray Yankee Zulu").split()))
MEANINGS = {"7500": "unlawful interference code", "7600": "radio failure code",
            "7700": "general emergency code"}


def spell(text: str) -> str:
    """RUK31TD -> Romeo Uniform Kilo three one Tango Delta."""
    return " ".join(NATO.get(c) or DIGITS[int(c)] for c in ascii_text(text).upper() if c in NATO or c.isdigit())


def say_model(name: str) -> str:
    """Boeing 737-800 -> Boeing seven three seven eight hundred."""
    def number(match):
        n = match.group()
        return f"{DIGITS[int(n[0])]} hundred" if re.fullmatch(r"[1-9]00", n) else " ".join(DIGITS[int(c)] for c in n)
    return re.sub(r"\s+", " ", re.sub(r"\d+", lambda m: f" {number(m)} ", name).replace("-", " ")).strip()


def script(aircraft: dict, event: dict) -> str:
    name = str(aircraft.get("flight") or aircraft.get("r") or aircraft.get("hex") or "").strip()
    lines = [spell(name)]
    airline = (aircraft.get("_route") or {}).get("airline") or aircraft.get("_airline")
    if airline:
        lines.append(ascii_text(airline))
    if aircraft.get("_model_name"):
        lines.append(say_model(ascii_text(aircraft["_model_name"])))
    lines.append(f"Squawk {spell(event['code'])}, {MEANINGS[event['code']]}")
    place = (aircraft.get("_place") or {}).get("en")
    if place:
        # Town and region are enough when spoken; the country is on screen.
        lines.append(f"First seen near {', '.join(ascii_text(place).split(', ')[:2])}")
    altitude = aircraft.get("alt_baro")
    if isinstance(altitude, (int, float)) and altitude > 0:
        lines.append(f"Altitude {round(altitude, -2):,.0f} feet")
    minutes = aircraft.get("_duration_min")
    if minutes:
        lines.append(f"Code active for {minutes} minute{'' if minutes == 1 else 's'}")
    lines.append("Transponder signal only. Incident not confirmed")
    return ". ".join(lines) + "."


def available() -> bool:
    return bool(shutil.which("say") and shutil.which("ffmpeg") and shutil.which("ffprobe"))


def seconds(audio: Path) -> float:
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                 str(audio)], check=True, capture_output=True, text=True).stdout)


def _speak(command: list[str], attempts: int = 3) -> None:
    """Run `say`, which normally takes a second or two but sometimes hangs for good."""
    for attempt in range(1, attempts + 1):
        try:
            subprocess.run(command, check=True, capture_output=True, timeout=20)
            return
        except subprocess.TimeoutExpired:
            if attempt == attempts:
                raise


def record(text: str, folder: Path) -> Path:
    """WAV of `text` as heard on an aircraft radio, with the key click before and after."""
    words, dry, radio = folder / "words.txt", folder / "dry.aiff", folder / "radio.wav"
    words.write_text(text)
    _speak(["say", "-v", VOICE, "-r", str(WORDS_PER_MINUTE), "-f", str(words), "-o", str(dry)])
    length = seconds(dry)
    total = length + 0.5
    # Narrow band, hard compression and a little distortion; hiss only while the radio is "open".
    graph = (
        "[0:a]aresample=48000,highpass=f=380:p=2,lowpass=f=2900:p=2,"
        "acompressor=threshold=0.05:ratio=8:attack=3:release=80:makeup=6,"
        "acrusher=bits=9:mix=0.25:mode=log,lowpass=f=3200,adelay=250:all=1,apad=whole_dur=%.3f[v];"
        "anoisesrc=r=48000:color=pink:amplitude=0.05:seed=7:d=%.3f,highpass=f=500,lowpass=f=3500[n];"
        "anoisesrc=r=48000:color=white:amplitude=0.35:seed=3:d=0.05,lowpass=f=4000[c1];"
        "anoisesrc=r=48000:color=white:amplitude=0.30:seed=5:d=0.12,lowpass=f=4000,adelay=%d:all=1[c2];"
        "[v][n][c1][c2]amix=inputs=4:normalize=0:duration=longest,loudnorm=I=-16:TP=-1.5:LRA=7,"
        "aresample=48000,aformat=channel_layouts=stereo[out]" % (total, total, round((total - 0.12) * 1000)))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(dry), "-filter_complex", graph,
                    "-map", "[out]", str(radio)], check=True, capture_output=True)
    return radio
