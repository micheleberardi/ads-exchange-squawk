"""737-800 flight deck at dusk with its two pilots; the transponder shows an emergency code.

blender -b --python scripts/scene3d/cockpit737.py -- out=FOLDER textures=FOLDER code=7700
The pilots are generic and only look down: the received data says a code was sent, not what the crew did.
Models: FlightGear 737-800YV and fgdata (GPL-2.0).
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
    sheet.location.y = -45 * f / FPS
    sheet.keyframe_insert("location", index=1, frame=f)
deck = empty("Deck")
deck.rotation_euler.z = -pi / 2                      # nose to +Y
root = os.path.abspath(f"{MODELS}/b738")
parts = flightgear.load(f"{root}/Models/cockpit.xml", root, deck, hide=("Off",), state={"sim/yokes-visible": 1})
people.crew_737(deck, 0.55)
screens = {"pfdScreen": "pfd", "ndScreen": "nav", "upperEICAS": "engine", "lowerEICAS": "system", "CDuscreen": "cdu"}
for part in parts:
    for prefix, picture in screens.items():
        if part["part"].startswith(prefix):
            part.data.materials.clear()
            part.data.materials.append(bpy.data.materials.get(picture) or material(
                picture, rough=0.2, glow=1.3, image=os.path.join(args["textures"], picture + ".png")))
flightgear.backlight(bpy.data.materials, {"737-panel.png", "pedestaltexture.png", "pedestal.png", "Overhead.png", "cent-panel.png",
                     "autopilot-pnl-lettering.png", "autopilot-pnl.png", "EFIS-lettering.png", "EFIS.png", "vol.png"}, 0.75)
flightgear.backlight(bpy.data.materials, {"digits2.png"}, 2.0, color=(1.0, 0.75, 0.5), low=0.25, high=0.6)

# Our own digits over the "ATC 1 0000" window
window = empty("Window", (-0.0265, -1.2123, 0.5534))
box("Glass", (0, 0, 0), (0.0385, 0.0250, 0.0006), material("Screen", (0.003, 0.005, 0.007), rough=0.12), parent=window)
face = empty("Face", (0, 0, 0.0003))
face.parent = window
emergency_code(face, code, [(-0.0117 + 0.0078 * i, -0.0032) for i in range(4)], 0.0122)
curve = bpy.data.curves.new("Atc", "FONT")
curve.body, curve.size, curve.font = "ATC 1", 0.0050, bpy.data.fonts[0]
curve.materials.append(material("AtcLabel", (0.75, 0.93, 1.0), glow=1.4))
atc = bpy.data.objects.new("Atc", curve)
bpy.context.collection.objects.link(atc)
atc.location, atc.parent = (-0.0160, 0.0062, 0.0004), face

area("Dusk", (0, 0.9, 1.75), (0, -0.8, 0.8), 1.2, (1.0, 0.60, 0.40), 4)
area("Dome", (0, -1.75, 1.60), (0, -0.7, 0.6), 0.4, (0.70, 0.80, 1.0), 4.0)
area("Map", (0.22, -1.15, 1.30), (0, -1.15, 0.55), 0.12, (1.0, 0.90, 0.76), 0.9)
area("Crew", (0, -2.35, 1.72), (0, -1.2, 0.95), 0.9, (0.86, 0.90, 1.0), 7)
pulse([(area("RedA", (-0.30, -0.95, 1.05), (0, -1.2, 0.55), 0.25, (1, 0, 0), 0), 2.6),
       (area("RedB", (0, -1.7, 1.55), (0, -0.5, 0.8), 0.5, (1, 0, 0), 0), 6)], code)


def pose(t):
    """From behind the two pilots, between them and down to the transponder, then a slow push."""
    k, slow = ease((t - 0.3) / 2.1), ease((t - 1.7) / 3.3)
    where = between((0.0, -2.95, 1.36), (-0.0265, -1.335, 0.775 - 0.035 * slow), k)
    where[2] += 0.10 * sin(pi * k)
    return where, between((0, -0.45, 0.94), (-0.0265, -1.238, 0.553), ease((t - 0.2) / 2.0)), radians(0.5 * sin(t * 1.7))


camera(pose, lens=lambda t: 24 + 3 * ease((t - 0.6) / 1.6))
render(args)
