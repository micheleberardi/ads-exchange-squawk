"""Load FlightGear aircraft (AC3D meshes placed by XML files) into Blender.

Only shapes, colours, textures and positions are read; nothing from the files is run.
"""
import os
import xml.etree.ElementTree as ET
from math import radians

import bpy

SKIP = ("Services/", "Autopush/", "Effects/", "lights/", "Human/", "passengers/", "Generic/", "damage", "skis",
        "pontoon", "bushkit", "Immat/", "control-lock", "Baggages/", "rbf/", "towbar", "cowlplugs", "tiedowns", "external-")


def _tokens(line):
    """Words of an AC3D line; names may be quoted and hold spaces."""
    head, _, rest = line.strip().partition(" ")
    return head, rest.strip().strip('"')


def read_ac(path):
    """[(name, texture, vertices, surfaces)] in FlightGear axes (x aft, y right, z up), and the materials."""
    with open(path, encoding="latin-1") as f:
        lines = iter(f.read().split("\n"))
    materials, found = [], []
    next(lines)

    def number(words, key, n):
        i = words.index(key)
        return [float(v) for v in words[i + 1:i + 1 + n]]

    def node(offset, above=()):
        name, texture, loc, rot = "", None, (0, 0, 0), None
        verts, surfs = [], []
        for line in lines:
            head, rest = _tokens(line)
            if head == "name":
                name = rest
            elif head == "data":
                next(lines)
            elif head == "texture":
                texture = rest
            elif head == "loc":
                loc = tuple(float(v) for v in rest.split())
            elif head == "rot":
                rot = [float(v) for v in rest.split()]
            elif head == "numvert":
                for _ in range(int(rest)):
                    x, y, z = (float(v) for v in next(lines).split()[:3])
                    if rot:
                        x, y, z = (x * rot[0] + y * rot[3] + z * rot[6], x * rot[1] + y * rot[4] + z * rot[7], x * rot[2] + y * rot[5] + z * rot[8])
                    x, y, z = (a + b + c for a, b, c in zip((x, y, z), loc, offset))
                    verts.append((x, -z, y))
            elif head == "numsurf":
                pass
            elif head == "SURF":
                flags, mat = int(rest, 16), 0
                head, rest = _tokens(next(lines))
                if head == "mat":
                    mat = int(rest)
                    head, rest = _tokens(next(lines))
                refs = [next(lines).split() for _ in range(int(rest))]
                if flags & 15 == 0 and len(refs) > 2:
                    surfs.append((mat, bool(flags & 16), [int(r[0]) for r in refs], [(float(r[1]), float(r[2])) for r in refs]))
            elif head == "kids":
                if verts and surfs:
                    found.append((name, texture, verts, surfs, above))
                base = tuple(a + b for a, b in zip(offset, loc))
                for _ in range(int(rest)):
                    for line in lines:
                        if line.startswith("OBJECT"):
                            break
                    node(base, (*above, name))
                return

    for line in lines:
        if line.startswith("MATERIAL"):
            w = line.split('"')[-1].split()
            materials.append({"rgb": number(w, "rgb", 3), "emis": number(w, "emis", 3), "spec": number(w, "spec", 3),
                              "shi": number(w, "shi", 1)[0], "trans": number(w, "trans", 1)[0]})
        elif line.startswith("OBJECT"):
            node((0, 0, 0))
    return found, materials


_made = {}


def _material(spec, texture, folder, swap):
    path = None
    if texture:
        name = swap.get(os.path.basename(texture), os.path.basename(texture))
        path = name if os.path.isabs(name) else os.path.join(folder, os.path.dirname(texture), name)
        path = path if os.path.isfile(path) else None
    key = (path, tuple(spec["rgb"]), spec["trans"], tuple(spec["emis"]))
    if key in _made:
        return _made[key]
    m = bpy.data.materials.new(os.path.basename(path) if path else "Plain")
    m.use_nodes = True
    nodes, links = m.node_tree.nodes, m.node_tree.links
    b = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
    b.inputs["Base Color"].default_value = (*[c ** 2.2 for c in spec["rgb"]], 1)
    b.inputs["Roughness"].default_value = max(0.25, 0.75 - spec["shi"] / 200)
    b.inputs["Alpha"].default_value = 1 - spec["trans"]
    if spec["trans"] > 0.01:
        m.surface_render_method = "BLENDED"
    if path:
        tex = nodes.new("ShaderNodeTexImage")
        tex.image = bpy.data.images.load(path, check_existing=True)
        links.new(tex.outputs["Color"], b.inputs["Base Color"])
        if tex.image.depth in (32, 64):
            links.new(tex.outputs["Alpha"], b.inputs["Alpha"])
    _made[key] = m
    return m


def load_ac(path, parent, hide=(), swap=None, off=frozenset()):
    objects, materials = read_ac(path)
    made = []
    for name, texture, verts, surfs, above in objects:
        if any(name.startswith(h) for h in hide) or off.intersection((name, *above)):
            continue
        data = bpy.data.meshes.new(name)
        data.from_pydata(verts, [], [s[2] for s in surfs])
        if len(data.polygons) == len(surfs):
            layer = data.uv_layers.new()
            layer.data.foreach_set("uv", [v for s in surfs for uv in s[3] for v in uv])
        slots = {}
        for poly, s in zip(data.polygons, surfs):
            if s[0] not in slots:
                slots[s[0]] = len(slots)
                data.materials.append(_material(materials[s[0]], texture, os.path.dirname(path), swap or {}))
            poly.material_index, poly.use_smooth = slots[s[0]], s[1]
        data.validate()
        obj = bpy.data.objects.new(name, data)
        bpy.context.collection.objects.link(obj)
        obj.parent = parent
        obj["file"], obj["part"] = os.path.basename(path), name
        if any(s[1] for s in surfs):  # AC3D smooths across edges below about 45 degrees
            data.set_sharp_from_angle(angle=radians(45))
        made.append(obj)
    return made


