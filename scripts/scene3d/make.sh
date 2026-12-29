#!/bin/sh
# Make the 3D clips for reel3d.py in data/scene3d. Needs Blender 5, ffmpeg and git.
#
#   sh scripts/scene3d/make.sh                      every clip (about 20 minutes on an M4 Pro)
#   sh scripts/scene3d/make.sh airliner cessna      only these
#
# The aircraft are FlightGear's 737-800YV and c172p, the pilots its walker figures, all GPL-2.0. They are downloaded once to
# data/models3d (about 250 MB) and stay out of this repository; only the videos are published.
set -eu
cd "$(dirname "$0")/../.."
BLENDER=${BLENDER:-/Applications/Blender.app/Contents/MacOS/Blender}
WORK=$(mktemp -d); trap 'rm -rf "$WORK"' EXIT
mkdir -p data/scene3d data/models3d

model() { # folder, repository, commit
    [ -d "data/models3d/$1/Models" ] && return
    echo "Downloading $2"
    git -c core.hooksPath=/dev/null clone -q --filter=blob:none --no-checkout "https://github.com/$2.git" "$WORK/$1"
    printf '%s\n' '/Models/*' '!/Models/Services/' '!/Models/Effects/damage/' /LICENSE '/T[Hh][Aa][Nn][Kk][Ss]' |
        git -C "$WORK/$1" sparse-checkout set --no-cone --stdin
    git -C "$WORK/$1" -c core.hooksPath=/dev/null checkout -q "$3"
    rm -rf "$WORK/$1/.git"
    mv "$WORK/$1" "data/models3d/$1"
}
model b738 YV3399/737-800YV 66ae50b
model c172 c172p-team/c172p 2bc7d18

if [ ! -d data/models3d/human ]; then
    echo "Downloading the pilots"
    from=https://gitlab.com/flightgear/fgdata/-/raw/b140547dddd53243de738ca34156a41af9516a3a
    mkdir -p "$WORK/human/outfit" "$WORK/human/equipment"
    for file in waldo.ac waldo.png waldo_hair.png amelia.ac amelia.png hair.png equipment/headset.ac equipment/headset.png \
        outfit/airliner-m.ac outfit/airliner-f.ac outfit/airliner.png outfit/default-2.png; do
        curl -sSf "$from/Aircraft/Generic/Human/Models/$file" -o "$WORK/human/$file"
    done
    curl -sSf "$from/LICENSE.md" -o "$WORK/human/LICENSE.md"
    mv "$WORK/human" data/models3d/human
fi

.venv/bin/python scripts/scene3d/textures.py "$WORK/textures"
[ $# -gt 0 ] || set -- airliner cessna cockpit737-7700 cockpit737-7600 cockpit172-7700 cockpit172-7600
for name in "$@"; do
    echo "Rendering $name"
    mkdir "$WORK/$name"
    "$BLENDER" -b --factory-startup --python-exit-code 1 --python "scripts/scene3d/${name%%-*}.py" -- \
        out="$WORK/$name" textures="$WORK/textures" code="${name##*-}" samples=32 >"$WORK/$name.log" 2>&1 ||
        { tail -20 "$WORK/$name.log"; exit 1; }
    sh scripts/scene3d/encode.sh "$WORK/$name" "data/scene3d/$name.mp4"
done
