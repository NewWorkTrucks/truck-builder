"""Builds the Ram 2500 Regular Cab (8 ft box) and its toolbox from the crew cab model.

    Blender -b --factory-startup -P scripts/blender/build-ram-regular-cab.py -- <out dir>
    cp <out dir>/*.glb public/models/
    npm run models:calibrate -- "RAM 2500HD RC Toolbox.glb"

The front end and the cab come from public/models/RAM 2500HD CC.glb; the bed, tailgate,
bumper, lamps, grille, wheels and toolbox are made here. Works in the crew cab's Blender
frame (front +Y, ground z = 0) and turns to +X forward on export (3D-MODELING-GUIDELINES §2).
Dimensions: Ram's 2024 spec sheet, see docs/superpowers/specs/2026-12-30-ram-regular-cab-design.md;
the rest is measured in the reference photos.
"""
import math
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector
from mathutils.kdtree import KDTree

OUT = sys.argv[-1]
SOURCE = "public/models/RAM 2500HD CC.glb"

# --- Dimensions (metres) ---
AXLE_F = 1.71
WHEELBASE = 3.56
AXLE_R = AXLE_F - WHEELBASE
TRACK_F, TRACK_R = 1.745, 1.729
TIRE_R, TIRE_W, HUB_Z = 0.39, 0.245, 0.385
LENGTH = 5.892
RAIL_Z = 1.42
BOX_DEPTH = 0.513
BED_FRONT, BED_REAR = -0.325, -3.0


def to_real(v):
    """The crew cab model is 5% small all round; grows it about the front axle, to real ride height."""
    return Vector((v.x * 1.05, AXLE_F + (v.y - AXLE_F) * 1.05, v.z * 1.065 - 0.06))


FRONT_END = to_real(Vector((0, 2.72, 0))).y
REAR_END = FRONT_END - LENGTH

smooth = lambda a, b, t: (lambda k: k * k * (3 - 2 * k))(min(1, max(0, (t - a) / (b - a))))
lerp = lambda a, b, t: a + (b - a) * t


def interp(points, t):
    for (a, va), (b, vb) in zip(points, points[1:]):
        if t <= b or (b, vb) == points[-1]:
            return va + (vb - va) * (t - a) / (b - a)


# The cab's side profile (z, x) in the crew cab model; the bed carries it on so the body lines run through.
SIDE_SOURCE = [
    (0.40, 0.82), (0.47, 0.845), (0.50, 0.866), (0.52, 0.880), (0.55, 0.893), (0.58, 0.886), (0.62, 0.893),
    (0.66, 0.907), (0.70, 0.916), (0.74, 0.924), (0.80, 0.932), (0.86, 0.936), (0.95, 0.940), (1.04, 0.936), (1.11, 0.930),
    (1.17, 0.921), (1.23, 0.907), (1.28, 0.893), (1.33, 0.878), (1.36, 0.868), (1.40, 0.855)]


# --- Materials: the names the scene and calibrate-models.mjs know ---
LOOKS = {  # name: (sRGB, metallic, roughness, alpha)
    "body-paint": ("#F4F5F2", 0.2, 0.4, 1),
    "Material4": ("#1F2022", 0, 0.42, 1),  # satin black trim
    "black-deck": ("#1F2022", 0, 0.7, 1),
    "Vidro Fume": ("#0C131C", 0, 0.05, 0.7),
    "lente branca": ("#8D969E", 0, 0.05, 0.12),
    "headlight": ("#F4F6FA", 0, 0.2, 1),
    "cromado": ("#E8EAED", 1, 0.12, 1),
    "Aluminio": ("#B8BEC6", 1, 0.35, 1),
    "wheel-steel": ("#C9CCD0", 0.55, 0.42, 1),
    "PNEUBF1": ("#111214", 0, 0.9, 1),
    "plastico": ("#26282B", 0, 0.65, 1),
    "Black piano": ("#0B0C0D", 0, 0.15, 1),
    "lente vermelha": ("#A30D12", 0, 0.05, 1),
    "lente laranja": ("#FF7A00", 0, 0.05, 1),
    "fog-rib": ("#6E7175", 0, 0.5, 1),
    "Metal_32_1K1": ("#E8EAED", 1, 0.3, 1),  # diamond plate
}


def linear(h):
    c = [int(h[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    return [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c]


LOOKS["headlamp-glass"] = ("#D5DADD", 0.3, 0.12, 1)  # clear lamp windows


def make_materials():
    for m in list(bpy.data.materials):
        m.name = "old " + m.name
    for name, (color, metallic, roughness, alpha) in LOOKS.items():
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        b = m.node_tree.nodes["Principled BSDF"]
        b.inputs["Base Color"].default_value = (*linear(color), 1)
        b.inputs["Metallic"].default_value = metallic
        b.inputs["Roughness"].default_value = roughness
        b.inputs["Alpha"].default_value = alpha
        m.diffuse_color = (*linear(color), alpha)
        m.metallic, m.roughness = metallic, roughness
        if alpha < 1:
            m.surface_render_method = "BLENDED"
        if name == "headlight":
            b.inputs["Emission Color"].default_value = (1, 0.98, 0.94, 1)
            b.inputs["Emission Strength"].default_value = 1


# --- Mesh helpers ---
def add(bm, name, mat):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(bpy.data.materials[mat])
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    return o


def grid(name, f, nu, nv, mat, ref=None, close_u=False, close_v=False):
    """Surface through f(i, j); faces turned away from `ref` (a point behind them)."""
    bm = bmesh.new()
    v = [[bm.verts.new(f(i, j)) for j in range(nv)] for i in range(nu)]
    for i in range(nu if close_u else nu - 1):
        for j in range(nv if close_v else nv - 1):
            q = [v[i][j], v[(i + 1) % nu][j], v[(i + 1) % nu][(j + 1) % nv], v[i][(j + 1) % nv]]
            bm.faces.new(q)
    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1e-5)
    bmesh.ops.dissolve_degenerate(bm, edges=bm.edges[:], dist=1e-5)
    if ref is None:
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    else:
        bm.normal_update()
        s = sum(f.calc_area() * f.normal.dot(f.calc_center_median() - Vector(ref)) for f in bm.faces)
        if s < 0:
            bmesh.ops.reverse_faces(bm, faces=bm.faces[:])
    return add(bm, name, mat)


def box(name, lo, hi, mat, bevel=0.004, segments=2):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1)
    for v in bm.verts:
        v.co = Vector(lerp(a, b, c + 0.5) for a, b, c in zip(lo, hi, v.co))
    if bevel:
        bmesh.ops.bevel(bm, geom=bm.edges[:], offset=bevel, segments=segments, profile=0.5, affect="EDGES")
    return add(bm, name, mat)


def prism(name, outline, place, depth, mat, bevel=0.003):
    """Solid from a 2D outline; place(u, v, d) puts it in the world, d running 0..depth."""
    bm = bmesh.new()
    front = [bm.verts.new(place(u, v, depth)) for u, v in outline]
    back = [bm.verts.new(place(u, v, 0)) for u, v in outline]
    n = len(outline)
    top = bm.faces.new(front)
    bm.faces.new(back[::-1])
    for i in range(n):
        bm.faces.new([front[i], back[i], back[(i + 1) % n], front[(i + 1) % n]])
    if bevel:
        bmesh.ops.bevel(bm, geom=list(top.edges), offset=bevel, segments=2, profile=0.5, affect="EDGES")
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    return add(bm, name, mat)


def rounded(corners, r, n=5):
    """Outline with its corners rounded."""
    out = []
    k = len(corners)
    for i in range(k):
        p, a, b = (Vector(corners[j % k]) for j in (i, i - 1, i + 1))
        d = min(r, (a - p).length / 2, (b - p).length / 2)
        s, e = p + (a - p).normalized() * d, p + (b - p).normalized() * d
        for t in (j / n for j in range(n + 1)):
            out.append(tuple(s * (1 - t) ** 2 + p * 2 * t * (1 - t) + e * t * t))
    return out


def tube(name, pts, r, mat, n=14, caps=True):
    pts = [Vector(p) for p in pts]

    def ring(i, j):
        d = (pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]).normalized()
        s = d.cross(Vector((0, 0, 1)) if abs(d.z) < 0.9 else Vector((1, 0, 0))).normalized()
        a = 2 * math.pi * j / n
        return pts[i] + (s * math.cos(a) + s.cross(d) * math.sin(a)) * r

    o = grid(name, ring, len(pts), n, mat, close_v=True)
    if caps:
        bm = bmesh.new()
        bm.from_mesh(o.data)
        bmesh.ops.holes_fill(bm, edges=[e for e in bm.edges if e.is_boundary])
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
        bm.to_mesh(o.data)
        bm.free()
    return o


