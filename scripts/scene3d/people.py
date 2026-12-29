"""Seated pilots for the cockpit scenes, from FlightGear's walker figures (GPL-2.0).

The figures come as separate parts with outstretched arms. Here every part follows a small skeleton,
with the joints blended so sleeves and trousers bend instead of coming apart.
Coordinates are FlightGear's: x aft, y right, z up; the origin is the middle of the pelvis.
"""
import os
from math import radians

import bpy
import numpy as np

import flightgear
from common import MODELS, material

# Where the figures bend, standing with the arms out. Both figures share these.
JOINTS = {"hip": (0, 0, 0.05), "chest": (0, 0, 0.13), "head": (0.015, 0, 0.585)}
CHILD = {"chest": ("hip", 0.09), "head": ("chest", 0.035)}   # bone -> what it hangs from, and how soft the joint is
for _s, _k in (("L", -1), ("R", 1)):
    JOINTS.update({f"arm1.{_s}": (0.050, .155 * _k, .490), f"arm2.{_s}": (0.062, .440 * _k, .495), f"hand.{_s}": (0.055, .685 * _k, .490),
                   f"leg1.{_s}": (0, .085 * _k, -.030), f"leg2.{_s}": (0.020, .110 * _k, -.385), f"foot.{_s}": (0.080, .120 * _k, -.860)})
    CHILD.update({f"arm1.{_s}": ("chest", .075), f"arm2.{_s}": (f"arm1.{_s}", .055), f"hand.{_s}": (f"arm2.{_s}", .02),
                  f"leg1.{_s}": ("hip", .09), f"leg2.{_s}": (f"leg1.{_s}", .07), f"foot.{_s}": (f"leg2.{_s}", .03)})
JOINTS = {k: np.array(v, float) for k, v in JOINTS.items()}
ALONG = {"chest": (0, 0, 1), "head": (0, 0, 1)}              # which way each bone runs at rest
for _s, _k in (("L", -1), ("R", 1)):
    ALONG.update({f"arm1.{_s}": (0, _k, 0), f"arm2.{_s}": (0, _k, 0), f"hand.{_s}": (0, _k, 0),
                  f"leg1.{_s}": (0, 0, -1), f"leg2.{_s}": (0, 0, -1), f"foot.{_s}": (0, 0, -1)})


def _unit(v):
    return v / np.linalg.norm(v)


def _frame(along, side):
    """Turning matrix whose first axis is `along` and whose second leans towards `side`."""
    a = _unit(np.asarray(along, float))
    b = _unit(np.asarray(side, float) - a * np.dot(a, side))
    return np.array([a, b, np.cross(a, b)]).T


def _turn(axis, degrees):
    a, (x, y, z) = radians(degrees), axis
    k = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]], float)
    return np.eye(3) + np.sin(a) * k + (1 - np.cos(a)) * k @ k


def _bend(start, end, upper, lower, pole):
    """Elbow or knee between two points, bending towards `pole`; `end` moves closer when out of reach."""
    gap = end - start
    far = min(np.linalg.norm(gap), (upper + lower) * 0.995)
    way = _unit(gap)
    along = (upper ** 2 - lower ** 2 + far ** 2) / (2 * far)
    out = np.asarray(pole, float) - way * np.dot(way, pole)
    return start + way * along + _unit(out) * max(0, upper ** 2 - along ** 2) ** .5, start + way * far


def skeleton(pose):
    """{bone: (turning matrix, where its joint is)} for a pose:

    at, lean (degrees back), head (turn right, nod down), hands {L, R}: (wrist, fingers towards, palm towards),
    feet {L, R}: ankle, elbows and knees: which way they point.
    """
    at, out = np.array(pose["at"], float), {}
    lean = _turn((0, 1, 0), pose.get("lean", 8))
    out["hip"] = (_turn((0, 1, 0), pose.get("lean", 8) * 0.6), at + JOINTS["hip"])
    chest = _turn((0, 0, 1), -pose.get("twist", 0)) @ lean
    spot = lambda bone, turn, base, joint: joint + turn @ (JOINTS[bone] - JOINTS[base])
    out["chest"] = (chest, spot("chest", *(out["hip"][0], "hip", out["hip"][1])))
    turn, nod = pose.get("head", (0, 0))
    out["head"] = (_turn((0, 0, 1), -turn) @ _turn((0, 1, 0), -nod), spot("head", chest, "chest", out["chest"][1]))
    for s, k in (("L", -1), ("R", 1)):
        arm1, arm2, hand = f"arm1.{s}", f"arm2.{s}", f"hand.{s}"
        shoulder = spot(arm1, chest, "chest", out["chest"][1])
        wrist, fingers, palm = pose["hands"][s]
        long1, long2 = (np.linalg.norm(JOINTS[b] - JOINTS[a]) for a, b in ((arm1, arm2), (arm2, hand)))
        elbow, wrist = _bend(shoulder, np.array(wrist, float), long1, long2, pose.get("elbows", {}).get(s, (0.3, .5 * k, -1)))
        # At rest the arm runs sideways with the palm down and the thumb forward.
        rest = _frame((0, k, 0), (0, 0, -1))
        down = np.cross(elbow - shoulder, wrist - elbow) * k
        inner = np.cross(down, elbow - shoulder) if np.linalg.norm(down) > 1e-6 else np.array((0, 0, -1.0))
        out[arm1] = (_frame(elbow - shoulder, -np.array((.6, 0, 1.0))) @ rest.T, shoulder)
        half = _unit(_unit(np.array(palm, float)) + _unit(-np.array((.6, 0, 1.0))))
        out[arm2] = (_frame(wrist - elbow, half) @ rest.T, elbow)
        out[hand] = (_frame(fingers, palm) @ rest.T, wrist)
        leg1, leg2, foot = f"leg1.{s}", f"leg2.{s}", f"foot.{s}"
        hip = spot(leg1, out["hip"][0], "hip", out["hip"][1])
        long1, long2 = (np.linalg.norm(JOINTS[b] - JOINTS[a]) for a, b in ((leg1, leg2), (leg2, foot)))
        knee, ankle = _bend(hip, np.array(pose["feet"][s], float), long1, long2, pose.get("knees", {}).get(s, (-.3, .25 * k, 1)))
        for bone, a, b, start, end in ((leg1, leg1, leg2, hip, knee), (leg2, leg2, foot, knee, ankle)):
            # The front of the leg faces forward when standing, and up or forward when seated.
            front = (0, 0, 1) if bone == leg1 else (-1, 0, .2)
            out[bone] = (_frame(end - start, front) @ _frame(JOINTS[b] - JOINTS[a], (-1, 0, 0)).T, start)
        out[foot] = (_turn((0, 1, 0), pose.get("toes", 12)), ankle)
    return out