def _true(node, value):
    """Whether a FlightGear condition holds; `value(property element)` looks a property up."""
    tag, kids = node.tag, list(node)
    if tag == "property":
        return bool(value(node))
    if tag in ("condition", "and"):
        return all(_true(k, value) for k in kids)
    if tag == "or":
        return any(_true(k, value) for k in kids)
    if tag == "not":
        return not all(_true(k, value) for k in kids)

    def read(k):
        if k.tag == "property":
            return value(k)
        text = (k.text or "").strip()
        try:
            return {"true": 1.0, "false": 0.0}.get(text.lower()) if text.lower() in ("true", "false") else float(text)
        except ValueError:
            return text
    if len(kids) < 2:
        return False
    a, b = read(kids[0]), read(kids[1])
    if tag in ("equals", "not-equals"):
        return (a == b) == (tag == "equals")
    if isinstance(a, str) or isinstance(b, str):
        return False
    return {"less-than": a < b, "greater-than": a > b, "less-than-equals": a <= b, "greater-than-equals": a >= b}.get(tag, False)


def _switched_off(tree, state):
    """Names of the parts that the file's own `select` rules hide in this state of the aircraft."""
    def value(p):
        name = p.get("alias") or (p.text or "").strip()
        if name.startswith("/params/"):
            path = "params/" + name[8:].removesuffix("/property")
            node = tree.find(path)
            name = ((node.findtext("property") or node.text) if node is not None else name) or name
        return state.get(name.strip().lstrip("/"), 0.0)
    names = set()
    for a in tree.findall("animation"):
        rule = a.find("condition")
        if a.findtext("type") == "select" and rule is not None and not _true(rule, value):
            names.update((o.text or "").strip() for o in a.findall("object-name"))
    return frozenset(names)


def load(path, root, parent, hide=(), skip=(), swap=None, state=None):
    """The model described by an XML (or .ac) file and everything it includes, as named objects."""
    if path.endswith(".ac"):
        return load_ac(path, parent, hide, swap)
    tree, state = ET.parse(path).getroot(), state or {}

    def find(name):
        name = name.strip()
        parts = name.split("/")
        for option in (os.path.join(os.path.dirname(path), name), os.path.join(root, name), os.path.join(root, *parts[2:]) if parts[0] == "Aircraft" else ""):
            if option and os.path.isfile(option):
                return option
        return None

    def placed(offsets):
        obj = bpy.data.objects.new("At", None)
        bpy.context.collection.objects.link(obj)
        obj.parent = parent
        get = lambda k: float((offsets.findtext(k) if offsets is not None else None) or 0)
        obj.location = (get("x-m"), get("y-m"), get("z-m"))
        obj.rotation_mode = "YXZ"  # FlightGear turns by pitch, then roll, then heading
        obj.rotation_euler = (radians(get("roll-deg")), radians(get("pitch-deg")), radians(get("heading-deg")))
        return obj

    made = []
    base = placed(tree.find("offsets"))
    if tree.findtext("path"):
        own = find(tree.findtext("path"))
        if own:
            made += load_ac(own, base, hide, swap, _switched_off(tree, state))
    parent = base
    for m in tree.findall("model"):
        target = m.findtext("path") or ""
        if any(s in target for s in (*SKIP, *skip)):
            continue
        rule = m.find("condition")
        if rule is not None and not _true(rule, lambda p: state.get((p.text or "").strip().lstrip("/"), 0.0)):
            continue
        found = find(target)
        if not found:
            print("not found:", target)
            continue
        spot = placed(m.find("offsets"))
        made += load(found, root, spot, hide, skip, swap, state)
    return made


def backlight(materials, files, strength, color=(1.0, 0.86, 0.66), low=0.55, high=0.85):
    """Lettering lit from behind, as at night: only the bright parts of these textures glow."""
    for m in materials:
        tex = next((n for n in m.node_tree.nodes if n.type == "TEX_IMAGE"), None)
        if not tex or os.path.basename(tex.image.filepath) not in files:
            continue
        nodes, links = m.node_tree.nodes, m.node_tree.links
        b = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
        ramp, tint = nodes.new("ShaderNodeMapRange"), nodes.new("ShaderNodeMix")
        ramp.inputs["From Min"].default_value, ramp.inputs["From Max"].default_value = low, high
        ramp.inputs["To Max"].default_value = strength
        tint.data_type, tint.blend_type = "RGBA", "MULTIPLY"
        tint.inputs["Factor"].default_value = 1
        tint.inputs["B"].default_value = (*color, 1)
        links.new(tex.outputs["Color"], ramp.inputs["Value"])
        links.new(tex.outputs["Color"], tint.inputs["A"])
        links.new(tint.outputs["Result"], b.inputs["Emission Color"])
        links.new(ramp.outputs["Result"], b.inputs["Emission Strength"])
