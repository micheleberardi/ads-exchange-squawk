"""Spoken summary for a reel: a synthetic voice with a cockpit-radio sound.

It narrates the received data in the third person. It never speaks as the crew and never
says things like "mayday": on a real flight that would pass for a genuine recording.
Works offline with ffmpeg and one of two voices:
- Piper, on any system: set PIPER_MODEL to a voice file (.onnx, with its .onnx.json beside it),
  and PIPER_PYTHON if Piper is installed in a Python other than this one. Check each voice's
  licence; en_US-norman-medium is trained on public-domain recordings.
- otherwise the macOS `say` command, whose voices are licensed for personal use only.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from dotenv import load_dotenv

from map_image import ascii_text

load_dotenv()

WORDS_PER_MINUTE = 210     # for `say`
PIPER_PACE = "0.88"        # below 1 is faster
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
    name = re.sub(r"\bIII\b", "three", re.sub(r"\bII\b", "two", re.sub(r"\bIV\b", "four", name)))
    return re.sub(r"\s+", " ", re.sub(r"\d+", lambda m: f" {number(m)} ", name).replace("-", " ")).strip()


def script(aircraft: dict, event: dict) -> str:
    if event.get("script"):
        return event["script"]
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
        lines.append(f"{'Seen' if event.get('live') else 'First seen'} near {', '.join(ascii_text(place).split(', ')[:2])}")
    altitude = aircraft.get("alt_baro")
    if isinstance(altitude, (int, float)) and altitude > 0:
        lines.append(f"Altitude {round(altitude, -2):,.0f} feet")
    minutes = aircraft.get("_duration_min")
    if minutes:
        lines.append(f"Code active for {minutes} minute{'' if minutes == 1 else 's'}")
    if aircraft.get("_ending"):   # without the codes in brackets
        lines.append(re.sub(r" \([^)]*\)", "", ascii_text(aircraft["_ending"]))
                     .replace(" min ", " minutes ").replace(" h ", " hours "))
        lines[-1] = re.sub(r"\b1 (hour|minute)s", r"1 \1", lines[-1]).replace(" 00 minutes", "")
    lines.append("Transponder signal only. Incident not confirmed")
    return ". ".join(lines) + "."


def available() -> bool:
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        return False
    model = os.getenv("PIPER_MODEL")
    if model:  # chosen on purpose: if it is missing, stay silent instead of using another voice
        return Path(model).is_file() and Path(model + ".json").is_file()
    return bool(shutil.which("say"))


def speech_command(words: Path, output: Path) -> list[str]:
    model = os.getenv("PIPER_MODEL")
    if model:
        return [os.getenv("PIPER_PYTHON") or sys.executable, "-m", "piper_tts", "-m", model, "-i", str(words),
                "-f", str(output), "--length-scale", PIPER_PACE, "--sentence-silence", "0.18"]
    return ["say", "-v", os.getenv("REEL_VOICE", "Daniel"), "-r", str(WORDS_PER_MINUTE),
            "-f", str(words), "-o", str(output)]


def seconds(audio: Path) -> float:
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                 str(audio)], check=True, capture_output=True, text=True).stdout)


def _speak(command: list[str], attempts: int = 3) -> None:
    """Run the voice program; `say` normally takes a second or two but sometimes hangs for good."""
    for attempt in range(1, attempts + 1):
        try:
            subprocess.run(command, check=True, capture_output=True, timeout=30)
            return
        except subprocess.TimeoutExpired:
            if attempt == attempts:
                raise


def record(text: str, folder: Path) -> Path:
    """WAV of `text` as heard on an aircraft radio, with the key click before and after."""
    words, radio = folder / "words.txt", folder / "radio.wav"
    dry = folder / ("dry.wav" if os.getenv("PIPER_MODEL") else "dry.aiff")
    words.write_text(text)
    _speak(speech_command(words, dry))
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
