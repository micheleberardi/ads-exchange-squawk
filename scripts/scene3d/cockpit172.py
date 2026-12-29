"""Cessna 172 cockpit at dusk with its pilot; the KT 76A transponder shows an emergency code.

blender -b --python scripts/scene3d/cockpit172.py -- out=FOLDER code=7700
Models: FlightGear c172p and fgdata (GPL-2.0).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
import flightgear
import people

args = arguments()
code = args.get("code", "7700")
scene = new_scene()
sky(HORIZON, MIDDLE, TOP, 0.9)
sheet = clouds(tuple(0.75 * c for c in HORIZON), z=-60, white=(0.46, 0.53, 0.72), size=2400, cells=500)
for f in (0, scene.frame_end + 1):
    sheet.location.x = -30 * f / FPS
    sheet.keyframe_insert("location", index=0, frame=f)
deck = empty("Deck")
deck.rotation_euler.z = pi                           # nose to +X
root = os.path.abspath(f"{MODELS}/c172")
parts = flightgear.load(f"{root}/Models/c172p.xml", root, deck, skip=("c172sp-panel", "chock"), hide=("Propeller", "Dial1", "RightYoke", "YokeCordRight"),
                        state={"engines/active-engine/rpm": 2400, "sim/current-view/internal": 1})
people.pilot_172(deck, 0.55)
flightgear.backlight(bpy.data.materials, {os.path.basename(i.filepath) for i in bpy.data.images if "Instruments" in i.filepath}, 0.8)

face = empty("Face", (0.3462, -0.137, -0.1528))      # the window with the four digits
face.rotation_euler = (pi / 2, 0, -pi / 2)
box("Drum", (0, 0, -0.0006), (0.100, 0.0125, 0.0006), material("Screen", (0.004, 0.005, 0.006), rough=0.3), parent=face)
emergency_code(face, code, [(-0.0405 + 0.027 * i, 0) for i in range(4)], 0.0122)

area("Dusk", (1.0, 0, 0.75), (0, 0, 0), 0.9, (1.0, 0.62, 0.42), 2)
area("Dome", (-0.10, 0, 0.24), (0.4, 0, -0.08), 0.2, (0.80, 0.87, 1.0), 1.0)
area("Crew", (-0.80, -0.12, 0.40), (-0.15, 0.24, 0.10), 0.30, (0.90, 0.92, 1.0), 2.6)
pulse([(area("RedA", (0.0, 0.10, 0.10), (0.34, -0.12, -0.13), 0.2, (1, 0, 0), 0), 1.6)], code)


def pose(t):
    """From the back seat, past the pilot's shoulder and down to the radios."""
    k, slow = ease((t - 0.3) / 2.1), ease((t - 1.7) / 3.3)
    where = between((-1.02, -0.06, 0.31), (0.105 + 0.02 * slow, -0.137, -0.090), k)
    return where, between((0.36, 0.05, 0.03), (0.341, -0.137, -0.176), ease((t - 0.2) / 2.0)), radians(0.5 * sin(t * 1.7))


camera(pose, lens=lambda t: 19 + 5 * ease((t - 0.6) / 1.6))
render(args)
