"""Local material sections from NX binary STL in the assembly coordinate frame."""
import json
import numpy as np
import shapely as sh
from ezdxf.path import make_path
from trimesh import Trimesh
from trimesh.intersections import mesh_plane


def material(mesh, normal_axis, value, axes):
    # Nudge off coincident triangle edges, below STL export tolerance.
    normal = np.eye(3)[normal_axis]
    lines = mesh_plane(mesh, normal, normal * (value + 1e-5))
    if not len(lines):
        return sh.Polygon()
    edges = sh.set_precision(sh.linestrings(lines[:, :, list(axes)]), 1e-6)
    network = sh.union_all(edges)
    region = sh.build_area(network)
    if region.is_empty or not region.is_valid or network.difference(region.boundary).length > .01:
        raise ValueError("Open or ambiguous NX section contours")
    return region


def wave(cx, cy, rx, ry):
    t = np.linspace(0, 2*np.pi, 161)
    r = 1 + .045*np.sin(9*t)
    return sh.Polygon(np.column_stack((cx+rx*r*np.cos(t), cy+ry*r*np.sin(t))))


def strokes(s, geometry, layer):
    for part in sh.get_parts(geometry):
        if part.geom_type in ("LineString", "LinearRing") and part.length > .001:
            s.m.add_lwpolyline(list(part.coords), dxfattribs={"layer": layer})


def cut_projection(s, entities, mask, layer):
    # Keep original arcs and splines outside the local cut.
    for entity in entities:
        path = make_path(entity)
        points = [(v.x, v.y) for v in path.flattening(.015)]
        if len(points) < 2:
            continue
        line = sh.LineString(points)
        if line.intersects(mask):
            strokes(s, line.difference(mask), layer)
            s.m.delete_entity(entity)