def _weights(verts, bone):
    """Share of each bone for the points of a part, softened around the joints it touches."""
    share = {bone: np.ones(len(verts))}
    near = [(c, p, r) for c, (p, r) in CHILD.items() if bone in (c, p)]
    for child, parent, soft in near:
        gap = verts - JOINTS[child]
        s = np.clip((gap @ np.array(ALONG[child], float) / soft + 1) / 2, 0, 1)
        s = s * s * (3 - 2 * s)
        if bone == parent:                                   # only what is around that joint, not the other leg
            close = np.linalg.norm(gap, axis=1) < soft * 2.2
            s = np.where(close, s, 0)
            share[child] = s * share[bone]
            share[bone] = share[bone] * (1 - s)
        else:
            share[parent] = share[bone] * (1 - s)
            share[bone] = share[bone] * s
    return share


def _posed(parts, bones):
    done = []
    for verts, share in parts:
        out = np.zeros_like(verts)
        for bone, w in share.items():
            turn, where = bones[bone]
            out += w[:, None] * ((verts - JOINTS[bone]) @ turn.T + where)
        done.append(out)
    return np.concatenate(done)


def _cloth(m):
    """Skin and cloth: matt, and less orange than the simulator's textures."""
    if m.get("cloth"):
        return
    m["cloth"] = True
    nodes, links = m.node_tree.nodes, m.node_tree.links
    b = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
    b.inputs["Roughness"].default_value = 0.72
    color, tone = b.inputs["Base Color"], nodes.new("ShaderNodeHueSaturation")
    tone.inputs["Saturation"].default_value, tone.inputs["Value"].default_value = 0.68, 0.92
    if color.links:
        links.new(color.links[0].from_socket, tone.inputs["Color"])
    else:
        tone.inputs["Color"].default_value = color.default_value
    links.new(tone.outputs["Color"], color)


def _epaulettes(parts, faces, stripes):
    """Two dark tabs lying on the shoulders, with gold stripes near the sleeve: (points, [(corners, gold)])."""
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    body = BVHTree.FromPolygons([tuple(p) for part in parts for p in part[0]], faces)
    rows, made = 40, []
    for k in (-1, 1):
        points = []
        for i in range(rows + 1):
            for j in range(5):
                x, y = 0.020 + 0.0125 * j, (0.092 + 0.098 * i / rows) * k
                hit = body.ray_cast(Vector((x, y, 0.75)), Vector((0, 0, -1)))[0]
                points.append((x, y, (hit.z if hit else 0.52) + (0.007 if 0 < j < 4 else 0.003)))
        gold = lambda i: 0 <= (at := rows - 5 - i) < stripes * 6 and at % 6 < 3
        made.append((np.array(points), [((i * 5 + j, i * 5 + j + 1, (i + 1) * 5 + j + 1, (i + 1) * 5 + j), gold(i))
                                        for i in range(rows) for j in range(4)]))
    return made


def hold(grip, fingers, palm):
    """Where the wrist goes for a closed hand around `grip`."""
    return tuple(np.array(grip, float) - 0.078 * _unit(np.array(fingers, float)) - 0.026 * _unit(np.array(palm, float))), fingers, palm


def looks(pose, *heads):
    """The same pose with the head turned to each of these (right, down) angles."""
    return [{**pose, "head": h} for h in heads]


