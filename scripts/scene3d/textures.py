"""Pictures for the cockpit screens: generic instruments, made-up values, no real aircraft's data.

python scripts/scene3d/textures.py FOLDER      (project Python: needs Pillow)
"""
from math import cos, radians, sin
from pathlib import Path
import sys

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from map_image import mono

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
S = 1024
GREEN, CYAN, WHITE, MAGENTA, AMBER = "#35F08A", "#4FD8FF", "#E9F2FA", "#F06BE8", "#FFB547"


def screen():
    image = Image.new("RGB", (S, S), "#04070B")
    return image, ImageDraw.Draw(image)


# Attitude, speed and height
im, d = screen()
d.rounded_rectangle((250, 170, 770, 760), 60, fill="#1E66C8")
d.rounded_rectangle((250, 465, 770, 760), 60, fill="#7A4A1E")
d.rectangle((250, 465, 770, 640), fill="#7A4A1E")
d.line((250, 465, 770, 465), fill=WHITE, width=6)
for k in range(1, 5):
    for s in (1, -1):
        w = 90 if k % 2 == 0 else 45
        d.line((510 - w, 465 - s * k * 55, 510 + w, 465 - s * k * 55), fill=WHITE, width=5)
d.line((330, 465, 440, 465, 440, 490), fill=AMBER, width=14)
d.line((690, 465, 580, 465, 580, 490), fill=AMBER, width=14)
d.rectangle((500, 455, 520, 475), fill=AMBER)
for x0, x1, base, step in ((60, 215, 280, 10), (805, 975, 330, 1)):
    d.rectangle((x0, 170, x1, 760), fill="#141C26")
    for k in range(7):
        y = 210 + k * 85
        d.text((x0 + 18, y - 22), str(base + (3 - k) * step), font=mono(40), fill=WHITE)
        d.line((x1 - 20, y, x1, y), fill=WHITE, width=4)
    d.rectangle((x0 - 10, 425, x1 + 10, 505), fill="#04070B", outline=WHITE, width=5)
    d.text((x0 + 16, 434), str(base), font=mono(50), fill=GREEN)
d.arc((260, 820, 760, 1320), 200, 340, fill=WHITE, width=6)
for k in range(-6, 7):
    a = radians(-90 + k * 11)
    d.line((510 + 250 * cos(a), 1070 + 250 * sin(a), 510 + 222 * cos(a), 1070 + 222 * sin(a)), fill=WHITE, width=5)
for i, t in enumerate(("SPD", "LNAV", "VNAV")):
    d.text((270 + i * 175, 80), t, font=mono(46), fill=GREEN)
im.save(out / "pfd.png")

# Route display
im, d = screen()
cx, cy = 512, 800
for r in (230, 420, 610):
    d.arc((cx - r, cy - r, cx + r, cy + r), 205, 335, fill="#8FA6BC" if r < 600 else WHITE, width=5)
for k in range(-12, 13):
    a = radians(-90 + k * 5)
    d.line((cx + 610 * cos(a), cy + 610 * sin(a), cx + (570 if k % 2 == 0 else 590) * cos(a), cy + (570 if k % 2 == 0 else 590) * sin(a)), fill=WHITE, width=5)
d.line((512, 780, 500, 560, 590, 380, 560, 200), fill=MAGENTA, width=10, joint="curve")
for x, y in ((500, 560), (590, 380)):
    d.polygon([(x, y - 22), (x + 22, y), (x, y + 22), (x - 22, y)], outline=CYAN, fill="#04070B", width=6)
d.polygon([(512, 770), (550, 860), (474, 860)], outline=WHITE, width=7)
d.text((40, 40), "GS 440", font=mono(46), fill=WHITE)
d.text((790, 40), "TRK UP", font=mono(46), fill=GREEN)
im.save(out / "nav.png")

# Engines
im, d = screen()
for col, x in enumerate((270, 640)):
    for row, (y, name, value, part) in enumerate(((210, "N1", "87.4", .78), (480, "EGT", "612", .62))):
        d.arc((x - 110, y - 110, x + 110, y + 110), 0, 215, fill="#8FA6BC", width=8)
        d.pieslice((x - 96, y - 96, x + 96, y + 96), 0, 215 * part, fill="#26384A")
        a = radians(215 * part)
        d.line((x, y, x + 108 * cos(a), y + 108 * sin(a)), fill=WHITE, width=9)
        d.rectangle((x + 5, y - 90, x + 150, y - 28), outline=WHITE, width=4)
        d.text((x + 16, y - 86), value, font=mono(44), fill=GREEN)
        if col == 0:
            d.text((445, y - 20), name, font=mono(40), fill=CYAN)
for i, (n, v) in enumerate((("N2", "92.1  92.0"), ("FF", "1.18  1.17"), ("OIL", " 48    47"), ("FUEL", "4.2 TONS"))):
    d.text((180, 640 + i * 78), n, font=mono(46), fill=CYAN)
    d.text((430, 640 + i * 78), v, font=mono(46), fill=GREEN)
im.save(out / "engine.png")

# Systems page
im, d = screen()
d.text((330, 50), "HYDRAULICS", font=mono(54), fill=WHITE)
for x, n in ((230, "A"), (512, "STBY"), (794, "B")):
    d.line((x, 260, x, 760), fill=GREEN, width=12)
    d.rounded_rectangle((x - 80, 760, x + 80, 900), 18, outline=GREEN, width=8)
    d.text((x - 24 * len(n) / 1.6, 800), n, font=mono(48), fill=WHITE)
    d.ellipse((x - 48, 440, x + 48, 536), outline=GREEN, width=8, fill="#04070B")
    d.text((x - 68, 180), "3000", font=mono(52), fill=GREEN)
im.save(out / "system.png")

# Flight computer page
im, d = screen()
for y, t, c in ((40, "ACT ECON CRZ", WHITE), (170, "CRZ ALT", CYAN), (235, "FL330", GREEN), (345, "TGT SPD", CYAN), (410, ".785", GREEN),
                (520, "TURB N1", CYAN), (585, "88.1/ 88.1%", GREEN), (695, "FUEL AT DEST", CYAN), (760, "3.1", GREEN), (900, "<CLB", WHITE)):
    d.text((60, y), t, font=mono(64), fill=c)
d.text((760, 900), "DES>", font=mono(64), fill=WHITE)
im.save(out / "cdu.png")
