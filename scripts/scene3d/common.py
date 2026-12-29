"""Helpers shared by the Blender scenes (run inside Blender)."""
import os
import sys
from math import cos, pi, radians, sin

import bpy

FPS, SECONDS = 30, 5
HORIZON, MIDDLE, TOP = (0.50, 0.17, 0.085), (0.060, 0.075, 0.17), (0.004, 0.012, 0.035)
RAISE = -0.075   # lifts the aircraft in the picture, clear of the flight's name below


def arguments() -> dict:
    """key=value words after `--`."""
    words = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    return dict(w.split("=", 1) for w in words)


def new_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x, scene.render.resolution_y = 1080, 1920
    scene.render.fps = FPS
    scene.frame_start, scene.frame_end = 0, FPS * SECONDS - 1
    scene.render.image_settings.file_format = "PNG"
    return scene


def material(name, color=(0.8, 0.8, 0.8), rough=0.5, metal=0.0, glow=0.0, image=None):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nodes, links = m.node_tree.nodes, m.node_tree.links
    b = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    if glow:
        b.inputs["Emission Color"].default_value = (*color, 1)
        b.inputs["Emission Strength"].default_value = glow
    if image:
        tex = nodes.new("ShaderNodeTexImage")
        tex.image = bpy.data.images.load(image)
        links.new(tex.outputs["Color"], b.inputs["Emission Color"])
        b.inputs["Base Color"].default_value = (0.01, 0.01, 0.01, 1)
        b.inputs["Emission Strength"].default_value = glow or 1.0
    return m


def mesh(name, verts, faces, mat, smooth=True):
    data = bpy.data.meshes.new(name)
    data.from_pydata(verts, [], faces)
    data.validate()
    if smooth:
        data.polygons.foreach_set("use_smooth", [True] * len(data.polygons))
    data.materials.append(mat)
    obj = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(obj)
    # Outward normals whatever the order the faces were written in.
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(data)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(data)
    bm.free()
    return obj


def loft(name, rings, mat, cap=True, closed=True):
    """Skin over rings that all have the same number of points."""
    n = len(rings[0])
    verts = [p for ring in rings for p in ring]
    faces = []
    for r in range(len(rings) - 1):
        for i in range(n if closed else n - 1):
            j = (i + 1) % n
            faces.append((r * n + i, r * n + j, (r + 1) * n + j, (r + 1) * n + i))
    if cap:
        faces += [tuple(range(n)), tuple((len(rings) - 1) * n + i for i in range(n))]
    return mesh(name, verts, faces, mat)


def box(name, center, size, mat, bevel=0.0, rot=(0, 0, 0), parent=None):
    bpy.ops.mesh.primitive_cube_add(size=1, location=center, rotation=rot)
    obj = bpy.context.object
    obj.name, obj.scale = name, size
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    obj.data.materials.append(mat)
    if bevel:
        mod = obj.modifiers.new("Bevel", "BEVEL")
        mod.width, mod.segments = bevel, 4
        bpy.ops.object.shade_smooth_by_angle(angle=0.6)
    obj.parent = parent
    return obj


def cylinder(name, center, radius, depth, mat, rot=(0, 0, 0), bevel=0.0, parent=None, sides=40):
    bpy.ops.mesh.primitive_cylinder_add(vertices=sides, radius=radius, depth=depth, location=center, rotation=rot)
    obj = bpy.context.object
    obj.name = name
    obj.data.materials.append(mat)
    if bevel:
        mod = obj.modifiers.new("Bevel", "BEVEL")
        mod.width, mod.segments = bevel, 3
    bpy.ops.object.shade_smooth_by_angle(angle=0.6)
    obj.parent = parent
    return obj


def empty(name, location=(0, 0, 0)):
    obj = bpy.data.objects.new(name, None)
    obj.location = location
    bpy.context.collection.objects.link(obj)
    return obj