def lathe(name, profile, mat, n, start=0.0):
    """Revolves (radius, x) points about the X axis."""
    return grid(
        name,
        lambda i, j: Vector((profile[j][1], profile[j][0] * math.cos(start + 2 * math.pi * i / n),
                             profile[j][0] * math.sin(start + 2 * math.pi * i / n))),
        n, len(profile), mat, close_u=True)


def mirror(o):
    c = o.copy()
    c.data = o.data.copy()
    c.data.transform(Matrix.Diagonal((-1, 1, 1, 1)))
    c.data.flip_normals()
    bpy.context.scene.collection.objects.link(c)
    return c


def both(o):
    return [o, mirror(o)]


# --- 1. The crew cab's front end and cab, shortened to a regular cab ---
DROP = {
    "Geom3D_rooflight", "Geom3D_rooflights",  # amber roof lights and their bases
    "Geom3D_.054",  # fender mast; the regular cab has the roof fin only
    "Geom3D_.003", "Geom3D_.004", "Geom3D_.006", "Geom3D_.011", "Geom3D_.013",  # front handle, chrome belt trim, pillars between doors
    "Geom3D_.021", "Geom3D_.022",  # fog lamps
    "Geom3D_.039", "Geom3D.009",  # the rear window's slider
    "Geom3D_.044", "Geom3D_.045",  # grille slats
    "Geom3D_.027", "Geom3D_.029", "Geom3D.444", "Geom3D.888",  # front brakes
    "Geom3D_.037", "Geom3D_.038",  # rear differential, drive shaft
    "Geom3D_Door_LEFT", "Geom3D_.009",  # door insides
}
# The rear door and its glass complete the front ones, as one part so the seam closes.
WITH = {"Geom3D_.002": "Geom3D_.010", "Geom3D_.008": "Geom3D_.014"}
CUT_FRONT, CUT_REAR = 0.50, -0.198  # what lies between them goes
# Where the rear part lands: handle, door edge and cab back as measured in the photos.
REAR_MAP = [(-1.10, -0.387), (-0.95, -0.205), (-0.81, -0.035), (-0.73, 0.055), (-0.49, 0.30), (CUT_REAR, CUT_FRONT)]
RECOLOR = {
    "Geom3D_.018": "Black piano",  # headlight surround, chrome on the crew cab
    "Geom3D_.005": "Material4", "Geom3D.001": "Material4",  # mirrors
    "Geom3D_.012": "Material4",  # door handle
    "Geom3D_.007": "headlamp-glass", "Geom3D.002": "Material4",
    "Geom3D_cablightrear": "lente branca",
    "Geom3D.010": "Vidro Fume",  # windshield: tinted like the side glass
    "Geom3D.003": "lente laranja",  # marker at the headlight's outer corner
}
# Share of the triangles kept in parts that are dense for how much of them shows.
THIN = {
    "Geom3D_Interior": 0.2, "Geom3D_Interior1": 0.4, "Geom3D_seats": 0.35, "Geom3D_.001": 0.5, "Geom3D_.055": 0.6,
    "Geom3D_.046": 0.35, "Geom3D_.018": 0.4, "Geom3D.004": 0.4, "Geom3D.005": 0.35, "Geom3D.006": 0.35,
    "Geom3D_.052": 0.35, "Geom3D_hood": 0.7, "Geom3D_Para lama": 0.8, "Geom3D_.019": 0.35, "Geom3D_.024": 0.6,
    "Geom3D_.023": 0.5, "Geom3D_.025": 0.5, "Geom3D_.047": 0.55, "Geom3D_lente farol": 0.6, "Geom3D_.053": 0.6, "Geom3D_.012": 0.5, "Geom3D_.051": 0.75,
    "Geom3D_.015": 0.4, "Geom3D_.016": 0.5, "Geom3D_.017": 0.4, "Geom3D_cablightrear": 0.4, "Geom3D_.005": 0.7,
}
MATERIAL_MAP = {"mirror-signal": "lente laranja", "*2": "wheel-steel", "*3": "wheel-steel"}


