"""Boeing 737-800 in plain white above the clouds at dusk. Model: FlightGear 737-800YV (GPL-2.0).

blender -b --python scripts/scene3d/airliner.py -- out=FOLDER      (from the project folder)
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
import flightgear

args = arguments()
scene = new_scene()
craft = empty("Craft")
turn = empty("Turn")
turn.rotation_euler.z, turn.parent = pi, craft      # FlightGear's nose points to -X
root = os.path.abspath(f"{MODELS}/b738")
parts = flightgear.load(f"{root}/Models/737-800.xml", root, turn, skip=("cockpit.xml", "NoseGear.xml"),
                        hide=("mgl", "mgr", "mgouter", "lhmg", "rhmg", "sidestrut", "Tires", "Bearing", "lhdrag", "rhdrag"),
                        swap={"737-800.png": f"{root}/Models/Liveries-800/blnk.png"}, state={"sim/model/livery/newwinglets": 1})
glass = material("CockpitGlass", (0.010, 0.013, 0.018), rough=0.06)
cabin = material("CabinWindow", (1.0, 0.70, 0.38), rough=0.3, glow=2.0)
for part in parts:
    for prefix, mat in (("windows.ext", glass), ("rearwindows", cabin)):
        if part["part"].startswith(prefix):
            part.data.materials.clear()
            part.data.materials.append(mat)
for mat in bpy.data.materials:
    if mat.name.startswith(("blnk", "newwings", "HorzStab", "Fairing")):
        shader(mat)["Roughness"].default_value = 0.30
        for link in list(mat.node_tree.links):       # paint is opaque whatever the picture's alpha
            if link.to_socket.name == "Alpha":
                mat.node_tree.links.remove(link)
for name, where, color, power, blink in (
        ("Port", (-3.60, 17.05, 1.06), (1, .03, .02), 60, None), ("Starboard", (-3.60, -17.05, 1.06), (.02, 1, .2), 60, None),
        ("StrobeL", (-3.75, 17.05, 1.06), (1, 1, 1), 260, (38, 2, 20)), ("StrobeR", (-3.75, -17.05, 1.06), (1, 1, 1), 260, (38, 2, 20)),
        ("Beacon", (0, 0, 2.60), (1, .04, .02), 120, (34, 4, 6))):
    lamp(craft, name, where, color, power, blink)
fly(craft, 55)


def pose(t):
    """Orbit from the front quarter, then dive towards the windscreen."""
    k, push = ease(t / 4.2), ease((t - 3.0) / 2.0)
    a, dist = radians(50 - 26 * k), 76 - 22 * k
    where = between((2 + dist * cos(a), dist * sin(a), 25 - 12 * k), (23.4, 2.3, 3.0), push)
    return where, between((1.0, 0, 1.6), (16.3, 0.10, 0.35), push), radians(-9) * (1 - push)


camera(pose, lens=38, near=0.1, shift=RAISE)
render(args)