def sky(horizon, middle, top, strength=1.0, light=(0.55, 0.62, 0.85), power=0.10):
    """Dusk gradient, by height above the horizon; `light` is what it casts, cooler than what is seen."""
    world = bpy.data.worlds.new("Sky")
    bpy.context.scene.world = world
    world.use_nodes = True
    nodes, links = world.node_tree.nodes, world.node_tree.links
    back = next(n for n in nodes if n.type == "BACKGROUND")
    coord, split = nodes.new("ShaderNodeTexCoord"), nodes.new("ShaderNodeSeparateXYZ")
    ramp = nodes.new("ShaderNodeValToRGB")
    links.new(coord.outputs["Generated"], split.inputs[0])
    links.new(split.outputs["Z"], ramp.inputs[0])
    links.new(ramp.outputs[0], back.inputs["Color"])
    e = ramp.color_ramp.elements
    e[0].position, e[0].color = 0.0, (*horizon, 1)
    e[1].position, e[1].color = 0.27, (*top, 1)
    mid = e.new(0.075)
    mid.color = (*middle, 1)
    back.inputs["Strength"].default_value = strength
    cast, mix, ray = nodes.new("ShaderNodeBackground"), nodes.new("ShaderNodeMixShader"), nodes.new("ShaderNodeLightPath")
    cast.inputs["Color"].default_value, cast.inputs["Strength"].default_value = (*light, 1), power
    links.new(ray.outputs["Is Camera Ray"], mix.inputs[0])
    links.new(cast.outputs[0], mix.inputs[1])
    links.new(back.outputs[0], mix.inputs[2])
    links.new(mix.outputs[0], next(n for n in nodes if n.type == "OUTPUT_WORLD").inputs["Surface"])


def clouds(horizon, z=-55, size=2600, cells=1000, white=(0.86, 0.88, 0.95), far=1100, scale=1.0):
    """A sea of clouds: a displaced sheet that fades into the horizon with distance."""
    from mathutils import noise, Vector
    step, half = size / cells, size / 2
    verts, n = [], cells + 1
    for iy in range(n):
        y = -half + iy * step
        for ix in range(n):
            x = -half + ix * step
            p = Vector((x, y, 0)) / scale
            big = noise.noise(p / 210) * 26 + noise.noise(p / 90 + Vector((7, 3, 1))) * 13
            puff = (1 - abs(noise.noise(p / 38 + Vector((1, 9, 4)))) * 2) * 7
            puff += (1 - abs(noise.noise(p / 17 + Vector((5, 2, 8)))) * 2) * 3
            puff += (1 - abs(noise.noise(p / 8 + Vector((3, 3, 3)))) * 2) * 1.2
            verts.append((x, y, (big + puff * (0.6 + 0.02 * max(0, big))) * scale))
    faces = [(i * n + j, i * n + j + 1, (i + 1) * n + j + 1, (i + 1) * n + j) for i in range(cells) for j in range(cells)]
    m = material("Cloud", white, rough=1.0)
    nodes, links = m.node_tree.nodes, m.node_tree.links
    b = next(k for k in nodes if k.type == "BSDF_PRINCIPLED")
    b.inputs["Specular IOR Level"].default_value = 0
    out = next(k for k in nodes if k.type == "OUTPUT_MATERIAL")
    cam, fade = nodes.new("ShaderNodeCameraData"), nodes.new("ShaderNodeMapRange")
    fade.inputs["From Min"].default_value, fade.inputs["From Max"].default_value = 60 * scale, far
    fade.interpolation_type = "SMOOTHSTEP"
    haze, mix = nodes.new("ShaderNodeEmission"), nodes.new("ShaderNodeMixShader")
    haze.inputs["Color"].default_value = (*horizon, 1)
    links.new(cam.outputs["View Distance"], fade.inputs["Value"])
    links.new(fade.outputs["Result"], mix.inputs[0])
    links.new(b.outputs[0], mix.inputs[1])
    links.new(haze.outputs[0], mix.inputs[2])
    links.new(mix.outputs[0], out.inputs["Surface"])
    obj = mesh("Clouds", verts, faces, m)
    obj.location.z = z
    return obj


def sun(rotation, color, energy, angle=0.03):
    light = bpy.data.lights.new("Sun", "SUN")
    light.color, light.energy, light.angle = color, energy, angle
    obj = bpy.data.objects.new("Sun", light)
    obj.rotation_euler = rotation
    bpy.context.collection.objects.link(obj)
    return obj


def area(name, location, target, size, color, energy):
    light = bpy.data.lights.new(name, "AREA")
    light.size, light.color, light.energy = size, color, energy
    obj = bpy.data.objects.new(name, light)
    obj.location = location
    from mathutils import Vector
    obj.rotation_euler = (Vector(target) - Vector(location)).to_track_quat("-Z", "Y").to_euler()
    bpy.context.collection.objects.link(obj)
    return obj