def load_cab():
    bpy.ops.import_scene.gltf(filepath=SOURCE)
    make_materials()
    parts = []
    for o in list(bpy.context.scene.objects):
        if o.type != "MESH":
            continue
        pts = [o.matrix_world @ Vector(c) for c in o.bound_box]
        lo = [min(p[i] for p in pts) for i in range(3)]
        hi = [max(p[i] for p in pts) for i in range(3)]
        used = {o.data.materials[p.material_index].name[4:].split(".")[0] for p in o.data.polygons}
        wheel = used & {"PNEUBF1", "*2", "*3", "Aluminio"}
        behind = hi[1] < -0.96 or lo[1] < -1.0
        right = lo[0] > -0.02 and hi[0] > 0.1  # mirrored from the left instead
        if o.name in DROP or wheel or behind or right:
            continue
        parts.append((o, hi[0] < 0.02, len(used), used))
    kept = []
    for o, left, _, used in parts:
        if o.name in WITH.values():
            continue
        bm = bmesh.new()
        bm.from_mesh(o.data)
        bm.transform(o.matrix_world)
        if o.matrix_world.determinant() < 0:
            bmesh.ops.reverse_faces(bm, faces=bm.faces[:])
        if o.name in WITH:
            other = bpy.data.objects[WITH[o.name]]
            me = other.data.copy()
            me.transform(other.matrix_world)
            if other.matrix_world.determinant() < 0:
                me.flip_normals()
            bm.from_mesh(me)
        bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=2e-4)
        if o.name == "Geom3D_seats":
            drop_pieces(bm, lambda c: c.y < -0.12)
        elif min(v.co.y for v in bm.verts) < CUT_FRONT and o.name not in ("Geom3D_.048",):
            shorten(bm)
        reshape(o.name, bm)
        for v in bm.verts:
            v.co = to_real(v.co)
        if not bm.faces:
            bm.free()
            continue
        mat = RECOLOR.get(o.name) or MATERIAL_MAP.get(min(used), min(used))
        for f in bm.faces:
            f.material_index = 0
        new = add(bm, "cab " + o.name, mat)
        for a in [a.name for a in new.data.attributes if a.name == "custom_normal"]:
            new.data.attributes.remove(new.data.attributes[a])
        if o.name in THIN:
            thin(new, THIN[o.name])
        if o.name == "Geom3D_.048":  # roof fin: on the passenger side in the photos
            old, new = new, mirror(new)
            bpy.data.objects.remove(old)
        kept += both(new) if left and o.name != "Geom3D_.048" else [new]
    kept.append(rear_pane())
    for o in list(bpy.context.scene.objects):
        if o not in kept:
            bpy.data.objects.remove(o)
    return kept


def rear_pane():
    """One pane over the crew cab's sliding rear window, level with the fixed glass beside it."""
    o = bpy.data.objects["cab Geom3D_.026"]
    near = sorted((v.co.z, v.co.y) for v in o.data.vertices if v.co.x > -0.30)  # its edge beside the slider
    ys = [near[0], near[-1]]
    zs = [lerp(1.42, 1.80, j / 6) for j in range(7)]
    return grid("rear pane", lambda i, j: Vector((lerp(-0.215, 0.215, i / 6), interp(ys, zs[j]) - 0.004 - 0.004 * (1 - (i / 3 - 1) ** 2), zs[j])),
                7, 7, "Vidro Fume", ref=(0, 0.5, 1.5))


def reshape(name, bm):
    """Tradesman differences: no fender flares, taller towing mirrors."""
    if name in ("Geom3D_Para lama", "Geom3D_.055"):
        for v in bm.verts:
            limit = interp(SIDE_SOURCE, v.co.z) + (0.002 if "lama" in name else -0.012)
            # The fender narrows toward the headlight.
            limit -= 0.035 * smooth(1.9, 2.45, v.co.y)
            v.co.x = max(-limit, min(limit, v.co.x))
    if name in ("Geom3D.001", "Geom3D_.007", "Geom3D.002"):
        for v in bm.verts:
            if v.co.z > 1.36:
                v.co.z = 1.36 + (v.co.z - 1.36) * 1.65


def thin(o, ratio):
    m = o.modifiers.new("thin", "DECIMATE")
    m.ratio = ratio
    me = bpy.data.meshes.new_from_object(o.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    o.modifiers.clear()
    o.data = me


def drop_pieces(bm, test):
    """Deletes the connected pieces whose centre passes the test."""
    seen, doomed = set(), []
    for v in bm.verts:
        if v in seen:
            continue
        piece, todo = [], [v]
        seen.add(v)
        while todo:
            x = todo.pop()
            piece.append(x)
            for e in x.link_edges:
                y = e.other_vert(x)
                if y not in seen:
                    seen.add(y)
                    todo.append(y)
        if test(sum((p.co for p in piece), Vector()) / len(piece)):
            doomed += piece
    bmesh.ops.delete(bm, geom=doomed, context="VERTS")


def shorten(bm):
    """Takes out the length between the cuts and closes the gap."""
    for y in (CUT_FRONT, CUT_REAR):
        bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], dist=1e-5,
                               plane_co=(0, y, 0), plane_no=(0, 1, 0))
    bmesh.ops.delete(bm, context="FACES",
                     geom=[f for f in bm.faces if CUT_REAR < f.calc_center_median().y < CUT_FRONT])
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
    for v in bm.verts:
        if v.co.y < (CUT_REAR + CUT_FRONT) / 2:
            v.co.y = interp(REAR_MAP, v.co.y)
            # The belt line slopes: level its step at the seam, fading out toward the door's rear edge.
            v.co.z -= 0.010 * smooth(1.15, 1.32, v.co.z) * (1 - smooth(1.36, 1.6, v.co.z)) * smooth(0.0, CUT_FRONT, v.co.y)
            v.co.z -= interp([(0, 0), (0.6, 0), (1.33, 0.01), (1.8, 0.023), (3, 0.023)], v.co.z)
    # Lay the rear part's cut edge onto the front part's.
    seam = [e for e in bm.edges if e.is_boundary and all(abs(v.co.y - CUT_FRONT) < 1e-3 for v in e.verts)]
    side = lambda e: e.link_faces[0].calc_center_median().y > CUT_FRONT
    fixed = [(e.verts[0].co.copy(), e.verts[1].co.copy()) for e in seam if side(e)]
    for v in {v for e in seam if not side(e) for v in e.verts}:
        near = min((near_point(v.co, a, b) for a, b in fixed), key=lambda p: (p - v.co).length, default=v.co)
        if (near - v.co).length < 0.02:
            v.co = near
    bmesh.ops.remove_doubles(bm, verts=[v for v in bm.verts if abs(v.co.y - CUT_FRONT) < 1e-3], dist=0.001)


def near_point(p, a, b):
    d = b - a
    t = max(0, min(1, (p - a).dot(d) / d.length_squared)) if d.length_squared else 0
    return a + d * t


def blend_seam(o, x):
    """Averages the normals along the seam (x in the exported frame), so the paint runs across it."""
    me = o.data
    normals = [Vector(c.vector) for c in me.corner_normals]
    tree = KDTree(len(me.loops))
    on = [l.index for l in me.loops if abs(me.vertices[l.vertex_index].co.x - x) < 1.5e-3]
    for i in on:
        tree.insert(me.vertices[me.loops[i].vertex_index].co, i)
    tree.balance()
    out = list(normals)
    for i in on:
        near = [normals[j] for _, j, _ in tree.find_range(me.vertices[me.loops[i].vertex_index].co, 0.015)]
        near = [n for n in near if n.dot(normals[i]) > 0.85]
        out[i] = sum(near, Vector()).normalized()
    me.normals_split_custom_set(out)


