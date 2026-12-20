"""NX 12 / Python 3.6 journal for the isolated TC-B43 assembly and reopen checks."""
import ctypes as ct
import itertools
import json
import math
import os
import traceback
from pathlib import Path

import NXOpen
import NXOpen.Assemblies
import NXOpen.GeometricAnalysis
import NXOpen.Positioning

Constraint = NXOpen.Positioning.Constraint
SI = NXOpen.GeometricAnalysis.SimpleInterference
BASE, COVER = "housing_base", "housing_cover"
SHAFTS = ("high_speed_shaft", "intermediate_shaft", "low_speed_shaft")
BEARINGS = ("bearing_s1", "bearing_s2", "bearing_s3")
GEARS = ("gear_z2", "gear_z3", "gear_z4")
MOVING = (COVER,) + SHAFTS + BEARINGS + GEARS
SHIFT = (15.0, -10.0, 8.0)
IDENTITY = (1., 0., 0., 0., 1., 0., 0., 0., 1.)
PART = "gearbox_assembly_constrained.prt"


def origin(comp):
    p, _ = comp.GetPosition()
    return [p.X, p.Y, p.Z]


def distance(a, b):
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def face_data(face):
    # NX 12 Python omits UF.Modl.AskFaceData. Use the installed UFUN C API.
    kind, sign = ct.c_int(), ct.c_int()
    point, axis, box = (ct.c_double * 3)(), (ct.c_double * 3)(), (ct.c_double * 6)()
    radius, extra = ct.c_double(), ct.c_double()
    rc = ASK_FACE(ct.c_uint(face.Tag), ct.byref(kind), point, axis, box,
                  ct.byref(radius), ct.byref(extra), ct.byref(sign))
    if rc:
        raise RuntimeError("UF_MODL_ask_face_data returned " + str(rc))
    return kind.value, point, axis, box, radius.value


ASK_FACE = ct.CDLL("libufun.dll").UF_MODL_ask_face_data


class References:
    """Select analytic faces in prototype coordinates, then resolve occurrences."""
    def __init__(self, comps):
        self.comps = comps
        self.cache = {}

    def select(self, name, test):
        if name not in self.cache:
            self.cache[name] = [(f, face_data(f)) for b in self.comps[name].Prototype.Bodies
                                if b.IsSolidBody for f in b.GetFaces()
                                if f.SolidFaceType in (NXOpen.Face.FaceType.Cylindrical,
                                                       NXOpen.Face.FaceType.Planar)]
        for face, data in self.cache[name]:
            if test(*data):
                comp = self.comps[name]
                occurrence = comp.FindOccurrence(face)
                if occurrence is not None:
                    return comp, occurrence
        raise ValueError("Missing mating face on " + name)

    def cylinder(self, name, diameter, z, x=0.0):
        return self.select(name, lambda k, p, v, b, r:
                           k == 16 and abs(v[2]) > 0.999999 and abs(2*r - diameter) < 0.001
                           and abs(p[0]-x) < 0.001 and abs(p[1]) < 0.001 and b[2] < z < b[5])

    def plane(self, name, coordinate, index=2):
        return self.select(name, lambda k, p, v, b, r:
                           k == 22 and abs(v[index]) > 0.999999 and abs(p[index]-coordinate) < 0.001)