def ease(t):
    t = max(0.0, min(1.0, t))
    return t * t * t * (t * (6 * t - 15) + 10)


def foil(chord, thick, n=14):
    """Closed outline of a wing section: (behind the leading edge, height)."""
    xs = [(1 - cos(pi * i / n)) / 2 for i in range(n + 1)]
    h = lambda x: 5 * thick * (0.2969 * x ** .5 - 0.126 * x - 0.3516 * x ** 2 + 0.2843 * x ** 3 - 0.1036 * x ** 4)
    return [(x * chord, h(x) * chord) for x in xs] + [(x * chord, -h(x) * chord * 0.7) for x in reversed(xs[1:-1])]


def wing(parent, name, sections, mat, upright=False):
    """sections: (leading edge x, span, height, chord, thickness, lean in degrees)."""
    rings = []
    for x, y, z, chord, thick, lean in sections:
        a = radians(lean)
        if upright:
            rings.append([(x - back, up, z) for back, up in foil(chord, thick)])
        else:
            sign = 1 if y >= 0 else -1
            rings.append([(x - back, y - sign * up * sin(a), z + up * cos(a)) for back, up in foil(chord, thick)])
    obj = loft(name, rings, mat)
    obj.parent = parent
    return obj


def lamp(parent, name, where, color, power, blink=None, radius=0.09):
    scene = bpy.context.scene
    glow = material(name, color, glow=power)
    bpy.ops.mesh.primitive_uv_sphere_add(radius=radius, location=where, segments=16, ring_count=8)
    bulb = bpy.context.object
    bulb.data.materials.append(glow)
    bulb.parent = parent
    if blink:
        every, long, start = blink
        level = next(n for n in glow.node_tree.nodes if n.type == "BSDF_PRINCIPLED").inputs["Emission Strength"]
        for f in range(scene.frame_end + 1):
            level.default_value = power if (f - start) % every < long else 0
            level.keyframe_insert("default_value", frame=f)


def fly(craft, speed):
    """Dusk sky, clouds going by at `speed` (m/s) and a slow roll, so it feels alive."""
    from bpy_extras import anim_utils
    scene = bpy.context.scene
    sky(HORIZON, MIDDLE, TOP, 0.75)
    sheet = clouds(tuple(0.75 * c for c in HORIZON), z=-62, white=(0.46, 0.53, 0.72))
    for f in (0, scene.frame_end + 1):  # the aircraft stays put and the clouds go by
        sheet.location.x = 250 - speed * f / FPS
        sheet.keyframe_insert("location", index=0, frame=f)
    action = sheet.animation_data.action
    bag = anim_utils.action_get_channelbag_for_slot(action, sheet.animation_data.action_slot)
    for curve in bag.fcurves:
        for key in curve.keyframe_points:
            key.interpolation = "LINEAR"
    for f in range(scene.frame_end + 1):  # slow roll and heave, so it feels alive
        t = f / FPS
        craft.rotation_euler = (radians(1.6 * sin(t * 1.1)), radians(-1.5 + 0.4 * sin(t * .8)), 0)
        craft.location.z = 0.25 * sin(t * 1.3)
        craft.keyframe_insert("rotation_euler", frame=f)
        craft.keyframe_insert("location", frame=f)

    sun((radians(79), 0, radians(118)), (1.0, 0.56, 0.34), 3.6)
    sun((radians(35), 0, radians(-60)), (0.45, 0.6, 1.0), 0.35, 0.5)


def tube(name, points, radius, mat, parent=None):
    curve = bpy.data.curves.new(name, "CURVE")
    curve.dimensions, curve.bevel_depth, curve.bevel_resolution = "3D", radius, 5
    line = curve.splines.new("POLY")
    line.points.add(len(points) - 1)
    for p, where in zip(line.points, points):
        p.co = (*where, 1)
    curve.materials.append(mat)
    obj = bpy.data.objects.new(name, curve)
    bpy.context.collection.objects.link(obj)
    obj.parent = parent
    return obj