# --- 2. Bed ---
SIDE = [(to_real(Vector((0, 0, z))).z, x * 1.05) for z, x in SIDE_SOURCE]
side_x = lambda z: interp(SIDE, z)
CORNER = 0.055
GATE_X = 0.832  # half the tailgate and its gap (the spec sheet's 1535 mm is the opening behind it)
SIDE_LEN = BED_FRONT - (BED_REAR + CORNER)
ARC = CORNER * math.pi / 2
BOTTOM = 0.475
ARCH_R, ARCH_Z, ARCH_TOP = 0.485, 0.56, 1.035


def bed_skin(s, z, off=0.0):
    """Outer skin at path length s: along the side, round the corner, in to the tailgate."""
    x = side_x(z)
    if s <= SIDE_LEN:
        return Vector((x + off, BED_FRONT - s, z))
    if s <= SIDE_LEN + ARC:
        a = (s - SIDE_LEN) / CORNER
        r = CORNER + off
        return Vector((x - CORNER + r * math.cos(a), BED_REAR + CORNER - r * math.sin(a), z))
    t = s - SIDE_LEN - ARC  # 0..1 of the way in to the tailgate
    return Vector((lerp(x - CORNER, GATE_X, t), BED_REAR - off, z))


def arch_z(y):
    d = abs(y - AXLE_R)
    if d > ARCH_R:
        return BOTTOM
    return ARCH_Z + (ARCH_TOP - ARCH_Z) * (1 - (d / ARCH_R) ** 2.3) ** (1 / 2.3)


def bed():
    parts = []
    s0 = BED_FRONT - AXLE_R
    cols = [(s0 - ARCH_R) * i / 8 for i in range(8)] + [(s0 - ARCH_R - 1e-4)]
    cols += [s0 - ARCH_R * math.cos(math.pi * i / 26) for i in range(27)]
    cols += [s0 + ARCH_R + 1e-4] + [lerp(s0 + ARCH_R, SIDE_LEN, i / 6) for i in range(1, 7)]
    cols += [SIDE_LEN + 1e-4]
    cols += [SIDE_LEN + ARC * i / 6 for i in range(1, 7)] + [SIDE_LEN + ARC + 0.5, SIDE_LEN + ARC + 1]
    top = RAIL_Z - 0.012
    rows = 18

    def skin(i, j):
        s = cols[i]
        y = BED_FRONT - s
        inside = abs(s - s0) <= ARCH_R + 5e-5
        lo = arch_z(y) if inside and s < SIDE_LEN else BOTTOM + 0.155 * smooth(2.35, 2.72, s)
        if s > SIDE_LEN:
            lo = 0.80  # the bumper covers the corner's foot
        return bed_skin(s, lerp(lo, top, j / (rows - 1)))

    side = grid("bed side", skin, len(cols), rows, "body-paint", ref=(0, -1.7, 1))
    # The slivers where the wheel opening starts would crease the shading.
    bm = bmesh.new()
    bm.from_mesh(side.data)
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.calc_area() < 1e-5], context="FACES")
    bm.to_mesh(side.data)
    bm.free()
    parts += both(side)

    # Rolled edge of the wheel opening, and the dark liner behind it.
    ys = [AXLE_R - ARCH_R * math.cos(math.pi * i / 40) for i in range(41)]
    edge = [(y, arch_z(y)) for y in ys]
    edge = [(ys[0], BOTTOM)] + edge + [(ys[-1], BOTTOM)]
    parts += both(grid("bed arch lip", lambda i, j: Vector((side_x(edge[i][1]) + [0, 0.004, 0.002, -0.03][j],
                  AXLE_R + (edge[i][0] - AXLE_R) * [1, 0.996, 0.985, 0.98][j],
                  edge[i][1] - [0, 0.001, 0.007, 0.01][j] * (edge[i][1] > BOTTOM + 0.05))), len(edge), 4, "body-paint",
                  ref=(1.0, AXLE_R, 2.5)))
    parts += both(grid("bed arch liner", lambda i, j: Vector(([side_x(edge[i][1]) - 0.028, 0.66][j],
                  AXLE_R + (edge[i][0] - AXLE_R) * 0.99, edge[i][1] - 0.004)), len(edge), 2, "plastico"))

    parts += both(grid("bed arch inner", lambda i, j: Vector((0.66, edge[i][0], [0.80, max(0.80, edge[i][1])][j])), len(edge), 2, "plastico"))

    # Inside: floor, walls, wheel houses.
    floor = RAIL_Z - BOX_DEPTH
    front, rear = BED_FRONT - 0.045, BED_REAR + 0.05
    wall = 1.6869 / 2
    parts.append(box("bed floor", (-0.648, rear, floor - 0.02), (0.648, front, floor), "body-paint", 0))
    for i in range(9):
        x = lerp(-0.60, 0.60, i / 8)
        parts.append(box("bed rib", (x - 0.03, rear, floor - 0.004), (x + 0.03, front - 0.01, floor + 0.009), "body-paint", 0.005, 1))
    # Front wall, as wide as the sides, so the gap behind the cab is a thin line.
    wall_z = [lerp(BOTTOM, RAIL_Z - 0.014, j / 17) for j in range(18)]
    parts.append(grid("bed front", lambda i, j: Vector((side_x(wall_z[j]) * [-1, -0.99, 0.99, 1][i], BED_FRONT + [0, 0.004, 0.004, 0][i], wall_z[j])), 4, 18, "body-paint", ref=(0, -1, 1)))
    parts.append(box("bed front inside", (-wall, front - 0.004, floor - 0.02), (wall, front, RAIL_Z - 0.014), "body-paint", 0))
    for a in (-1, 1):
        # Rear face between the inner wall and the tailgate opening.
        g = sorted((a * GATE_X, a * (wall + 0.01)))
        parts.append(box("bed rear post", (g[0], BED_REAR + 0.004, floor - 0.1), (g[1], rear + 0.01, RAIL_Z - 0.014), "body-paint", 0))

    # Floor beside the wheel houses, and the houses: the liner's arch, raised.
    for y0, y1 in ((rear, AXLE_R - 0.45), (AXLE_R + 0.45, front)):
        parts += both(box("bed floor side", (0.64, y0, floor - 0.02), (wall, y1, floor), "body-paint", 0))
    hump = [(AXLE_R - 0.47 * math.cos(math.pi * i / 20), floor + 0.215 * math.sin(math.pi * i / 20) ** 0.6) for i in range(21)]
    foot = [(rear, floor)] + hump + [(front, floor)]  # the wall stands on the floor and the houses
    parts += both(grid("bed wall", lambda i, j: Vector((wall, foot[i][0], [foot[i][1], RAIL_Z - 0.012][j])), len(foot), 2, "body-paint", ref=(1, -1.7, 1)))
    parts += both(grid("wheel house top", lambda i, j: Vector((lerp(0.648, wall, j), *hump[i])), 21, 2, "body-paint", ref=(0.74, AXLE_R, 0.7)))
    parts += both(grid("wheel house side", lambda i, j: Vector((0.648, hump[i][0], lerp(floor - 0.01, hump[i][1], j))), 21, 2, "body-paint", ref=(1, AXLE_R, 1)))

    # Black rail caps, front and sides.
    cap = [(-0.012, -0.030), (0.003, -0.026), (0.004, -0.004), (-0.004, 0.0), (-0.075, 0.0), (-0.082, -0.004), (-0.082, -0.02)]
    x0 = side_x(RAIL_Z - 0.02)
    caps = [BED_FRONT + 0.002, BED_FRONT - 0.004, BED_REAR + 0.05, BED_REAR + 0.012, BED_REAR - 0.002]
    parts += both(grid("bed rail cap", lambda i, j: Vector((x0 + cap[j][0] - [0, 0, 0, 0.012, 0.04][i], caps[i], RAIL_Z + cap[j][1])),
                       5, len(cap), "Material4", ref=(0.87, -1.6, RAIL_Z - 0.1)))
    parts.append(box("bed front cap", (-x0 + 0.05, front - 0.01, RAIL_Z - 0.02), (x0 - 0.05, BED_FRONT + 0.003, RAIL_Z), "Material4", 0.004))
    # Sill under the tailgate, and the frame of the box.
    parts.append(box("bed sill", (-0.90, BED_REAR + 0.012, 0.77), (0.90, BED_REAR + 0.08, 0.820), "body-paint", 0.006))
    return parts