def constrain(session, assy, comps, design, spec, report):
    refs = References(comps)
    pos = assy.ComponentAssembly.Positioner
    mark = session.SetUndoMark(NXOpen.Session.MarkVisibility.Invisible, "TC-B43 mates")
    pos.ClearNetwork()
    pos.BeginAssemblyConstraints()
    net = pos.EstablishNetwork()
    net.MoveObjectsState = True
    fix = pos.CreateConstraint(True)
    fix.ConstraintType = Constraint.Type.Fix
    fix.CreateConstraintReference(comps[BASE], comps[BASE], False, False, False)
    fix.SetName("base_fixed")

    def mate(label, a, b, axis=False, opposed=False, offset=None):
        c = pos.CreateConstraint(True)
        c.ConstraintType = Constraint.Type.Touch if offset is None else Constraint.Type.Distance
        if axis:
            c.ConstraintAlignment = Constraint.Alignment.InferAlign
        else:
            c.ConstraintAlignment = Constraint.Alignment.ContraAlign if opposed else Constraint.Alignment.CoAlign
        for comp, face in (a, b):
            c.CreateConstraintReference(comp, face, axis, False, False)
        if offset is not None:
            c.SetExpression(str(offset))
        c.SetName(label)

    front = spec["housing"]["z_min"]
    plane, cyl = refs.plane, refs.cylinder
    mate("cover_split", plane(BASE, 0., 1), plane(COVER, 0., 1), opposed=True)
    for i, shaft in enumerate(SHAFTS):
        bearing = BEARINGS[i]
        seat = spec["bearings"]["shaft_" + "I" * (i+1)][0]
        x, z = design[shaft][0], seat["x_pos"]
        bore = cyl(BASE, seat["D"], z, x)
        if i == 0:
            mate("cover_bore", bore, cyl(COVER, seat["D"], z, x), axis=True)
            mate("cover_end", plane(BASE, front), plane(COVER, front))
        mate(shaft+"_axis", bore, cyl(shaft, seat["d"], z-design[shaft][2]), axis=True)
        mate(shaft+"_end", plane(BASE, front), plane(shaft, front-design[shaft][2]))
        mate(bearing+"_axis", bore, cyl(bearing, seat["D"], z-design[bearing][2]), axis=True)
        left = z - seat["B"]/2
        mate(bearing+"_end", plane(BASE, front), plane(bearing, left-design[bearing][2]),
             offset=left-front)

    for number, gear in enumerate(GEARS, 2):
        dims = spec["gears"]["gear_" + str(number)]
        shaft = SHAFTS[("shaft_I", "shaft_II", "shaft_III").index(dims["shaft"])]
        width, diameter = dims["b"], dims["bore_d"]
        start = design[gear][2] - design[shaft][2]
        mate(gear+"_axis", cyl(shaft, diameter, start+width/2),
             cyl(gear, diameter, width/2), axis=True)
        # Z2 and Z3 meet opposite sides of the intermediate shoulder.
        # Z4's journal continues into the thrust land, so use its far end.
        local = 0.0 if number == 3 else width
        mate(gear+"_end", plane(shaft, start+local), plane(gear, local), opposed=number != 4)

    net.Solve()
    net.ApplyToModel()
    net.EndDrag()
    pos.EndAssemblyConstraints()
    report["update_errors"] = session.UpdateManager.DoUpdate(mark)


def build(session, folder, data, report):
    create = session.Parts.FileNew()
    try:
        create.TemplateFileName = "model-plain-1-mm-template.prt"
        create.Units = NXOpen.Part.Units.Millimeters
        create.NewFileName = str(folder / PART)
        create.MakeDisplayedPart = True
        create.Commit()
    finally:
        create.Destroy()
    assy = session.Parts.Work
    design = data["placements"]
    comps = {}
    entries = {item["name"]: item for item in data["parts"]}
    report["initial"] = {}
    for name in (BASE,) + MOVING + tuple(sorted(set(design)-set(MOVING)-{BASE})):
        path = folder / Path(entries[name]["prt"]).name
        xyz = [float(v) + (delta if name in MOVING else 0.) for v, delta in zip(design[name], SHIFT)]
        refset = entries[name].get("refset", data.get("reference_set", "COURSE_SOLIDS"))
        comp, status = assy.ComponentAssembly.AddComponent(
            str(path), refset, name, NXOpen.Point3d(*xyz), NXOpen.Matrix3x3(*IDENTITY), -1, True)
        status.Dispose()
        comps[name] = comp
        report["initial"][name] = origin(comp)
        if distance(origin(comp), xyz) > 1e-6:
            raise ValueError("Incorrect starting position for " + name)
    spec = json.loads((folder / "gearbox_cad_spec.json").read_text(encoding="utf-8"))
    constrain(session, assy, comps, design, spec, report)
    report["solved_origins"] = {name: origin(comp) for name, comp in comps.items()}
    report["constraints"] = constraints(assy)
    assy.Save(NXOpen.BasePart.SaveComponents.FalseValue, NXOpen.BasePart.CloseAfterSave.FalseValue)
    close(assy)
    return (report["update_errors"] == 0 and len(report["constraints"]) == 22
            and all(c["solved"] for c in report["constraints"])
            and all(distance(xyz, design[n]) < 0.05 for n, xyz in report["solved_origins"].items()))


def constraints(assy):
    result = []
    for c in assy.ComponentAssembly.Positioner.Constraints:
        code = c.GetConstraintStatus()
        result.append(dict(name=c.Name, type=str(c.ConstraintType), status=str(code),
                           solved=code == Constraint.SolverStatus.Solved and not c.Suppressed))
    return result