class Body:
    """Fuselage through stations (x, half width, bottom, top), front to back."""

    def __init__(self, stations, square=2.6):
        self.s, self.power = stations, 2 / square

    def at(self, x):
        s = self.s
        i = next((k for k in range(len(s) - 2) if x >= s[k + 1][0]), len(s) - 2)
        a, b, c, d = s[max(0, i - 1)], s[i], s[i + 1], s[min(len(s) - 1, i + 2)]
        t = (x - b[0]) / (c[0] - b[0])
        out = []
        for k in (1, 2, 3):  # smooth curve through the stations, without overshooting them
            m0 = 0 if (b[k] - a[k]) * (c[k] - b[k]) <= 0 else (c[k] - a[k]) / (c[0] - a[0]) * (c[0] - b[0])
            m1 = 0 if (c[k] - b[k]) * (d[k] - c[k]) <= 0 else (d[k] - b[k]) / (d[0] - b[0]) * (c[0] - b[0])
            out.append((2 * t**3 - 3 * t**2 + 1) * b[k] + (t**3 - 2 * t**2 + t) * m0 + (3 * t**2 - 2 * t**3) * c[k] + (t**3 - t**2) * m1)
        return out

    def skin(self, x, degrees, out=0.0):
        w, low, high = self.at(x)
        a, sign = radians(degrees), lambda v: 1 if v >= 0 else -1
        y, z = (sign(v) * abs(v) ** self.power for v in (cos(a), sin(a)))
        return (x, (w + out) * y, (low + high) / 2 + ((high - low) / 2 + out) * z)

    def build(self, mat, parent):
        x0, x1 = self.s[0][0], self.s[-1][0]
        rings = [[self.skin(x0 + (x1 - x0) * k / 120, 360 * i / 72) for i in range(72)] for k in range(121)]
        loft("Body", rings, mat).parent = parent

    def patch(self, corners, mat, parent, out=0.008, n=12):
        """Panel lying on the body: corners as (x, angle in degrees; 0 left, 90 top), in order."""
        (a, b, c, e), verts = corners, []
        for i in range(n + 1):
            for j in range(n + 1):
                u, v = i / n, j / n
                mix = lambda k: (1 - u) * ((1 - v) * a[k] + v * b[k]) + u * ((1 - v) * e[k] + v * c[k])
                verts.append(self.skin(mix(0), mix(1), out))
        w = n + 1
        mesh("Panel", verts, [(i * w + j, i * w + j + 1, (i + 1) * w + j + 1, (i + 1) * w + j)
                              for i in range(n) for j in range(n)], mat).parent = parent


def spinning_disc(parent, where, radius, rot, blades, blade_mat, chord, step):
    """Turning blades with the blur the eye sees; `step` is the turn per frame, in degrees."""
    hub = empty("Hub", where)
    hub.rotation_euler, hub.parent = rot, parent
    blur = material("Blur", (0.55, 0.58, 0.62), rough=0.6)
    blur.surface_render_method = "BLENDED"
    next(n for n in blur.node_tree.nodes if n.type == "BSDF_PRINCIPLED").inputs["Alpha"].default_value = 0.05
    disc = cylinder("Disc", (0, 0, 0), radius, 0.004, blur, parent=hub, sides=96)
    disc.visible_shadow = False
    turn = empty("Turn")
    turn.parent = hub
    for k in range(blades):
        a = 2 * pi * k / blades
        box("Blade", (radius / 2 * cos(a), radius / 2 * sin(a), 0), (radius, chord, chord * 0.12), blade_mat, rot=(0, 0, a), parent=turn)
    for f in range(bpy.context.scene.frame_end + 1):
        turn.rotation_euler.z = radians(step * f)
        turn.keyframe_insert("rotation_euler", index=2, frame=f)


def approach(size, start, end, aim, height):
    """Camera path for small aircraft: a quarter orbit, then a push to the windscreen."""
    def pose(t):
        k, push = ease(t / 4.2), ease((t - 3.0) / 2.0)
        a, dist = radians(start - (start - end[0]) * k), size * (1.32 - 0.36 * k)
        orbit = (dist * cos(a), dist * sin(a), height * (1 - 0.45 * k))
        where = [p + (q - p) * push for p, q in zip(orbit, end[1])]
        target = [p + (q - p) * push for p, q in zip(aim[0], aim[1])]
        return where, target, radians(-9) * (1 - push)
    return pose