# --- 3. Tailgate ---
GATE_LO, GATE_HI = 0.824, RAIL_Z - 0.004
HANDLE_Z = (RAIL_Z - 0.154, RAIL_Z - 0.052)


def gate_y(x, z):
    """Relief of the tailgate's face."""
    a = abs(x)
    y = BED_REAR - 0.006
    y -= 0.016 * smooth(GATE_HI - 0.085, GATE_HI - 0.045, z)  # spoiler lip along the top
    crease = lerp(0.945, 1.012, smooth(0.39, 0.65, a))
    y += 0.016 * (1 - smooth(crease - 0.006, crease + 0.035, z)) * (1 - smooth(0.56, 0.78, a)) * smooth(GATE_LO, crease - 0.01, z)
    return y - 0.012 * (1 - (a / GATE_X) ** 2)  # slight crown


def tailgate():
    hw = GATE_X - 0.007
    nu, nv = 45, 35
    r = 0.008

    def face(i, j):
        x = lerp(-hw, hw, i / (nu - 1))
        # First and last rows turn the edge.
        t = (j - 1) / (nv - 3)
        z = lerp(GATE_LO, GATE_HI, min(1, max(0, t)))
        back = 0.05 if j in (0, nv - 1) else 0
        rim = min(x + hw, hw - x, z - GATE_LO, GATE_HI - z)
        return Vector((x, gate_y(x, z) + back + r * (1 - min(1, rim / r)) ** 2, z))

    parts = [grid("tailgate", face, nu, nv, "body-paint", ref=(0, 0, 1.1))]
    parts += [box("tailgate back", (-hw, BED_REAR + 0.03, GATE_LO), (hw, BED_REAR + 0.052, GATE_HI - 0.004), "body-paint", 0.004)]
    parts.append(box("tailgate cap", (-hw, gate_y(0.4, GATE_HI) - 0.001, GATE_HI - 0.008), (hw, BED_REAR + 0.054, GATE_HI + 0.004), "Material4", 0.003))
    # Handle: a black bezel with a dark scoop and the paddle.
    lo, hi = HANDLE_Z
    y = gate_y(0, sum(HANDLE_Z) / 2) - 0.001
    place = lambda u, v, d: Vector((u, y + 0.012 - d, v))
    outline = rounded([(-0.153, hi), (0.153, hi), (0.113, lo), (-0.113, lo)], 0.016)
    parts.append(prism("handle bezel", outline, place, 0.022, "Material4", 0.005))
    scoop = rounded([(-0.128, hi - 0.014), (0.128, hi - 0.014), (0.096, lo + 0.012), (-0.096, lo + 0.012)], 0.012)
    parts.append(prism("handle scoop", scoop, place, 0.0226, "Black piano", 0))
    paddle = rounded([(-0.106, hi - 0.020), (0.106, hi - 0.020), (0.094, hi - 0.050), (-0.094, hi - 0.050)], 0.008)
    parts.append(prism("handle paddle", paddle, place, 0.029, "Material4", 0.004))
    return parts


# --- 4. Taillights ---
LAMP_Z = (0.935, 1.295)


def taillights():
    """Wrap round the bed's rear corners: red above, two clear windows below."""
    lo, hi = LAMP_Z
    end = SIDE_LEN + ARC + 0.93

    def at(u, v, off):
        z = lerp(lo, hi, v)
        # The front edge leans forward toward the bottom.
        start = BED_FRONT + lerp(2.868, 2.915, v)
        # Even steps in metres: the last leg of bed_skin's path runs 0..1.
        inner = side_x(z) - CORNER - GATE_X
        total = (SIDE_LEN + ARC - start) + 0.93 * inner
        d = u * total
        s = start + d if d < SIDE_LEN + ARC - start else SIDE_LEN + ARC + (d - (SIDE_LEN + ARC - start)) / inner
        return bed_skin(min(s, end), z, off)

    def panel(name, u0, u1, v0, v1, mat, off, nu=20, nv=14, r=0.12, rim=0.0015):
        def f(i, j):
            u, v = i / (nu - 1), j / (nv - 1)
            ring = i in (0, nu - 1) or j in (0, nv - 1)
            uu, vv = u, v
            # Rounds the corners by pulling them in.
            for cu in (0, 1):
                for cv in (0, 1):
                    du, dv = abs(uu - cu), abs(vv - cv)
                    if du < r and dv < r * 0.6:
                        k = math.hypot(1 - du / r, 1 - dv / (r * 0.6))
                        if k > 1:
                            uu = cu + (1 if cu == 0 else -1) * r * (1 - (1 - du / r) / k)
                            vv = cv + (1 if cv == 0 else -1) * r * 0.6 * (1 - (1 - dv / (r * 0.6)) / k)
            return at(lerp(u0, u1, uu), lerp(v0, v1, vv), rim if ring else off)
        return grid(name, f, nu, nv, mat, ref=(0.5, -2.5, 1.1))

    parts = [panel("taillight", 0, 1, 0, 1, "lente vermelha", 0.010)]
    for name, v0, v1 in (("reverse", 0.37, 0.57), ("turn", 0.10, 0.33)):
        parts.append(panel(f"taillight {name} frame", 0.26, 0.84, v0, v1, "cromado", 0.0125, 14, 8, 0.12, 0.0108))
        parts.append(panel(f"taillight {name}", 0.30, 0.80, v0 + 0.025, v1 - 0.025, "headlamp-glass", 0.0145, 12, 6, 0.12, 0.0127))
    return [q for p in parts for q in both(p)]