def close(part):
    part.Close(NXOpen.BasePart.CloseWholeTree.TrueValue, NXOpen.BasePart.CloseModified.CloseModified, None)


def interference(assy, bodies, required):
    results = {"method": "InterferenceSolid", "clear": 0, "contacts": [], "overlaps": [], "unknown": []}
    touching = set()
    check = assy.AnalysisManager.CreateSimpleInterferenceObject()
    try:
        for (a, i, first), (b, j, second) in itertools.combinations(bodies, 2):
            check.Reset()
            check.InterferenceType = SI.InterferenceMethod.InterferenceSolid
            check.FirstBody.Value = first
            check.SecondBody.Value = second
            code = check.PerformCheck()
            if code == SI.Result.NoInterference:
                results["clear"] += 1
            elif code == SI.Result.OnlyEdgesOrFacesInterfere:
                results["contacts"].append([a, i, b, j])
                touching.add(frozenset((a, b)))
            elif code == SI.Result.InterferenceExists:
                results["overlaps"].append([a, i, b, j])
            else:
                results["unknown"].append([a, i, b, j, str(code)])
    finally:
        check.Destroy()
    results["checked_pairs"] = results["clear"] + sum(len(results[key]) for key in
                                                       ("contacts", "overlaps", "unknown"))
    results["missing_required_contacts"] = [pair for pair in required if frozenset(pair) not in touching]
    return results


def verify(session, folder, data, report):
    assy, status = session.Parts.OpenBaseDisplay(str(folder / PART))
    try:
        report["load_errors"] = status.NumberUnloadedParts
    finally:
        status.Dispose()
    design = data["placements"]
    components = report["components"] = {}
    bodies = []
    children = list(assy.ComponentAssembly.RootComponent.GetChildren())
    # NX capitalizes instance names, including mixed-case suffixes such as seal_L.
    names = {n.upper(): n for n in design}
    for comp in children:
        name = names[comp.Name.upper()]
        xyz = origin(comp)
        actual = Path(comp.Prototype.FullPath).resolve()
        components[name] = dict(origin=xyz, expected=design[name], refset=comp.ReferenceSet,
                                       prototype=str(actual), error_mm=distance(xyz, design[name]),
                                       local=actual == (folder / (name+".prt")).resolve())
        solids = [comp.FindOccurrence(b) for b in comp.Prototype.Bodies if b.IsSolidBody]
        if None in solids or len(solids) != data["expected_solids"][name]:
            raise ValueError("Unexpected solid count or missing occurrence: " + name)
        bodies.extend((name, i, body) for i, body in enumerate(solids))
    report["solid_count"] = len(bodies)
    report["max_error_mm"] = max(v["error_mm"] for v in components.values())
    report["constraints"] = constraints(assy)
    si = report["simple_interference"] = interference(assy, bodies, data["required_contacts"])
    close(assy)
    return (len(children) == len(design) and set(components) == set(design)
            and not report["load_errors"] and report["max_error_mm"] < 0.05
            and all(v["local"] and v["refset"] in ("COURSE_SOLIDS", "MODEL")
                    for v in components.values())
            and len(report["constraints"]) == 22 and all(c["solved"] for c in report["constraints"])
            and si["checked_pairs"] == len(bodies)*(len(bodies)-1)//2
            and not si["overlaps"] and not si["unknown"]
            and not si["missing_required_contacts"])


def main():
    session = NXOpen.Session.GetSession()
    folder = Path(os.environ["STAGE3_FOLDER"])
    result = Path(os.environ["STAGE3_RESULT"])
    mode = os.environ["STAGE3_MODE"]
    report = dict(status="FAIL", mode=mode, folder=str(folder), pid=os.getpid(),
                  perturbed=list(MOVING), offset_mm=SHIFT)
    try:
        opts = session.Parts.LoadOptions
        opts.UsePartialLoading = False
        opts.UseLightweightRepresentations = False
        opts.ComponentLoadMethod = NXOpen.LoadOptions.LoadMethod.FromDirectory
        data = json.loads((folder / "assembly_placements.json").read_text(encoding="utf-8"))
        action = build if mode == "build" else verify
        if action(session, folder, data, report):
            report["status"] = "PASS"
    except Exception:
        report["traceback"] = traceback.format_exc()
    result.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(report.get("traceback", report["status"]))


if __name__ == "__main__":
    main()