def camera(pose, lens=35, near=0.02, shift=0.0):
    """`pose(t)` gives (position, target, roll) for a time in seconds; one key per frame. `lens` may be a function too."""
    from mathutils import Vector
    data = bpy.data.cameras.new("Camera")
    data.sensor_fit, data.sensor_height, data.lens = "VERTICAL", 36, 35 if callable(lens) else lens
    data.shift_y = shift
    data.clip_start, data.clip_end = near, 6000
    cam = bpy.data.objects.new("Camera", data)
    bpy.context.collection.objects.link(cam)
    scene = bpy.context.scene
    scene.camera = cam
    cam.rotation_mode = "QUATERNION"
    last = None
    for f in range(scene.frame_start, scene.frame_end + 1):
        where, target, roll = pose(f / FPS)
        cam.location = where
        if callable(lens):
            data.lens = lens(f / FPS)
            data.keyframe_insert("lens", frame=f)
        q = (Vector(target) - Vector(where)).to_track_quat("-Z", "Y")
        if roll:
            from mathutils import Quaternion
            q = q @ Quaternion((0, 0, 1), roll)
        if last and last.dot(q) < 0:
            q.negate()
        cam.rotation_quaternion = last = q
        cam.keyframe_insert("location", frame=f)
        cam.keyframe_insert("rotation_quaternion", frame=f)
    return cam


def render(args):
    """frames=12,80 makes test stills; without it, every frame. scale is a percentage."""
    scene = bpy.context.scene
    scene.render.resolution_percentage = int(args.get("scale", 100))
    scene.eevee.taa_render_samples = int(args.get("samples", 32))
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    wanted = args.get("frames")
    first, last = (int(v) for v in args.get("range", f"{scene.frame_start}-{scene.frame_end}").split("-"))
    for f in ([int(v) for v in wanted.split(",")] if wanted else range(first, last + 1)):
        scene.frame_set(f)
        scene.render.filepath = f"{args['out']}/{f:04d}.png"
        bpy.ops.render.render(write_still=True)


MODELS = "data/models3d"                    # see scripts/scene3d/make.sh
ALERT = {"7700": (1.0, 0.018, 0.012), "7600": (1.0, 0.28, 0.01)}
DIGITS_AT, ALERT_AT = (1.9, 2.2, 2.5, 2.8), 3.05   # seconds; reel3d.py times the sounds to these


def shader(mat):
    return next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED").inputs


def emergency_code(base, code, places, size, color=(0.75, 0.93, 1.0), glow=2.6):
    """The four digits light up one by one, then turn to the alert colour. `base` faces the viewer (+Z)."""
    scene = bpy.context.scene
    font = bpy.data.fonts.load(os.path.abspath("fonts/JetBrainsMono-Bold.ttf"), check_existing=True)
    mat = material("Digits", color, glow=glow)

    def text(body, x, y):
        curve = bpy.data.curves.new("Digit", "FONT")
        curve.body, curve.size, curve.align_x, curve.align_y, curve.font = body, size, "CENTER", "CENTER", font
        curve.materials.append(mat)
        obj = bpy.data.objects.new("Digit", curve)
        bpy.context.collection.objects.link(obj)
        obj.location, obj.parent = (x, y, 0.0004), base
        return obj
    for digit, (x, y), at in zip(code, places, DIGITS_AT):
        for obj, start, end in ((text("-", x, y), -1, at), (text(digit, x, y), at, 99)):
            for f in range(scene.frame_end + 1):
                obj.hide_render = not start <= f / FPS < end
                obj.keyframe_insert("hide_render", frame=f)
    inputs = shader(mat)
    for f in range(scene.frame_end + 1):
        hot = ease((f / FPS - ALERT_AT) / 0.15 + 0.5)
        for socket in ("Emission Color", "Base Color"):
            inputs[socket].default_value = (*[a + (b - a) * hot for a, b in zip(color, ALERT[code])], 1)
            inputs[socket].keyframe_insert("default_value", frame=f)


def pulse(lights, code):
    """Area lights that start pulsing in the alert colour once the code is complete."""
    for f in range(bpy.context.scene.frame_end + 1):
        t = f / FPS - ALERT_AT
        level = 0 if t < 0 else 0.30 + 0.70 * (0.5 + 0.5 * cos(2 * pi * t / 0.8))
        for light, power in lights:
            light.data.color, light.data.energy = ALERT[code], power * level
            light.data.keyframe_insert("energy", frame=f)


def between(a, b, k):
    return [p + (q - p) * k for p, q in zip(a, b)]