def local_sections(s, case, cad, projected, x0, axis, side_x, z_mid, thick):
    folder = case / "cad"
    pos = json.loads((folder/"assembly_placements.json").read_bytes())["placements"]
    scale = s.scale
    h = cad["housing"]
    cache = {}
    records = []
    def mesh(name):
        if name not in cache:
            tri = np.fromfile(folder/(name+".stl"), dtype="3f4,(3,3)f4,u2", offset=84)["f1"]
            vertices = tri.reshape(-1, 3).astype(float) + np.array(pos[name])
            cache[name] = Trimesh(vertices, np.arange(len(vertices)).reshape(-1, 3), process=False)
        return cache[name]

    def window(view, label, plane, center, radius, names, uncut=(), profile=None):
        side = view == "side"
        normal, axes = {"main": (2, (0, 1)), "side": (0, (2, 1)),
                        "top": (1, (0, 2))}[view]
        def paper(xy):
            x, y = xy.T
            if view == "top":
                return np.column_stack((x0+x*scale, s.boxes["top"]["ymax"]-(y-z_start)*scale))
            u = side_x + (z_mid-x)*scale if side else x0+x*scale
            return np.column_stack((u, axis+y*scale))
        boundary = wave(*center, *radius)
        if view == "top":
            # Limit the window to the bearing seat. The casing split face is
            # already rendered separately, including its holes.
            boundary = sh.box(center[0]-radius[0], center[1]-radius[1],
                              center[0]+radius[0], center[1]+radius[1])
        mask = sh.transform(boundary if profile is None else profile, paper)
        parts = {}
        for name in names:
            face = material(mesh(name), normal, plane, axes)
            shape = sh.transform(face, paper)
            if shape.intersection(mask).area > .001:
                parts[name] = shape
        missing = set(names) - parts.keys() - (set(uncut) if profile is not None else set())
        if missing:
            raise ValueError(f"{label}: missing material {sorted(missing)}")
        cut_projection(s, projected[view], mask, thick)
        projected[view] = [e for e in projected[view] if e.is_alive]
        areas = {}
        for idx, (name, shape) in enumerate(parts.items()):
            if view=="top" and name.startswith("bearing_s"):
                areas[name] = round(shape.intersection(mask).area/scale**2,4)
                continue
            strokes(s, shape.boundary.intersection(mask), thick)
            clipped = shape.intersection(mask)
            areas[name] = round(clipped.area / scale**2, 4)
            if name in uncut:
                continue
            for poly in sh.get_parts(clipped):
                if poly.geom_type == "Polygon" and poly.area > .001:
                    s.hatch(list(poly.exterior.coords)[:-1],
                            [list(i.coords)[:-1] for i in poly.interiors],
                            pitch=2.1, angle=90*(idx % 2))
        if view != "top":
            strokes(s, mask.boundary.intersection(sh.union_all(list(parts.values()))), "波浪线")
        records.append(dict(view=view, feature=label, plane_mm=plane, areas_mm2=areas,
                            unhatched=list(uncut), bounds=list(mask.bounds)))

    vx, _, vz = pos["breather"]
    window("main", "vent", vz, (vx, h["cover_height"]), (24, 26),
           ["housing_cover", "breather"])
    ix, iy, iz = pos["inspection_cover"]
    window("main", "inspection", iz, (ix, iy), (cad["hardware"]["inspection_cover"]["lx"]*.64, 20),
           ["housing_cover", "inspection_gasket", "inspection_cover"])
    bx, _, bz = pos["bolt_1"]
    window("main", "split_bolt", bz, (bx, 0), (h["flange_width"]*.43, 35),
           ["housing_cover", "washer_1", "housing_base", "nut_1", "bolt_1"],
           {"bolt_1", "nut_1", "washer_1"})
    dx, dy, dz = pos["drain_plug"]
    window("main", "drain", dz, (h["x_min"], dy), (28, 23),
           ["housing_base", "drain_gasket", "drain_plug"], {"drain_plug"})
    _, py, pz = pos["oil_dipstick"]
    window("main", "oil_indicator", pz, (h["x_max"], py), (24, 20),
           ["housing_base", "oil_dipstick"], {"oil_dipstick"})
    b = max(cad["bearings"]["shaft_III"], key=lambda v:v["x_pos"])
    window("side", "output_support", pos["low_speed_shaft"][0],
           (b["x_pos"], 0), (b["B"]/2+30, b["D"]/2+14),
           ["housing_base", "bearing_s3", "housing_cover", "end_caps",
            "low_speed_shaft", "seal_R"], {"low_speed_shaft"})
    z_start = z_mid - s.views["top"]["bbox"]["height"]/2
    for i, (key, shaft) in enumerate(zip(("shaft_I", "shaft_II", "shaft_III"),
            ("high_speed_shaft", "intermediate_shaft", "low_speed_shaft")), 1):
        for brg in cad["bearings"][key]:
            window("top", f"{key}_{brg['side']}", 0, (pos[shaft][0], brg["x_pos"]),
                   (brg["D"]/2, brg["B"]/2), [f"bearing_s{i}", shaft], {shaft})
            draw_bearing_symbol(s, x0+pos[shaft][0]*scale,
                                s.boxes["top"]["ymax"]-(brg["x_pos"]-z_start)*scale,
                                brg, thick)
        if h.get("support_design"):
            seat = h["support_design"]["supports"][i-1]
            x = seat["axis"]
            for end in seat["ends"]:
                flange = sh.box(x+seat["left"], min(end["outside"],end["seat"]),
                                x+seat["right"], max(end["outside"],end["seat"]))
                neck = sh.box(x-end["register_d"]/2, min(end["seat"],end["abutment"]),
                              x+end["register_d"]/2, max(end["seat"],end["abutment"]))
                names = ["end_caps",shaft]
                if end["through"]:
                    names.append("seal_"+end["side"])
                window("top", end["code"], 0, (x,end["seat"]), (1,1), names, {shaft},
                       profile=flange.union(neck))
    s.details["mesh_sections"] = records
    s.details["bearing_display"] = "schematic; only d, D, B and location are dimensional"
    return {j: mesh(f"gear_z{j}") for j in (2, 4)}