# --- 5. Rear bumper, hitch, exhaust ---
def rear_bumper():
    parts = []
    half, r = 0.985, 0.13
    rear = REAR_END
    path = []  # (x, y, outward x, outward y), right side front to the centre
    y_side = BED_REAR + 0.17
    yc = rear + 0.022 + r
    path += [(half, lerp(y_side, yc, i / 3), 1, 0) for i in range(4)]
    for i in range(1, 11):
        a = math.pi / 2 * i / 10
        path.append((half - r + r * math.cos(a), yc - r * math.sin(a), math.cos(a), -math.sin(a)))
    xs = [0.80, 0.70, 0.60, 0.50, 0.44, 0.40, 0.37, 0.345, 0.32, 0.295, 0.27, 0.24, 0.16, 0.08]
    path += [(x, rear + 0.022 * (x / 0.855) ** 2, 0, -1) for x in xs]
    path = path + [(0, rear, 0, -1)] + [(-x, y, -nx, ny) for x, y, nx, ny in path[::-1]]

    def section(x):
        n = 1 - smooth(0.265, 0.385, abs(x))  # 1 in the plate's notch
        up = 0.012 * smooth(0.5, 0.95, abs(x))
        low = 0.500 + 0.03 * smooth(0.36, 0.62, abs(x))
        return [(-0.20, 0.79 + up), (lerp(-0.03, -0.135, n), 0.79 + up), (lerp(-0.008, -0.128, n), 0.784 + up),
                (lerp(0, -0.122, n), lerp(0.765, 0.77, n) + up), (lerp(0, -0.115, n), lerp(0.72, 0.695, n)),
                (lerp(0, -0.10, n), lerp(0.70, 0.676, n)), (lerp(0, -0.016, n), lerp(0.69, 0.672, n)),
                (lerp(0, -0.004, n), lerp(0.68, 0.664, n)), (0, 0.645), (-0.002, 0.565), (-0.010, 0.554),
                (-0.018, 0.550), (-0.022, 0.545), (-0.035, low + 0.006), (-0.045, low), (-0.20, low)]

    def f(i, j):
        x, y, nx, ny = path[i]
        o, z = section(x)[j]
        # Thin the section on the sides, where it runs along the bed.
        if abs(nx) > 0.5:
            o = max(o, -0.10)
        return Vector((x + nx * o, y + ny * o, z))

    parts.append(grid("rear bumper", f, len(path), 16, "Material4", ref=(0, -2.9, 0.68)))
    # Ribbed step pads.
    for a in (-1, 1):
        for k in range(5):
            x = sorted((a * 0.42, a * 0.86))
            y = rear + 0.055 + k * 0.022
            parts.append(box("step rib", (x[0], y - 0.006, 0.785), (x[1], y + 0.006, 0.803), "black-deck", 0.002, 1))
    # Plate recess (left empty), light covers either side.
    parts.append(box("plate panel", (-0.155, rear + 0.108, 0.688), (0.155, rear + 0.13, 0.785), "black-deck", 0.004))
    for a in (-1, 1):
        x = sorted((a * 0.18, a * 0.255))
        parts.append(box("bumper cover", (x[0], rear + 0.104, 0.688), (x[1], rear + 0.13, 0.782), "black-deck", 0.008, 3))
    # Hitch receiver.
    parts.append(box("hitch bar", (-0.42, -2.95, 0.47), (0.42, -2.87, 0.545), "plastico", 0.006))
    parts.append(box("hitch plate", (-0.115, rear + 0.06, 0.435), (0.115, -2.9, 0.53), "Material4", 0.012))
    for lo, hi in (((-0.045, rear + 0.02, 0.450), (0.045, rear + 0.10, 0.461)), ((-0.045, rear + 0.02, 0.529), (0.045, rear + 0.10, 0.540)),
                   ((-0.045, rear + 0.02, 0.450), (-0.034, rear + 0.10, 0.540)), ((0.034, rear + 0.02, 0.450), (0.045, rear + 0.10, 0.540))):
        parts.append(box("hitch receiver", lo, hi, "Material4", 0.002, 1))
    # Tailpipe, out behind the right rear wheel.
    bend = [(0.50, 0.9, 0.44), (0.50, -1.0, 0.44), (0.50, -1.4, 0.62), (0.52, -1.9, 0.66), (0.55, -2.35, 0.60), (0.62, -2.6, 0.56), (0.70, -2.80, 0.50), (0.78, -2.93, 0.455)]
    parts.append(tube("tailpipe", bend, 0.036, "wheel-steel", 16, caps=False))
    parts.append(tube("tailpipe tip", [(0.68, -2.765, 0.505), (0.79, -2.945, 0.449)], 0.043, "wheel-steel", 20, caps=False))
    parts.append(tube("tailpipe inside", [(0.68, -2.765, 0.505), (0.787, -2.94, 0.450)], 0.039, "plastico", 20))
    return parts


# --- 6. Under the truck ---
def chassis():
    parts = []
    for a in (-1, 1):
        x = sorted((a * 0.395, a * 0.47))
        for y0, y1, z0, z1 in ((2.35, 0.9, 0.52, 0.66), (0.92, -1.15, 0.42, 0.58), (-1.13, -2.55, 0.62, 0.76), (-2.53, -2.93, 0.54, 0.70)):
            parts.append(box("frame rail", (x[0], y1, z0), (x[1], y0, z1), "plastico", 0.01, 1))
        parts.append(tube("rear shock", [(a * 0.55, AXLE_R - 0.12, 0.36), (a * 0.48, AXLE_R - 0.30, 0.78)], 0.032, "plastico", 10))
        parts.append(tube("rear link", [(a * 0.52, AXLE_R + 0.05, 0.36), (a * 0.46, AXLE_R + 0.85, 0.48)], 0.03, "plastico", 10))
    for y in (0.75, -0.6, -2.5):
        parts.append(box("cross member", (-0.42, y - 0.05, 0.50), (0.42, y + 0.05, 0.57), "plastico", 0.01, 1))
    for y, r in ((AXLE_R, 0.055), (AXLE_F, 0.045)):
        parts.append(tube("axle", [(-0.80, y, HUB_Z), (0.80, y, HUB_Z)], r, "plastico", 14))
    parts.append(lathe("differential", [(0.001, -0.17), (0.09, -0.15), (0.15, -0.07), (0.165, 0), (0.15, 0.07), (0.09, 0.15), (0.001, 0.17)], "plastico", 18))
    parts[-1].data.transform(Matrix.Translation((0, AXLE_R - 0.02, HUB_Z)))
    parts.append(tube("drive shaft", [(0, AXLE_R + 0.1, HUB_Z + 0.02), (0, 0.6, 0.50)], 0.045, "plastico", 12))
    parts.append(box("fuel tank", (-0.80, -1.2, 0.40), (-0.49, 0.0, 0.64), "plastico", 0.03, 3))
    parts.append(box("transmission", (-0.2, 0.3, 0.38), (0.2, 1.7, 0.62), "plastico", 0.04, 2))
    parts.append(box("sill floor", (-0.80, -0.27, 0.47), (0.80, 1.2, 0.52), "plastico", 0.01, 1))
    return parts


