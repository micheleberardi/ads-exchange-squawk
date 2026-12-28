#!/bin/sh
# Install the free narration voice for reels (Piper + en_US-norman-medium, public-domain
# recordings) in data/voice, apart from the program's own Python, and set it in .env.
# About 130 MB. Run it in the project folder; running it again is harmless.
#
# Debian/Ubuntu, once:  apt install ffmpeg python3-venv
set -eu
fail() { echo "STOP: $1" >&2; exit 1; }

main() {
case "$0" in *install-voice.sh) cd "$(dirname "$0")/.." ;; esac
[ -f voice.py ] || fail "run this in the project folder, after updating it"
ROOT=$(pwd)
DIR=$ROOT/data/voice
MODEL=$DIR/en_US-norman-medium.onnx
URL=https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/norman/medium/en_US-norman-medium.onnx
SHA256=b9739443232a80a59c7d18810dd856899bf16a7964725f5ab81ea49b1351cb71
BASE_PYTHON=${BASE_PYTHON:-python3}

for tool in ffmpeg ffprobe curl "$BASE_PYTHON"; do
    command -v "$tool" >/dev/null || fail "$tool is missing (Debian/Ubuntu: apt install ffmpeg curl python3-venv)"
done
mkdir -p "$DIR"

verified() {
    [ -f "$1" ] && "$BASE_PYTHON" -c 'import hashlib, sys
sys.exit(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest() != sys.argv[2])' "$1" "$SHA256"
}
if ! verified "$MODEL"; then
    echo "Downloading the voice (64 MB)"
    curl -fL --retry 3 -sS -o "$MODEL.part" "$URL"
    verified "$MODEL.part" || fail "the voice file is damaged or has changed; nothing installed"
    mv "$MODEL.part" "$MODEL"
fi
[ -s "$MODEL.json" ] || curl -fL --retry 3 -sS -o "$MODEL.json" "$URL.json"

if [ ! -x "$DIR/env/bin/python" ] || ! "$DIR/env/bin/python" -m piper_tts --version >/dev/null 2>&1; then
    echo "Installing Piper"
    rm -rf "$DIR/env"
    "$BASE_PYTHON" -m venv "$DIR/env" || fail "could not create a Python environment (Debian/Ubuntu: apt install python3-venv)"
    "$DIR/env/bin/python" -m pip install -q --disable-pip-version-check --only-binary=:all: "piper-tts==1.9.3"
fi

echo "Radio check." > "$DIR/check.txt"
"$DIR/env/bin/python" -m piper_tts -m "$MODEL" -i "$DIR/check.txt" -f "$DIR/check.wav"
[ -s "$DIR/check.wav" ] || fail "Piper made no sound file"
rm -f "$DIR/check.txt" "$DIR/check.wav"

# Settings come last, so .env only ever names a voice that works. Other lines are kept.
"$BASE_PYTHON" - "$MODEL" "$DIR/env/bin/python" <<'PY'
import os, pathlib, sys
env = pathlib.Path(".env")
if not env.exists():
    env.touch(0o600)
values = {"PIPER_MODEL": sys.argv[1], "PIPER_PYTHON": sys.argv[2]}
lines = [line for line in env.read_text().splitlines() if line.split("=")[0].strip() not in values]
part = pathlib.Path(".env.part")
part.touch(0o600)
part.write_text("\n".join(lines + [f"{k}='{v}'" for k, v in values.items()]) + "\n")
info = env.stat()
os.chmod(part, info.st_mode & 0o777)
if os.geteuid() == 0:
    os.chown(part, info.st_uid, info.st_gid)
part.replace(env)
PY
echo "Voice ready. Try it: python3 reel.py --demo data/reels/demo.mp4"
}

main "$@"
