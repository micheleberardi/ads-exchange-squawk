"""Cessna 172 above the clouds at dusk. Models: FlightGear c172p and fgdata (GPL-2.0).

blender -b --python scripts/scene3d/cessna.py -- out=FOLDER      (from the project folder)
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
import flightgear
import people

args = arguments()
scene = new_scene()
craft, turn = empty("Craft"), empty("Turn")
turn.rotation_euler.z, turn.parent = pi, craft
root = os.path.abspath(f"{MODELS}/c172")
parts = flightgear.load(f"{root}/Models/c172p.xml", root, turn, skip=("c172sp-panel", "chock"), state={"engines/active-engine/rpm": 2400},
                hide=("Propeller",))
people.pilot_172(turn, 99)
glass = material("CabinGlass", (.012, .017, .024), rough=.05)     # instead of the simulator's green tint
glass.surface_render_method = "BLENDED"
shader(glass)["Alpha"].default_value = .62
for part in parts:
    if part["part"].startswith(("glas", "leftwindow", "rightwindow")):
        part.data.materials.clear()
        part.data.materials.append(glass)
spinning_disc(craft, (2.06, 0, -0.27), 0.95, (0, pi / 2, 0), 0, material("Blade", (0.02, 0.02, 0.025)), 0.11, 47)
for name, where, color, power, blink in (
        ("Port", (-.11, 5.66, .54), (1, .03, .02), 60, None), ("Starboard", (-.11, -5.66, .54), (.02, 1, .2), 60, None),
        ("StrobeL", (-.18, 5.66, .54), (1, 1, 1), 260, (38, 2, 20)), ("StrobeR", (-.18, -5.66, .54), (1, 1, 1), 260, (38, 2, 20))):
    lamp(craft, name, where, color, power, blink, radius=.04)
fly(craft, 32)
camera(approach(17.5, 52, (24, (3.2, 1.55, .85)), ((-.8, 0, -.1), (.35, .10, .12)), 6.5), lens=38, near=.05, shift=RAISE)
render(args)