# --- 7. Steel wheels and highway tires ---
def wheel():
    """One wheel at the origin, its outer side facing +X."""
    parts = []
    w = TIRE_W / 2
    R = TIRE_R
    g = 0.009
    # Half the profile, from the bead out over the sidewall to the tread's middle.
    half = [(0.228, w - 0.022), (0.240, w - 0.010), (0.262, w - 0.002), (0.300, w), (0.322, w - 0.001), (0.326, w + 0.0015),
            (0.334, w + 0.0015), (0.338, w - 0.003), (0.362, w - 0.010), (0.378, w - 0.020), (R - 0.004, w - 0.032),
            (R - 0.002, 0.056), (R - g, 0.053), (R - g, 0.043), (R, 0.040), (R, 0.012)]
    profile = half + [(r, -x) for r, x in half[::-1]]
    parts.append(lathe("tire", profile, "PNEUBF1", 48))
    # Rim: outer lip, bead seat, drop centre through to the inner lip.
    f = w - 0.012
    rim = [(0.226, f - 0.004), (0.238, f), (0.241, f - 0.004), (0.236, f - 0.010), (0.224, f - 0.012), (0.218, f - 0.022),
           (0.212, f - 0.045), (0.198, f - 0.058), (0.200, f - 0.13), (0.236, -f)]
    parts.append(lathe("rim", rim, "wheel-steel", 44))
    # Disc: a dished plate with eight openings at its edge.
    d = f - 0.052
    face = [(0.197, d - 0.022), (0.186, d - 0.012), (0.174, d + 0.004), (0.158, d + 0.013), (0.142, d + 0.016), (0.128, d + 0.012), (0.112, d + 0.006), (0.060, d + 0.006)]
    disc = lathe("disc", face + [(r, x - 0.007) for r, x in face[::-1]] + [face[0]], "wheel-steel", 40)
    cutters = bmesh.new()
    for k in range(8):
        a = 2 * math.pi * (k + 0.5) / 8
        bm = bmesh.new()
        bmesh.ops.create_cone(bm, cap_ends=True, segments=10, radius1=1, radius2=1, depth=0.2)
        m = Matrix.Rotation(a, 4, "X") @ Matrix.Translation((d, 0.166, 0)) @ Matrix.Rotation(math.pi / 2, 4, "Y") @ Matrix.Diagonal((0.030, 0.0155, 1, 1))
        bm.transform(m)
        me = bpy.data.meshes.new("t")
        bm.to_mesh(me)
        bm.free()
        cutters.from_mesh(me)
    c = add(cutters, "cutters", "wheel-steel")
    mod = disc.modifiers.new("holes", "BOOLEAN")
    mod.object, mod.operation, mod.solver = c, "DIFFERENCE", "EXACT"
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(disc.evaluated_get(dg))
    disc.modifiers.clear()
    disc.data = me
    bpy.data.objects.remove(c)
    parts.append(disc)
    # Hub cover and lug nuts.
    h = d + 0.006
    parts.append(lathe("hub", [(0.112, h - 0.002), (0.108, h + 0.010), (0.100, h + 0.014), (0.066, h + 0.016), (0.062, h + 0.030),
                               (0.056, h + 0.036), (0.030, h + 0.037), (0.0005, h + 0.037)], "wheel-steel", 28))
    for k in range(8):
        a = 2 * math.pi * k / 8
        nut = lathe("lug", [(0.0145, h + 0.008), (0.0145, h + 0.030), (0.011, h + 0.036), (0.0005, h + 0.037)], "wheel-steel", 8)
        nut.data.transform(Matrix.Translation((0, 0.084 * math.cos(a), 0.084 * math.sin(a))))
        parts.append(nut)
    parts.append(lathe("brake", [(0.0005, d - 0.06), (0.175, d - 0.06), (0.180, d - 0.07), (0.180, d - 0.10)], "plastico", 16))
    return parts


# --- 8. Grille and fog light inserts ---
def grille(front_y):
    """Black hexagon mesh with a plain bar. front_y(x) is where the crew cab's slats stood."""
    parts = []
    # The opening, (z, half width), slightly larger so the mesh ends behind its surround.
    opening = [(0.795, 0.46), (0.82, 0.60), (0.90, 0.612), (1.02, 0.60), (1.14, 0.565), (1.19, 0.54), (1.225, 0.44)]
    half = lambda z: interp(opening, z)
    lo, hi = opening[0][0], opening[-1][0]
    pitch, rise, flat = 0.118, 0.0215, 0.036  # a cell's width, a row's height, its level edges
    bm = bmesh.new()

    def strand(a, b, w=0.0042, depth=0.016):
        pts = []
        for t in (0, 1):
            x, z = lerp(a[0], b[0], t), lerp(a[1], b[1], t)
            pts.append((x, z))
        if any(z < lo or z > hi or abs(x) > half(z) for x, z in pts):
            return
        d = (Vector(pts[1]) - Vector(pts[0])).normalized()
        n = Vector((-d.y, d.x)) * w
        ring = []
        for x, z in pts:
            y = front_y(x) - 0.030
            ring.append([bm.verts.new(p) for p in (
                (x + n.x, y - depth, z + n.y), (x, y, z), (x - n.x, y - depth, z - n.y))])
        for k in range(2):
            bm.faces.new((ring[0][k], ring[0][k + 1], ring[1][k + 1], ring[1][k]))

    rows = int((hi - lo) / rise) + 2
    for r in range(rows):
        z = lo - 0.01 + r * rise
        for c in range(-6, 7):
            x = (c + (0.5 if r % 2 else 0)) * pitch
            strand((x - flat / 2, z), (x + flat / 2, z))
            for a in (-1, 1):
                nx = x + a * (pitch / 2 - flat / 2)
                strand((x + a * flat / 2, z), (nx, z + rise))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bm.normal_update()
    for f in bm.faces:
        if f.normal.y < -0.1:
            f.normal_flip()
    parts.append(add(bm, "grille mesh", "Material4"))
    # Bar across the middle, slotted toward its ends.
    mid = 1.035
    bar = [(-0.045, -0.040), (-0.012, -0.036), (-0.004, -0.030), (-0.004, 0.030), (-0.012, 0.036), (-0.045, 0.040)]
    n = 41

    def f(i, j):
        x = lerp(-0.595, 0.595, i / (n - 1))
        o, z = bar[j]
        return Vector((x, front_y(x) + o + 0.004, mid + z))

    parts.append(grid("grille bar", f, n, 6, "Material4", ref=(0, 2.4, mid)))
    for a in (-1, 1):
        xs = [a * lerp(0.31, 0.55, i / 12) for i in range(13)]
        parts.append(grid("grille slot", lambda i, j: Vector((xs[i], front_y(xs[i]) + 0.0015, mid + [-0.009, 0.009][j])), 13, 2, "Black piano", ref=(0, 2, mid)))
    return parts