def draw_bearing_symbol(s, cx, cy, bearing, thick):
    """Schematic only, not rolling element manufacturing geometry."""
    half = bearing["B"]*s.scale/2
    for sign in (-1,1):
        inner = cx+sign*bearing["d"]*s.scale/2
        outer = cx+sign*bearing["D"]*s.scale/2
        mid = (inner+outer)/2
        wall = abs(outer-inner)
        s.m.add_lwpolyline([(inner,cy-half),(outer,cy-half),(outer,cy+half),(inner,cy+half)],
                           close=True,dxfattribs={"layer":thick})
        if bearing["bearing_type"] == "deep_groove_ball":
            r = min(wall*.32,half*.75)
            s.m.add_circle((mid,cy),r,dxfattribs={"layer":thick})
            for direction in (-1,1):
                s.line((mid+direction*r,cy-half),(mid+direction*r,cy+half),thick)
        elif bearing["bearing_type"] == "tapered_roller" and bearing.get("arrangement") == "face_to_face_X":
            # Larger roller ends towards the outside on an X pair.
            outward = 1 if bearing["side"]=="left" else -1
            pts=[]
            for radial,axial in [(-.25,-.72),(.15,-.72),(.34,.72),(-.24,.72)]:
                pts.append((mid+sign*wall*radial,cy+outward*half*axial))
            s.m.add_lwpolyline(pts,close=True,dxfattribs={"layer":thick})
            for r1,r2 in [(-.32,-.31),(.17,.41)]:
                s.line((mid+sign*wall*r1,cy-outward*half),(mid+sign*wall*r2,cy+outward*half),thick)
        else:
            # Generic bearing symbol where internal topology is unknown.
            s.line((inner,cy-half),(outer,cy+half),thick)
            s.line((inner,cy+half),(outer,cy-half),thick)


def gear_pairs(s, cad, projected, wheels, point, thick, thin, axis):
    """Replace dense visible tooth edges with pitch lines and wheel sections.
    The pinion is shown unsectioned. The mating wheel is cut at Y=0.
    """
    for i, j in ((1, 2), (3, 4)):
        pin, wheel = (cad["gears"][f"gear_{n}"] for n in (i, j))
        xp, xw = (cad["shafts"][g["shaft"]]["y_pos_mm"] for g in (pin, wheel))
        def box(g, x):
            return sh.box(*point(x-g["da"]/2, g["x_center_mm"]+g["b"]/2),
                          *point(x+g["da"]/2, g["x_center_mm"]-g["b"]/2))
        pbox, wbox = box(pin, xp), box(wheel, xw)
        if not pbox.intersects(wbox):
            raise ValueError("Disjoint gear envelopes")
        cut_projection(s, projected["top"], pbox.union(wbox), thick)
        projected["top"] = [e for e in projected["top"] if e.is_alive]
        strokes(s, pbox.boundary, thick)
        strokes(s, wbox.boundary.difference(pbox), thick)
        for gear, x in ((pin, xp), (wheel, xw)):
            z = gear["x_center_mm"]
            for side in (-1, 1):
                u = x + side*gear["d"]/2
                s.line(point(u, z-gear["b"]/2), point(u, z+gear["b"]/2), axis)
        # Short parallel strokes indicate helix hand on the uncut pinion.
        beta = np.deg2rad(abs(pin["beta_deg"]))
        if beta:
            dz = min(pin["b"]*.35, pin["df"]*.23/max(np.tan(beta), .001))
            dx = dz*np.tan(beta)*(1 if pin["helix_hand"] == "RH" else -1)
            for off in (-.14, 0, .14):
                x = xp + off*pin["df"]
                s.line(point(x-dx, pin["x_center_mm"]-dz),
                       point(x+dx, pin["x_center_mm"]+dz), thin)
        # Preserve hub, recesses and through holes from the actual mesh.
        z = wheel["x_center_mm"]
        root = sh.box(xw-wheel["df"]/2, z-wheel["b"]/2, xw+wheel["df"]/2, z+wheel["b"]/2)
        region = material(wheels[j], 1, 0, (0, 2)).intersection(root)
        if region.area <= 0:
            raise ValueError("Empty wheel section")
        for poly in sh.get_parts(region):
            if poly.geom_type != "Polygon" or poly.area < .001:
                continue
            outer = [point(x, z0) for x,z0 in list(poly.exterior.coords)[:-1]]
            holes = [[point(x,z0) for x,z0 in list(hole.coords)[:-1]] for hole in poly.interiors]
            s.hatch(outer, holes, pitch=2.3)
            for ring in [outer]+holes:
                s.m.add_lwpolyline(ring, close=True, dxfattribs={"layer":thick})