def crew_737(deck, glance):
    """Captain and first officer at the controls; at `glance` seconds both look down at the pedestal (99: never)."""
    for name, y, woman, turn, stripes, yoke in (("Captain", -.517, False, 1, 4, (.847, -.539, .900)),
                                                ("FirstOfficer", .517, True, -1, 3, (.835, .495, .905))):
        horn = lambda k: hold((yoke[0], yoke[1] + .150 * k, yoke[2]), (-1, -.25 * k, .05), (-.15, -k, 0))
        pose = {"at": (1.33, y, .565), "lean": 9, "hands": {"L": horn(-1), "R": horn(1)},
                "feet": {"L": (.58, y - .12, .37), "R": (.58, y + .12, .37)}, "toes": 35}
        pilot(name, deck, looks(pose, (0, 4), (17 * turn, 14), (34 * turn, 26)), woman,
              keys=((glance, 0), (glance + .3, 1), (glance + .6, 2)), stripes=stripes)


def pilot_172(deck, glance):
    """One pilot in the left seat, in a plain shirt: no uniform, no stripes."""
    horn = lambda k: hold((-.215, -.222 + .118 * k, -.075), (-1, -.25 * k, .05), (-.15, -k, 0))
    pose = {"at": (.21, -.24, -.36), "lean": 8, "hands": {"L": horn(-1), "R": horn(1)},
            "feet": {"L": (-.50, -.34, -.55), "R": (-.50, -.14, -.55)}, "toes": 30}
    pilot("Pilot", deck, looks(pose, (0, 4), (16, 13), (32, 24)),
          keys=((glance, 0), (glance + .3, 1), (glance + .6, 2)))


def pilot(name, parent, poses, woman=False, keys=(), stripes=0):
    """A seated figure; `poses` are its key poses and `keys` [(second, which pose)] moves between them."""
    folder, sex = f"{MODELS}/human", "f" if woman else "m"
    files = [("amelia" if woman else "waldo", (0, 0, 0)), (f"outfit/airliner-{sex}", (0, 0, 0)),
             ("equipment/headset", (-.012, 0, .118))]
    hands = ("grip.L", "grip.R")
    parts, faces, uvs, slots, mats, count = [], [], [], [], [], 0
    black = bpy.data.materials.get("Headset") or material("Headset", (0.018, 0.019, 0.022), rough=0.38)
    for file, shift in files:
        found, materials = flightgear.read_ac(f"{folder}/{file}.ac")
        for part, texture, verts, surfs, above in found:
            side = part[-1] if part[-2:] in (".L", ".R") else ""
            if part == "hathair":
                continue
            if above and above[-1].startswith("arm2") and part not in hands:
                continue
            if file.startswith(("amelia", "waldo", "equipment")):
                bone = "head"
            elif part in hands:
                bone = f"hand.{side}"
            else:
                stem = part.removesuffix(".001") if part.startswith("arm") else part
                bone = stem if stem in JOINTS else "chest" if part.startswith(("chest", "collar")) else "hip"
            points = np.array(verts, float) + shift
            parts.append((points, _weights(points, bone)))
            for mat, _, refs, uv in surfs:
                m = black if file.startswith("equipment") else flightgear._material(
                    materials[mat], texture, os.path.dirname(f"{folder}/{file}"), {})
                if m not in mats:
                    mats.append(m)
                faces.append([count + r for r in refs])
                uvs += [v for pair in uv for v in pair]
                slots.append(mats.index(m))
            count += len(verts)
    for m in mats:
        if m is not black:
            _cloth(m)
    if stripes:
        for points, cells in _epaulettes(parts, faces, stripes):
            parts.append((points, _weights(points, "chest")))
            for refs, gold in cells:
                name_, colour, rough, metal = ("Gold", (0.80, 0.52, 0.16), 0.35, 0.8) if gold else ("Epaulette", (0.012, 0.013, 0.02), 0.8, 0)
                m = bpy.data.materials.get(name_) or material(name_, colour, rough, metal)
                if m not in mats:
                    mats.append(m)
                faces.append([count + r for r in refs])
                uvs += [0.0] * 2 * len(refs)
                slots.append(mats.index(m))
            count += len(points)
    shapes = [_posed(parts, skeleton(p)) for p in poses]
    data = bpy.data.meshes.new(name)
    data.from_pydata(shapes[0].tolist(), [], faces)
    if len(data.loops) * 2 == len(uvs):
        data.uv_layers.new().data.foreach_set("uv", uvs)
    for m in mats:
        data.materials.append(m)
    data.polygons.foreach_set("material_index", slots)
    data.polygons.foreach_set("use_smooth", [True] * len(data.polygons))
    obj = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(obj)
    obj.parent = parent
    if len(shapes) > 1:
        obj.shape_key_add(name="Basis")
        for i, shape in enumerate(shapes[1:], 1):
            key = obj.shape_key_add(name=f"Pose{i}")
            key.data.foreach_set("co", shape.ravel())
        for i, key in enumerate(obj.data.shape_keys.key_blocks[1:], 1):
            for at, which in keys:
                key.value = float(which == i)
                key.keyframe_insert("value", frame=at * bpy.context.scene.render.fps)
    smooth = obj.modifiers.new("Smooth", "SUBSURF")
    smooth.levels = smooth.render_levels = 1
    return obj