def fog_inserts(probe):
    """Ribbed blanks where the crew cab has fog lamps. probe(x, z): depth of the bumper's opening."""
    x0, x1, z0, z1 = 0.672, 0.905, 0.535, 0.672
    parts = []
    y_at = lambda x: interp([(0.65, 2.565), (0.78, 2.535), (0.86, 2.50), (0.93, 2.44)], x)
    out = rounded([(x0, z1), (x1 - 0.01, z1), (x1, z0 + 0.04), (x1 - 0.03, z0), (x0 + 0.03, z0), (x0, z0 + 0.035)], 0.022)
    parts.append(prism("fog insert", out, lambda u, v, d: Vector((u, y_at(u) - 0.05 + d, v)), 0.02, "Material4", 0.003))
    for k in range(5):
        z = lerp(z0 + 0.026, z1 - 0.024, k / 4)
        xs = [lerp(x0 + 0.024, x1 - 0.026, i / 8) for i in range(9)]
        rib = [(-0.03, -0.010), (-0.008, -0.007), (-0.004, 0), (-0.008, 0.007), (-0.03, 0.010)]
        parts.append(grid("fog rib", lambda i, j: Vector((xs[i], y_at(xs[i]) + rib[j][0], z + rib[j][1])), 9, 5, "fog-rib", ref=(0.78, 2.3, z)))
    return [q for p in parts for q in both(p)]


# --- 9. Toolbox ---
def toolbox():
    """Diamond plate crossover box: its ends rest on the bed rails, behind the cab."""
    y0, y1 = BED_FRONT - 0.60, BED_FRONT - 0.09
    z = RAIL_Z + 0.002
    plate = "Metal_32_1K1"
    x = side_x(RAIL_Z - 0.03) - 0.012
    parts = [
        box("toolbox tub", (-0.80, y0 + 0.03, z - 0.33), (0.80, y1 - 0.03, z + 0.02), plate, 0.004),
        box("toolbox wings", (-x, y0 + 0.012, z), (x, y1 - 0.012, z + 0.085), plate, 0.004),
        box("toolbox lid", (-x - 0.008, y0, z + 0.080), (x + 0.008, y1, z + 0.118), plate, 0.007),
    ]
    for a in (-1, 1):
        cx = a * 0.60
        parts.append(box("toolbox latch plate", (cx - 0.052, y0 + 0.004, z + 0.012), (cx + 0.052, y0 + 0.02, z + 0.074), "Aluminio", 0.005))
        parts.append(box("toolbox latch cup", (cx - 0.034, y0 + 0.001, z + 0.022), (cx + 0.034, y0 + 0.01, z + 0.066), "Material4", 0.004))
        parts.append(box("toolbox latch paddle", (cx - 0.027, y0 - 0.004, z + 0.034), (cx + 0.027, y0 + 0.006, z + 0.061), "Aluminio", 0.004))
    return parts


# --- Assembly ---
def slat_line():
    """Front of the crew cab's grille slats as y(x), before they are dropped."""
    o = bpy.data.objects["Geom3D_.045"]
    pts = [to_real(o.matrix_world @ v.co) for v in o.data.vertices]
    bins = []
    for k in range(11):
        x = 0.06 * k
        near = [p.y for p in pts if abs(abs(p.x) - x) < 0.05]
        if near:
            bins.append((x, max(near)))
    return lambda x: interp(bins, abs(x))


def finish(objects, name):
    """Smooths, joins by material, and turns to +X forward, centred on the ground."""
    centre = (FRONT_END + REAR_END) / 2
    turn = Matrix.Rotation(-math.pi / 2, 4, "Z") @ Matrix.Translation((0, -centre, 0))
    groups = {}
    for o in objects:
        o.data.transform(turn @ o.matrix_world)
        o.matrix_world = Matrix()
        groups.setdefault(o.data.materials[0].name, []).append(o)
    out = []
    for mat, os in groups.items():
        bpy.ops.object.select_all(action="DESELECT")
        for o in os:
            o.select_set(True)
        bpy.context.view_layer.objects.active = os[0]
        if len(os) > 1:
            bpy.ops.object.join()
        o = bpy.context.view_layer.objects.active
        o.name = o.data.name = f"{name}_{mat.lower().replace(' ', '_')}"
        bpy.ops.object.shade_smooth_by_angle(angle=math.radians(32))
        if mat == "body-paint":
            blend_seam(o, to_real(Vector((0, CUT_FRONT, 0))).y - centre)
        out.append(o)
    return out


def export(objects, path):
    bpy.ops.object.select_all(action="DESELECT")
    for o in objects:
        o.select_set(True)
    bpy.ops.export_scene.gltf(filepath=path, use_selection=True, export_apply=True, export_yup=True,
                              export_texcoords=False, export_animations=False, export_skins=False)


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=SOURCE)
    line = slat_line()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    truck = load_cab()
    truck += bed() + tailgate() + taillights() + rear_bumper() + chassis() + grille(line) + fog_inserts(None)
    # Wheels: modelled once per side of the truck; turned, not mirrored, on the left.
    base = wheel()
    for y, track in ((AXLE_F, TRACK_F), (AXLE_R, TRACK_R)):
        for a in (1, -1):
            for o in base:
                c = o.copy()
                c.data = o.data.copy()
                c.data.transform(Matrix.Translation((a * track / 2, y, HUB_Z + (TIRE_R - HUB_Z))) @ Matrix.Rotation(0 if a > 0 else math.pi, 4, "Z"))
                bpy.context.scene.collection.objects.link(c)
                truck.append(c)
    for o in base:
        bpy.data.objects.remove(o)
    box_parts = toolbox()
    truck, tool = finish(truck, "ram2500_rc"), finish(box_parts, "toolbox")
    export(truck, f"{OUT}/RAM 2500HD RC.glb")
    export(tool, f"{OUT}/RAM 2500HD RC Toolbox.glb")
    bpy.ops.wm.save_as_mainfile(filepath=f"{OUT}/ram-rc.blend")
    for o in truck + tool:
        print("OUT", o.name, sum(len(p.vertices) - 2 for p in o.data.polygons))
    zs = [v.co for o in truck for v in o.data.vertices]
    print("BOUNDS", [(round(min(c[i] for c in zs), 3), round(max(c[i] for c in zs), 3)) for i in range(3)])


main()
