# -*- coding: utf-8 -*-
"""Strict Python 3.6 NXOpen journal for building a two-stage cylindrical gearbox assembly.

Executed offline by Siemens NX 12.0 (run_journal.exe / python36.dll).
IMPORTANT: Must remain 100% compatible with Python 3.6.5:
- NO `from __future__ import annotations`
- NO walrus operator `:=`
- NO `match` / `case`
- NO `X | Y` union types
- NO `dataclasses`
"""

import ctypes as ct
import json
import math
import os
import sys
import traceback

import NXOpen
import NXOpen.Assemblies
import NXOpen.Features
import NXOpen.GeometricAnalysis
import NXOpen.GeometricUtilities
import NXOpen.Positioning
import NXOpen.UF


def _ensure_dir(path):
    if not os.path.exists(path):
        os.makedirs(path)


def _new_mm_part(the_session, prt_path):
    if os.path.exists(prt_path):
        os.remove(prt_path)
    file_new = the_session.Parts.FileNew()
    file_new.TemplateFileName = "model-plain-1-mm-template.prt"
    file_new.UseBlankTemplate = False
    file_new.ApplicationName = "ModelTemplate"
    file_new.Units = NXOpen.Part.Units.Millimeters
    file_new.NewFileName = prt_path
    file_new.MakeDisplayedPart = True
    file_new.Commit()
    file_new.Destroy()
    return the_session.Parts.Work


def _save_and_export_stl(the_session, work_part, prt_path, stl_path, chordal_tol=0.08):
    solids=[b for b in work_part.Bodies if b.IsSolidBody]
    tags=set(b.Tag for b in solids)
    if solids and not any(rs.Name=="COURSE_SOLIDS" for rs in work_part.GetAllReferenceSets()):
        rs=work_part.CreateReferenceSet()
        rs.SetName("COURSE_SOLIDS")
        rs.AddObjectsToReferenceSet(solids)
        assert set(o.Tag for o in rs.AskAllDirectMembers())==tags
    work_part.Save(
        NXOpen.BasePart.SaveComponents.TrueValue,
        NXOpen.BasePart.CloseAfterSave.FalseValue,
    )
    if os.path.exists(stl_path):
        os.remove(stl_path)
    bodies = list(work_part.Bodies)
    if bodies:
        stl_creator = the_session.DexManager.CreateStlCreator()
        stl_creator.AutoNormalGen = True
        stl_creator.ChordalTol = float(chordal_tol)
        stl_creator.AdjacencyTol = float(chordal_tol)
        stl_creator.OutputFile = stl_path
        stl_creator.ExportSelectionBlock.Add(bodies)
        stl_creator.Commit()
        stl_creator.Destroy()


def _create_cylinder(work_part, diameter, height, origin, direction, boolean_type, target_bodies=None):
    cyl_builder = work_part.Features.CreateCylinderBuilder(NXOpen.Features.Feature.Null)
    cyl_builder.Type = NXOpen.Features.CylinderBuilder.Types.AxisDiameterAndHeight
    cyl_builder.Diameter.RightHandSide = "{0:.6f}".format(float(diameter))
    cyl_builder.Height.RightHandSide = "{0:.6f}".format(float(height))
    cyl_builder.Origin = NXOpen.Point3d(float(origin[0]), float(origin[1]), float(origin[2]))
    cyl_builder.Direction = NXOpen.Vector3d(float(direction[0]), float(direction[1]), float(direction[2]))
    cyl_builder.BooleanOption.Type = boolean_type
    if target_bodies:
        cyl_builder.BooleanOption.SetTargetBodies(target_bodies)
    feat = cyl_builder.CommitFeature()
    cyl_builder.Destroy()
    return feat


def _create_block(work_part, origin, lx, ly, lz, boolean_type, target_bodies=None):
    blk_builder = work_part.Features.CreateBlockFeatureBuilder(NXOpen.Features.Feature.Null)
    blk_builder.Type = NXOpen.Features.BlockFeatureBuilder.Types.OriginAndEdgeLengths
    blk_builder.SetOriginAndLengths(
        NXOpen.Point3d(float(origin[0]), float(origin[1]), float(origin[2])),
        "{0:.6f}".format(float(lx)),
        "{0:.6f}".format(float(ly)),
        "{0:.6f}".format(float(lz)),
    )
    if target_bodies:
        types = NXOpen.Features.Feature.BooleanType
        add = boolean_type == NXOpen.GeometricUtilities.BooleanOperation.BooleanType.Unite
        blk_builder.SetBooleanOperationAndTarget(types.Unite if add else types.Subtract, target_bodies[0])
    feat = blk_builder.CommitFeature()
    blk_builder.Destroy()
    return feat


def round_shoulder(wp, at, diameter, radius):
    edges=[]
    for body in wp.Bodies:
        for edge in body.GetEdges():
            a,b=edge.GetVertices()
            if abs(a.Z-at)<0.0001 and abs(b.Z-at)<0.0001 and abs(math.hypot(a.X,a.Y)-diameter/2)<0.0001 and abs(edge.GetLength()-math.pi*diameter)<0.001:
                edges.append(edge)
    if len(edges)!=1:
        raise ValueError('shoulder edge count '+str(len(edges)))
    builder=wp.Features.CreateEdgeBlendBuilder(NXOpen.Features.Feature.Null)
    try:
        collector=wp.ScCollectors.CreateCollector()
        collector.ReplaceRules([wp.ScRuleFactory.CreateRuleEdgeDumb(edges)],False)
        builder.AddChainset(collector,str(radius))
        builder.CommitFeature().SetName('SHAFT_SHOULDER_RADIUS')
    finally:
        builder.Destroy()


def hex_stock(work_part,flats,b_width,axial=0):
    radius=flats/math.sqrt(3)
    pts=[(radius*math.cos(i*math.pi/3),radius*math.sin(i*math.pi/3)) for i in range(6)]
    lines = []
    num_pts = len(pts)
    for idx in range(num_pts):
        p1 = pts[idx]
        p2 = pts[(idx + 1) % num_pts]
        line = work_part.Curves.CreateLine(
            NXOpen.Point3d(p1[0], p1[1], 0.) if axial else NXOpen.Point3d(p1[0], 0.0, p1[1]),
            NXOpen.Point3d(p2[0], p2[1], 0.) if axial else NXOpen.Point3d(p2[0], 0.0, p2[1]),
        )
        lines.append(line)

    section = work_part.Sections.CreateSection(0.0095, 0.01, 0.5)
    rule = work_part.ScRuleFactory.CreateRuleCurveDumb(lines)
    section.AddToSection(
        [rule],
        NXOpen.NXObject.Null,
        NXOpen.NXObject.Null,
        NXOpen.NXObject.Null,
        NXOpen.Point3d(0.0, 0.0, 0.0),
        NXOpen.Section.Mode.Create,
        False,
    )

    extrude_builder = work_part.Features.CreateExtrudeBuilder(NXOpen.Features.Feature.Null)
    extrude_builder.Section = section
    extrude_builder.Direction = work_part.Directions.CreateDirection(
        NXOpen.Point3d(0.0, 0.0, 0.0),
        NXOpen.Vector3d(0.,0.,float(axial)) if axial else NXOpen.Vector3d(0.0, 1.0, 0.0),
        NXOpen.SmartObject.UpdateOption.WithinModeling,
    )
    extrude_builder.Limits.StartExtend.Value.RightHandSide = "0.0"
    extrude_builder.Limits.EndExtend.Value.RightHandSide = "{0:.6f}".format(b_width)
    extrude_builder.BooleanOperation.Type = NXOpen.GeometricUtilities.BooleanOperation.BooleanType.Create
    extrude_builder.CommitFeature().SetName("HEXAGON")
    extrude_builder.Destroy()

def _capsule(part, key, zbase, cut):
    # Rounded Type A key, two end mills and connecting flat.
    op = NXOpen.GeometricUtilities.BooleanOperation.BooleanType
    w = float(key['width'])
    sign = key['side']
    radius = key['diameter']/2.0
    floor = radius-key['depth']
    height = key['depth']+1.0 if cut else key['height']
    z = key['z']-zbase if cut else 0.0
    first = z+w/2.0
    last = z+key['length']-w/2.0
    y = floor if sign>0 else -floor-height
    body = list(part.Bodies)[0] if cut else None
    feat = _create_block(part,(-w/2.0,y,first),w,height,last-first,
                         op.Subtract if cut else op.Create,[body] if cut else None)
    feat.SetName('KEYWAY_FLAT' if cut else 'KEY_FLAT')
    for pos in (first,last):
        _create_cylinder(part,w,height,(0.0,y,pos),(0.0,1.0,0.0),
                        op.Subtract if cut else op.Unite,[list(part.Bodies)[0]])


def build_accessory(session, path, stl, item):
    wp = _new_mm_part(session,path)
    op = NXOpen.GeometricUtilities.BooleanOperation.BooleanType
    kind=item['kind']
    if kind=='cap_screw':
        sign=item['direction']
        hex_stock(wp,item['flats'],item['head'],axial=-sign)
        _create_cylinder(wp,item['od'],item['length'],(0,0,0),(0,0,sign),op.Unite,
                         [list(wp.Bodies)[0]]).SetName('NOMINAL_CAP_SHANK')
    elif kind in ('nut','bolt'):
        hex_stock(wp,item['flats'],item.get('head',item['length']))
        target=list(wp.Bodies)[0]
        if kind=='bolt':
            _create_cylinder(wp,item['od'],item['length'],(0,-item['length'],0),(0,1,0),op.Unite,[target]).SetName('SHANK')
        else:
            _create_cylinder(wp,item['bore'],item['length']+2,(0,-1,0),(0,1,0),op.Subtract,[target]).SetName('NOMINAL_THREAD')
    elif kind in ('pin','washer','vent','plug'):
        axis=(1,0,0) if kind=='plug' else (0,1,0)
        _create_cylinder(wp,item['od'],item['length'],(0,0,0),axis,op.Create).SetName(kind.upper())
        if 'bore' in item:
            _create_cylinder(wp,item['bore'],item['length']+2,(0,-1,0),axis,op.Subtract,[list(wp.Bodies)[0]]).SetName('PASSAGE')
    elif kind=='washer_x':
        _create_cylinder(wp,item['od'],item['length'],(0,0,0),(1,0,0),op.Create).SetName('WASHER_X')
        _create_cylinder(wp,item['bore'],item['length']+2,(-1,0,0),(1,0,0),op.Subtract,[list(wp.Bodies)[0]]).SetName('WASHER_X_BORE')
    elif kind=='plate':
        lx,ly,lz=float(item['lx']),float(item['length']),float(item['lz'])
        _create_block(wp,(-lx/2.0,0.0,-lz/2.0),lx,ly,lz,op.Create).SetName('PLATE')
        target=list(wp.Bodies)[0]
        plx,plz=float(item.get('port_lx',0.0)),float(item.get('port_lz',0.0))
        if plx>0.0 and plz>0.0:
            _create_block(wp,(-plx/2.0,-1.0,-plz/2.0),plx,ly+2.0,plz,op.Subtract,[target]).SetName('PLATE_PORT')
        dx_s,dz_s,sd=float(item.get('screw_dx',0.0)),float(item.get('screw_dz',0.0)),float(item.get('screw_d',0.0))
        if sd>0.0:
            for sx in (-dx_s,dx_s):
                for sz in (-dz_s,dz_s):
                    _create_cylinder(wp,sd,ly+2.0,(sx,-1.0,sz),(0,1,0),op.Subtract,[target]).SetName('PLATE_HOLE')
    elif kind=='key':
        _capsule(wp,item,0,False)
    else:
        _create_cylinder(wp,item['od'],item['length'],(0,0,0),(0,0,1),op.Create).SetName('SLEEVE_OD')
        _create_cylinder(wp,item['bore'],item['length']+2,(0,0,-1),(0,0,1),op.Subtract,[list(wp.Bodies)[0]]).SetName('SLEEVE_ID')
    _save_and_export_stl(session,wp,path,stl)
    wp.Close(NXOpen.BasePart.CloseWholeTree.TrueValue,NXOpen.BasePart.CloseModified.CloseModified,None)


def build_integral(session, path, stl, shaft, offset):
    wp,load=session.Parts.OpenBaseDisplay(path)
    load.Dispose()
    body,=[b for b in wp.Bodies if b.IsSolidBody]
    segs=shaft['segments']
    idx=next(i for i,q in enumerate(segs) if q['feature']=='integral_pinion')
    for seg in list(reversed(segs[:idx]))+segs[idx+1:]:
        feat=_create_cylinder(wp,seg['diameter_mm'],seg['length_mm'],(0,0,seg['x_start_mm']-offset),
            (0,0,1),NXOpen.GeometricUtilities.BooleanOperation.BooleanType.Unite,[body])
        feat.SetName(seg['name'])
    round_shoulder(wp,segs[0]['length_mm']-offset,segs[0]['diameter_mm'],shaft['blend_radius'])
    for key in shaft['keys']:
        _capsule(wp,key,offset,True)
    assert len([b for b in wp.Bodies if b.IsSolidBody])==1
    _save_and_export_stl(session,wp,path,stl,0.025)
    wp.Close(NXOpen.BasePart.CloseWholeTree.TrueValue,NXOpen.BasePart.CloseModified.CloseModified,None)


def build_shaft_part(the_session, prt_path, stl_path, shaft_spec):
    """Build a stepped cylindrical shaft .prt from segments along +Z."""
    work_part = _new_mm_part(the_session, prt_path)
    segments = shaft_spec.get("segments", [])
    if not segments:
        segments = [{"diameter": 40.0, "length": 160.0}]

    current_z = float(shaft_spec.get("start_z", 0.0))
    first_body = None
    for idx, seg in enumerate(segments):
        diam = float(seg.get("diameter", seg.get("d", 40.0)))
        length = float(seg.get("length", seg.get("l", 40.0)))
        seg_z = float(seg.get("z_start", current_z))
        if idx == 0 or first_body is None:
            _create_cylinder(
                work_part,
                diam,
                length,
                (0.0, 0.0, seg_z),
                (0.0, 0.0, 1.0),
                NXOpen.GeometricUtilities.BooleanOperation.BooleanType.Create,
            )
            bodies = list(work_part.Bodies)
            if bodies:
                first_body = bodies[0]
        else:
            _create_cylinder(
                work_part,
                diam,
                length,
                (0.0, 0.0, seg_z),
                (0.0, 0.0, 1.0),
                NXOpen.GeometricUtilities.BooleanOperation.BooleanType.Unite,
                [first_body],
            )
        current_z = seg_z + length
    for key in shaft_spec.get("keys",[]):
        _capsule(work_part,key,0,True)

    _save_and_export_stl(the_session, work_part, prt_path, stl_path, chordal_tol=0.06)
    work_part.Close(NXOpen.BasePart.CloseWholeTree.TrueValue, NXOpen.BasePart.CloseModified.CloseModified, None)


def _gear_perimeter_points(z_teeth, d_pitch, da, df):
    """Compute closed 2D involute-approximated gear tooth profile points in XY plane."""
    r_root = float(df) / 2.0
    r_pitch = float(d_pitch) / 2.0
    r_tip = float(da) / 2.0
    # Clamp radii for valid manifold polygon
    if r_root >= r_tip:
        r_root = r_tip - 2.0
    if r_pitch <= r_root or r_pitch >= r_tip:
        r_pitch = 0.5 * (r_root + r_tip)

    n = int(max(6, z_teeth))
    pitch_angle = (2.0 * math.pi) / float(n)
    pts = []
    for i in range(n):
        base_a = i * pitch_angle
        a0 = base_a - 0.36 * pitch_angle
        a1 = base_a - 0.24 * pitch_angle
        a2 = base_a - 0.14 * pitch_angle
        a3 = base_a + 0.14 * pitch_angle
        a4 = base_a + 0.24 * pitch_angle
        a5 = base_a + 0.36 * pitch_angle
        pts.append((r_root * math.cos(a0), r_root * math.sin(a0)))
        pts.append((r_pitch * math.cos(a1), r_pitch * math.sin(a1)))
        pts.append((r_tip * math.cos(a2), r_tip * math.sin(a2)))
        pts.append((r_tip * math.cos(a3), r_tip * math.sin(a3)))
        pts.append((r_pitch * math.cos(a4), r_pitch * math.sin(a4)))
        pts.append((r_root * math.cos(a5), r_root * math.sin(a5)))
    return pts


def build_gear_part(the_session, prt_path, stl_path, gear_spec):
    """Build a parametric solid gear .prt with real extruded teeth and central bore."""
    work_part = _new_mm_part(the_session, prt_path)

    z_teeth = int(gear_spec.get("z", 24))
    mn = float(gear_spec.get("mn", 3.0))
    d_pitch = float(gear_spec.get("d", z_teeth * mn))
    da = float(gear_spec.get("da", d_pitch + 2.0 * mn))
    df = float(gear_spec.get("df", d_pitch - 2.5 * mn))
    b_width = float(gear_spec.get("b", 40.0))
    bore_d = float(gear_spec.get("bore_d", min(40.0, df * 0.45)))

    pts = _gear_perimeter_points(z_teeth, d_pitch, da, df)

    lines = []
    num_pts = len(pts)
    for idx in range(num_pts):
        p1 = pts[idx]
        p2 = pts[(idx + 1) % num_pts]
        line = work_part.Curves.CreateLine(
            NXOpen.Point3d(p1[0], p1[1], 0.0),
            NXOpen.Point3d(p2[0], p2[1], 0.0),
        )
        lines.append(line)

    section = work_part.Sections.CreateSection(0.0095, 0.01, 0.5)
    rule = work_part.ScRuleFactory.CreateRuleCurveDumb(lines)
    section.AddToSection(
        [rule],
        NXOpen.NXObject.Null,
        NXOpen.NXObject.Null,
        NXOpen.NXObject.Null,
        NXOpen.Point3d(0.0, 0.0, 0.0),
        NXOpen.Section.Mode.Create,
        False,
    )

    extrude_builder = work_part.Features.CreateExtrudeBuilder(NXOpen.Features.Feature.Null)
    extrude_builder.Section = section
    extrude_builder.Direction = work_part.Directions.CreateDirection(
        NXOpen.Point3d(0.0, 0.0, 0.0),
        NXOpen.Vector3d(0.0, 0.0, 1.0),
        NXOpen.SmartObject.UpdateOption.WithinModeling,
    )
    extrude_builder.Limits.StartExtend.Value.RightHandSide = "0.0"
    extrude_builder.Limits.EndExtend.Value.RightHandSide = "{0:.6f}".format(b_width)
    extrude_builder.BooleanOperation.Type = NXOpen.GeometricUtilities.BooleanOperation.BooleanType.Create
    extrude_builder.CommitFeature()
    extrude_builder.Destroy()

    bodies = list(work_part.Bodies)
    if bodies and bore_d > 0.0:
        _create_cylinder(
            work_part,
            bore_d,
            b_width + 4.0,
            (0.0, 0.0, -2.0),
            (0.0, 0.0, 1.0),
            NXOpen.GeometricUtilities.BooleanOperation.BooleanType.Subtract,
            [bodies[0]],
        )

    _save_and_export_stl(the_session, work_part, prt_path, stl_path, chordal_tol=0.06)
    work_part.Close(NXOpen.BasePart.CloseWholeTree.TrueValue, NXOpen.BasePart.CloseModified.CloseModified, None)


def build_bearing_part(the_session, prt_path, stl_path, bearing_spec):
    """Build a 3D stepped bearing pair (inner/outer rings + rolling-element web) along local Z."""
    work_part = _new_mm_part(the_session, prt_path)
    od = float(bearing_spec.get("od", 90.0))
    id_bore = float(bearing_spec.get("id", 45.0))
    width = float(bearing_spec.get("width", 23.0))
    btype = str(bearing_spec.get("bearing_type", "tapered_roller"))
    z_positions = bearing_spec.get("z_positions", [0.0, 140.0])

    op = NXOpen.GeometricUtilities.BooleanOperation.BooleanType
    t_ring = max(2.2, min(0.22 * (od - id_bore) / 2.0, 6.0))
    d_ir_od = id_bore + 2.0 * t_ring
    d_or_id = od - 2.0 * t_ring
    has_recess = (d_or_id > d_ir_od + 3.0) and (width >= 10.0)

    for idx_side, zp in enumerate(z_positions):
        zp_f = float(zp)
        _create_cylinder(
            work_part,
            od,
            width,
            (0.0, 0.0, zp_f),
            (0.0, 0.0, 1.0),
            op.Create,
        )
        bodies = list(work_part.Bodies)
        if not bodies:
            continue
        target = bodies[-1]
        if has_recess:
            if btype == "tapered_roller":
                # X-arrangement (face-to-face): deeper outer recess, shallower inner recess
                rec_left = 0.22 * width if idx_side == 0 else 0.14 * width
                rec_right = 0.14 * width if idx_side == 0 else 0.22 * width
            else:
                rec_left = 0.18 * width
                rec_right = 0.18 * width

            # Subtract annular raceway pockets via subtract-recess + unite-inner-ring pattern
            # so outer D, inner d, and end planes at zp / zp+width remain 100% intact.
            _create_cylinder(
                work_part,
                d_or_id,
                rec_left + 1.0,
                (0.0, 0.0, zp_f - 1.0),
                (0.0, 0.0, 1.0),
                op.Subtract,
                [target],
            ).SetName("RACEWAY_POCKET_L")
            _create_cylinder(
                work_part,
                d_ir_od,
                rec_left + 1.0,
                (0.0, 0.0, zp_f),
                (0.0, 0.0, 1.0),
                op.Unite,
                [target],
            ).SetName("INNER_RING_L")

            _create_cylinder(
                work_part,
                d_or_id,
                rec_right + 1.0,
                (0.0, 0.0, zp_f + width - rec_right),
                (0.0, 0.0, 1.0),
                op.Subtract,
                [target],
            ).SetName("RACEWAY_POCKET_R")
            _create_cylinder(
                work_part,
                d_ir_od,
                rec_right + 1.0,
                (0.0, 0.0, zp_f + width - rec_right - 1.0),
                (0.0, 0.0, 1.0),
                op.Unite,
                [target],
            ).SetName("INNER_RING_R")

        _create_cylinder(
            work_part,
            id_bore,
            width + 4.0,
            (0.0, 0.0, zp_f - 2.0),
            (0.0, 0.0, 1.0),
            op.Subtract,
            [target],
        ).SetName("BEARING_BORE")

    solid_cnt = len([b for b in work_part.Bodies if b.IsSolidBody])
    if solid_cnt != len(z_positions):
        raise RuntimeError("Unexpected bearing solid count: " + str(solid_cnt))
    _save_and_export_stl(the_session, work_part, prt_path, stl_path, chordal_tol=0.08)
    work_part.Close(NXOpen.BasePart.CloseWholeTree.TrueValue, NXOpen.BasePart.CloseModified.CloseModified, None)


def build_housing_half(the_session, prt_path, stl_path, housing_spec, is_cover):
    """Build split cast housing_base.prt (Y <= 0) or housing_cover.prt (Y >= 0)."""
    work_part = _new_mm_part(the_session, prt_path)

    x_centers = housing_spec["x_centers"]
    x_min = float(housing_spec["x_min"])
    x_max = float(housing_spec["x_max"])
    z_min = float(housing_spec["z_min"])
    z_max = float(housing_spec["z_max"])
    half_h = float(housing_spec["half_height"])
    half_h = housing_spec.get("cover_height" if is_cover else "base_height",half_h)
    wall = float(housing_spec.get("wall_thickness", 14.0))
    flange_w = float(housing_spec.get("flange_width", 22.0))
    flange_t = float(housing_spec.get("flange_thickness", 14.0))
    bore_diams = housing_spec["bore_diams"]

    lx = x_max - x_min
    lz = z_max - z_min
    y_start = 0.0 if is_cover else -half_h

    _create_block(
        work_part,
        (x_min, y_start, z_min),
        lx,
        half_h,
        lz,
        NXOpen.GeometricUtilities.BooleanOperation.BooleanType.Create,
    )
    bodies = list(work_part.Bodies)
    main_body = bodies[0]

    # Add horizontal split flange at Y = 0
    flange_y = 0.0 if is_cover else -flange_t
    _create_block(
        work_part,
        (x_min - flange_w, flange_y, z_min),
        lx + 2.0 * flange_w,
        flange_t,
        lz,
        NXOpen.GeometricUtilities.BooleanOperation.BooleanType.Unite,
        [main_body],
    )

    # Add mounting feet on housing base
    if not is_cover:
        foot_h = housing_spec.get("foot",16.0)
        _create_block(
            work_part,
            (x_min - flange_w, -half_h, z_min),
            lx + 2.0 * flange_w,
            foot_h,
            lz,
            NXOpen.GeometricUtilities.BooleanOperation.BooleanType.Unite,
            [main_body],
        )

    # Add bearing bore bosses on front & rear walls
    support_design=housing_spec.get("support_design")
    for index,(xc, bd) in enumerate(zip(x_centers, bore_diams)):
        support=support_design["supports"][index] if support_design else None
        boss_od = support["boss_od"] if support else float(bd) + 2.0 * wall
        projection = support["boss_projection"] if support else 8.
        _create_cylinder(
            work_part,
            boss_od,
            lz + 2*projection,
            (float(xc), 0.0, z_min - projection),
            (0.0, 0.0, 1.0),
            NXOpen.GeometricUtilities.BooleanOperation.BooleanType.Unite,
            [main_body],
        )

    # Trim housing half cleanly at Y = 0 split plane
    if support_design and not is_cover:
        for support in support_design["supports"]:
            rw,rp=support["rib_width"],support["rib_projection"]
            # External web from the base pad into the underside of each boss.
            for z in (z_min-rp,z_max):
                _create_block(work_part,(support["axis"]-rw/2,-half_h,z),
                              rw,half_h-support["seat_d"]/2,rp,
                              NXOpen.GeometricUtilities.BooleanOperation.BooleanType.Unite,
                              [main_body]).SetName("BEARING_SUPPORT_RIB")
    trim_y = -500.0 if is_cover else 0.0
    _create_block(
        work_part,
        (x_min - flange_w - 50.0, trim_y, z_min - flange_w - 50.0),
        lx + 2.0 * flange_w + 100.0,
        500.0,
        lz + 2.0 * flange_w + 100.0,
        NXOpen.GeometricUtilities.BooleanOperation.BooleanType.Subtract,
        [main_body],
    )

    # Subtract internal cavity
    floor = wall if is_cover else housing_spec.get("foot",wall)
    cav_y = -2.0 if is_cover else -(half_h - floor)
    cav_h = (half_h - floor) + 2.0
    _create_block(
        work_part,
        (x_min + wall, cav_y, z_min + housing_spec.get("seat_depth", wall)),
        max(10.0, lx - 2.0 * wall),
        max(10.0, cav_h),
        max(10.0, lz - 2.0 * housing_spec.get("seat_depth", wall)),
        NXOpen.GeometricUtilities.BooleanOperation.BooleanType.Subtract,
        [main_body],
    )

    # Subtract bearing bores at exact center distances X1=0, X2=a1, X3=a1+a2
    for xc, bd in zip(x_centers, bore_diams):
        _create_cylinder(
            work_part,
            float(bd),
            lz + 30.0,
            (float(xc), 0.0, z_min - 15.0),
            (0.0, 0.0, 1.0),
            NXOpen.GeometricUtilities.BooleanOperation.BooleanType.Subtract,
            [main_body],
        )

    if "bolts" in housing_spec:
        op=NXOpen.GeometricUtilities.BooleanOperation.BooleanType
        def drill(x,y,z,d,length,name,axis=(0,1,0)):
            _create_cylinder(work_part,d,length,(x,y,z),axis,op.Subtract,[main_body]).SetName(name)
        if support_design:
            for support in support_design["supports"]:
                for dx,dy in support["holes"]:
                    if (dy>0) != is_cover:
                        continue
                    for end in support["ends"]:
                        sign=end["sign"]
                        drill(support["axis"]+dx,dy,end["seat"]-sign,
                              support_design["fastener"]["od"],support_design["blind_depth"]+1.,
                              "CAP_NOMINAL_THREAD_ENVELOPE",(0,0,sign))
        for start in (x_min-flange_w*.70,x_max):
            _create_block(work_part,(start,0 if is_cover else -half_h,housing_spec["rib_z"]-wall/2),
                flange_w*.70,half_h,wall,op.Unite,[main_body]).SetName("SIDE_RIB")
        for x,z in housing_spec["bolts"]:
            drill(x,-flange_t-1,z,float(housing_spec.get("split_bolt_hole_d",14.)),2*flange_t+2,"SPLIT_BOLT_HOLE")
        for x,z in housing_spec["pins"]:
            drill(x,-flange_t-1,z,float(housing_spec.get("dowel_diameter",8.)),2*flange_t+2,"DOWEL_HOLE")
        if is_cover:
            x,z=housing_spec["vent"]
            drill(x,half_h-wall-1,z,16.,wall+2,"AIR_VENT")
            if "inspection" in housing_spec:
                insp=housing_spec["inspection"]
                _create_block(work_part,(insp["x"]-insp["port_lx"]/2.0,half_h-wall-1.0,insp["z"]-insp["port_lz"]/2.0),
                              insp["port_lx"],wall+2.0,insp["port_lz"],op.Subtract,[main_body]).SetName("INSPECTION_PORT")
                for sx in (-insp["screw_dx"],insp["screw_dx"]):
                    for sz in (-insp["screw_dz"],insp["screw_dz"]):
                        drill(insp["x"]+sx,half_h-wall-1.0,insp["z"]+sz,insp["screw_d"],wall+2.0,"INSP_SCREW_HOLE")
            for jx,jz in housing_spec.get("jacking_holes",[]):
                drill(jx,-1.0,jz,8.0,flange_t+2.0,"JACKING_HOLE")
        else:
            for x,z in housing_spec["feet"]:
                drill(x,-half_h-1,z,float(housing_spec.get("bolt_diameter",22.)),foot_h+2,"FOUNDATION_HOLE")
            y,z=housing_spec["drain"]
            drill(x_min-1,y,z,12.,wall+2,"DRAIN_PORT",(1,0,0))
            if "dipstick" in housing_spec:
                dy,dz=housing_spec["dipstick"]
                drill(x_max-wall-1.0,dy,dz,10.0,wall+2.0,"DIPSTICK_PORT",(1,0,0))
    _save_and_export_stl(the_session, work_part, prt_path, stl_path, chordal_tol=0.12)
    work_part.Close(NXOpen.BasePart.CloseWholeTree.TrueValue, NXOpen.BasePart.CloseModified.CloseModified, None)


def _planned_caps(work, design):
    op=NXOpen.GeometricUtilities.BooleanOperation.BooleanType
    for p in design["supports"]:
        x=p["axis"]
        diameter=p["boss_od"]
        for end in p["ends"]:
            sign=end["sign"]
            axis=(0.,0.,sign)
            z=end["outside"]
            start=min(z,end["seat"])-1.
            flange=_create_cylinder(work,diameter,p["flange_t"],(x,0,z),axis,op.Create)
            body=flange.GetBodies()[0]
            for side in ("left","right"):
                limit=p[side]
                if abs(limit)<diameter/2:
                    sx=x+limit-(diameter if side=="left" else 0.)
                    _create_block(work,(sx,-diameter,start),diameter,2*diameter,
                                  p["flange_t"]+2,op.Subtract,[body]).SetName("ADJACENT_CAP_FLAT")
            _create_cylinder(work,end["register_d"],end["reach"],(x,0,end["seat"]),
                             axis,op.Unite,[body]).SetName("CAP_REGISTER")
            _create_cylinder(work,end["relief"],end["reach"]+1,(x,0,end["seat"]),
                             axis,op.Subtract,[body]).SetName("RACE_RELIEF")
            if end["through"]:
                _create_cylinder(work,end["bore"],p["flange_t"]+2,(x,0,z-sign),
                                 axis,op.Subtract,[body]).SetName("SEAL_BORE")
            for dx,dy in p["holes"]:
                _create_cylinder(work,design["fastener"]["hole_d"],p["flange_t"]+2,
                                 (x+dx,dy,z-sign),axis,op.Subtract,[body]).SetName("CAP_PASSAGE")


def build_end_caps(the_session, prt_path, stl_path, housing_spec):
    """Build bearing end caps .prt at front and rear bearing bores."""
    work_part = _new_mm_part(the_session, prt_path)
    x_centers = housing_spec["x_centers"]
    bore_diams = housing_spec["bore_diams"]
    z_min = float(housing_spec["z_min"])
    z_max = float(housing_spec["z_max"])
    cap_t = 10.0
    if housing_spec.get("support_design"):
        _planned_caps(work_part,housing_spec["support_design"])
        _save_and_export_stl(the_session,work_part,prt_path,stl_path,chordal_tol=0.1)
        work_part.Close(NXOpen.BasePart.CloseWholeTree.TrueValue,NXOpen.BasePart.CloseModified.CloseModified,None)
        return

    for xc, bd in zip(x_centers, bore_diams):
        cap_od = float(bd) + 24.0
        inner_d = housing_spec.get("cap_bores", {}).get(str(xc), max(16.0, float(bd) * 0.52))
        for z_pos in (z_min - 8.0 - cap_t, z_max + 8.0):
            _create_cylinder(
                work_part,
                cap_od,
                cap_t,
                (float(xc), 0.0, z_pos),
                (0.0, 0.0, 1.0),
                NXOpen.GeometricUtilities.BooleanOperation.BooleanType.Create,
            )
            bodies = list(work_part.Bodies)
            if "bearing_widths" in housing_spec:
                width=housing_spec["bearing_widths"][x_centers.index(xc)]
                reach=8.0+(housing_spec["seat_depth"]-width)/2.0
                z0=z_pos+cap_t if z_pos<z_min else z_pos-reach
                target=bodies[-1]
                op=NXOpen.GeometricUtilities.BooleanOperation.BooleanType
                _create_cylinder(work_part,bd-0.4,reach,(xc,0,z0),(0,0,1),op.Unite,[target]).SetName("CAP_REGISTER")
                _create_cylinder(work_part,(bd+inner_d)/2.0,reach+1.0,(xc,0,z0 if z_pos<z_min else z0-1.0),
                                 (0,0,1),op.Subtract,[target]).SetName("OUTER_RACE_CLEARANCE")
            through = (xc == x_centers[0] and z_pos < z_min) or (xc == x_centers[-1] and z_pos > z_max)
            if bodies and (through or "cap_bores" not in housing_spec):
                _create_cylinder(
                    work_part,
                    inner_d,
                    cap_t + 4.0,
                    (float(xc), 0.0, z_pos - 2.0),
                    (0.0, 0.0, 1.0),
                    NXOpen.GeometricUtilities.BooleanOperation.BooleanType.Subtract,
                    [bodies[-1]],
                )
            # Trim flat side if adjacent bearing end-cap flanges would overlap on compact center distances
            if bodies:
                idx_c = x_centers.index(xc)
                target_cap = bodies[-1]
                op_sub = NXOpen.GeometricUtilities.BooleanOperation.BooleanType.Subtract
                for nb in (idx_c - 1, idx_c + 1):
                    if 0 <= nb < len(x_centers):
                        x_nb = float(x_centers[nb])
                        od_nb = float(bore_diams[nb]) + 24.0
                        if (cap_od * 0.5 + od_nb * 0.5) > abs(x_nb - float(xc)) - 2.0:
                            if x_nb > float(xc):
                                x_lim = min(0.5 * (float(xc) + x_nb) + 0.25 * (cap_od - od_nb) - 1.5, x_nb - od_nb * 0.5 - 2.0)
                                x_lim = max(x_lim, float(xc) + float(bd) * 0.5 + 1.5)
                                _create_block(work_part, (x_lim, -cap_od, z_pos - 12.0), cap_od, 2.0 * cap_od, cap_t + 24.0, op_sub, [target_cap])
                            else:
                                x_lim = max(0.5 * (float(xc) + x_nb) - 0.25 * (cap_od - od_nb) + 1.5, x_nb + od_nb * 0.5 + 2.0)
                                x_lim = min(x_lim, float(xc) - float(bd) * 0.5 - 1.5)
                                _create_block(work_part, (x_lim - cap_od, -cap_od, z_pos - 12.0), cap_od, 2.0 * cap_od, cap_t + 24.0, op_sub, [target_cap])

    _save_and_export_stl(the_session, work_part, prt_path, stl_path, chordal_tol=0.1)
    work_part.Close(NXOpen.BasePart.CloseWholeTree.TrueValue, NXOpen.BasePart.CloseModified.CloseModified, None)


def _identity_matrix():
    m = NXOpen.Matrix3x3()
    m.Xx = 1.0
    m.Xy = 0.0
    m.Xz = 0.0
    m.Yx = 0.0
    m.Yy = 1.0
    m.Yz = 0.0
    m.Zx = 0.0
    m.Zy = 0.0
    m.Zz = 1.0
    return m


def _run_nx_interference_check(the_session, work_part, placements):
    # Read back in a fresh process before reporting any clearance.
    return {"offline_mode": True, "status": "UNVERIFIED", "interference_count": None}


def _normalize_spec(spec):
    """Normalize gearbox_cad_spec.json into explicit part specs."""
    a1 = float(spec.get("a1", 110.0))
    a2 = float(spec.get("a2", 150.0))
    x_centers = [0.0, a1, a1 + a2]

    shaft_names = ["high_speed_shaft", "intermediate_shaft", "low_speed_shaft"]
    shaft_keys = ["shaft_I", "shaft_II", "shaft_III"]
    shafts_raw = spec.get("shafts", [])
    shafts = []
    for idx, sname in enumerate(shaft_names):
        if isinstance(shafts_raw, dict):
            raw_s = shafts_raw.get(shaft_keys[idx]) or shafts_raw.get(sname) or {}
            s = dict(raw_s)
            segs_norm = []
            for seg in s.get("segments", []):
                segs_norm.append({
                    "diameter": float(seg.get("diameter", seg.get("diameter_mm", 36.0 + idx * 10.0))),
                    "length": float(seg.get("length", seg.get("length_mm", 30.0))),
                })
            if segs_norm:
                s["start_z"] = float(s["segments"][0].get("x_start_mm",0.0))
                s["segments"] = segs_norm
        elif isinstance(shafts_raw, list) and idx < len(shafts_raw):
            s = dict(shafts_raw[idx])
        else:
            s = {"segments": [{"diameter": 36.0 + idx * 10.0, "length": 180.0}]}
        if not s.get("segments"):
            s["segments"] = [{"diameter": 36.0 + idx * 10.0, "length": 180.0}]
        s["name"] = s.get("name", sname)
        s["x_center"] = x_centers[idx]
        shafts.append(s)

    default_gears = [
        {"name": "gear_z1", "shaft_index": 0, "z": 21, "mn": 3.0, "beta_deg": 0.0, "d": 63.0, "da": 69.0, "df": 55.5, "b": 42.0, "bore_d": 36.0, "x_pos": 45.0},
        {"name": "gear_z2", "shaft_index": 1, "z": 52, "mn": 3.0, "beta_deg": 0.0, "d": 156.0, "da": 162.0, "df": 148.5, "b": 40.0, "bore_d": 46.0, "x_pos": 46.0},
        {"name": "gear_z3", "shaft_index": 1, "z": 24, "mn": 4.0, "beta_deg": 0.0, "d": 96.0, "da": 104.0, "df": 86.0, "b": 48.0, "bore_d": 46.0, "x_pos": 102.0},
        {"name": "gear_z4", "shaft_index": 2, "z": 51, "mn": 4.0, "beta_deg": 0.0, "d": 204.0, "da": 212.0, "df": 194.0, "b": 46.0, "bore_d": 56.0, "x_pos": 103.0},
    ]
    gears_raw = spec.get("gears", default_gears)
    gears = []
    if isinstance(gears_raw, dict):
        gear_keys = ["gear_1", "gear_2", "gear_3", "gear_4"]
        for idx, gkey in enumerate(gear_keys):
            g = dict(gears_raw.get(gkey, default_gears[idx]))
            g["name"] = "gear_z{0}".format(idx + 1)
            g["shaft_index"] = 0 if idx == 0 else (1 if idx in (1, 2) else 2)
            if "x_pos" not in g and "x_center_mm" in g:
                g["x_pos"] = float(g["x_center_mm"]) - float(g.get("b", 40.0)) / 2.0
            gears.append(g)
    else:
        for idx, g_raw in enumerate(gears_raw):
            g = dict(g_raw)
            if "name" not in g:
                g["name"] = "gear_z{0}".format(idx + 1)
            if "shaft_index" not in g:
                g["shaft_index"] = 0 if idx == 0 else (1 if idx in (1, 2) else 2)
            gears.append(g)

    bearings_raw = spec.get("bearings", [])
    bearings = []
    for idx in range(3):
        bname = "bearing_s{0}".format(idx + 1)
        if isinstance(bearings_raw, dict):
            blist = bearings_raw.get(shaft_keys[idx], [])
            if blist:
                b0 = blist[0]
                z_pos = [float(item["x_pos"]) - float(item["B"]) / 2.0 for item in blist]
                b = {
                    "id": float(b0.get("d", 36.0 + idx * 10.0)),
                    "od": float(b0.get("D", 72.0 + idx * 18.0)),
                    "width": float(b0.get("B", 20.0)),
                    "bearing_type": str(b0.get("bearing_type", "tapered_roller")),
                    "z_positions": z_pos if len(z_pos) >= 2 else [10.0, 155.0],
                }
            else:
                b = {"id": 36.0 + idx * 10.0, "od": 72.0 + idx * 18.0, "width": 20.0, "z_positions": [10.0, 155.0]}
        elif isinstance(bearings_raw, list) and idx < len(bearings_raw):
            b = dict(bearings_raw[idx])
        else:
            b = {"id": 36.0 + idx * 10.0, "od": 72.0 + idx * 18.0, "width": 20.0, "z_positions": [10.0, 155.0]}
        b["name"] = b.get("name", bname)
        b["x_center"] = x_centers[idx]
        bearings.append(b)

    max_da = max([float(g.get("da", 150.0)) for g in gears]) if gears else 200.0
    z_all_end = 180.0
    for s in shafts:
        tot = float(s.get("start_z", 0.0))
        for seg in s.get("segments", []):
            tot += float(seg.get("length", seg.get("l", 40.0)))
        if tot > z_all_end:
            z_all_end = tot

    h_spec = dict(spec.get("housing", {}))
    h_spec["x_centers"] = x_centers
    h_spec["x_min"] = float(h_spec.get("x_min", -max_da * 0.55 - 20.0))
    h_spec["x_max"] = float(h_spec.get("x_max", (a1 + a2) + max_da * 0.55 + 20.0))
    h_spec["z_min"] = float(h_spec.get("z_min", 0.0))
    h_spec["z_max"] = float(h_spec.get("z_max", z_all_end))
    h_spec["half_height"] = float(h_spec.get("half_height", max_da * 0.58 + 20.0))
    h_spec["bore_diams"] = [float(b.get("od", 80.0)) for b in bearings]

    return {
        "a1": a1,
        "a2": a2,
        "x_centers": x_centers,
        "shafts": shafts,
        "gears": gears,
        "bearings": bearings,
        "housing": h_spec,
    }


def _apply_native_assembly_constraints(session, assy, comps, design, h_spec, raw_spec):
    """Apply NX 12 Positioning constraints (Fix + Touch coaxial/planar + Distance) to core assembly."""
    Constraint = NXOpen.Positioning.Constraint
    ask_face = ct.CDLL("libufun.dll").UF_MODL_ask_face_data

    def face_data(face):
        kind, sign = ct.c_int(), ct.c_int()
        point, axis, box = (ct.c_double * 3)(), (ct.c_double * 3)(), (ct.c_double * 6)()
        radius, extra = ct.c_double(), ct.c_double()
        rc = ask_face(ct.c_uint(face.Tag), ct.byref(kind), point, axis, box,
                      ct.byref(radius), ct.byref(extra), ct.byref(sign))
        if rc:
            raise RuntimeError("UF_MODL_ask_face_data returned " + str(rc))
        return kind.value, point, axis, box, radius.value

    cache = {}

    def select_face(name, test):
        if name not in cache:
            cache[name] = [
                (f, face_data(f))
                for b in comps[name].Prototype.Bodies if b.IsSolidBody
                for f in b.GetFaces()
                if f.SolidFaceType in (NXOpen.Face.FaceType.Cylindrical, NXOpen.Face.FaceType.Planar)
            ]
        for face, data in cache[name]:
            if test(*data):
                comp = comps[name]
                occ = comp.FindOccurrence(face)
                if occ is not None:
                    return comp, occ
        raise ValueError("Missing mating face on " + name)

    def cyl(name, diameter, z, x=0.0):
        return select_face(
            name,
            lambda k, p, v, b, r: (
                k == 16 and abs(v[2]) > 0.999999 and abs(2.0 * r - diameter) < 0.002
                and abs(p[0] - x) < 0.002 and abs(p[1]) < 0.002 and b[2] < z < b[5]
            ),
        )

    def plane(name, coordinate, index=2):
        return select_face(
            name,
            lambda k, p, v, b, r: (
                k == 22 and abs(v[index]) > 0.999999 and abs(p[index] - coordinate) < 0.002
            ),
        )

    pos = assy.ComponentAssembly.Positioner
    mark = session.SetUndoMark(NXOpen.Session.MarkVisibility.Invisible, "MainlineAssyMates")
    pos.ClearNetwork()
    pos.BeginAssemblyConstraints()
    net = pos.EstablishNetwork()
    net.MoveObjectsState = True

    fix = pos.CreateConstraint(True)
    fix.ConstraintType = Constraint.Type.Fix
    fix.CreateConstraintReference(comps["housing_base"], comps["housing_base"], False, False, False)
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

    front = float(h_spec["z_min"])
    shaft_names = ("high_speed_shaft", "intermediate_shaft", "low_speed_shaft")
    bearing_names = ("bearing_s1", "bearing_s2", "bearing_s3")
    mate("cover_split", plane("housing_base", 0.0, 1), plane("housing_cover", 0.0, 1), opposed=True)
    for i, shaft in enumerate(shaft_names):
        bearing = bearing_names[i]
        seat = raw_spec["bearings"]["shaft_" + "I" * (i + 1)][0]
        x, z = float(design[shaft][0]), float(seat["x_pos"])
        bore = cyl("housing_base", float(seat["D"]), z, x)
        if i == 0:
            mate("cover_bore", bore, cyl("housing_cover", float(seat["D"]), z, x), axis=True)
            mate("cover_end", plane("housing_base", front), plane("housing_cover", front))
        mate(shaft + "_axis", bore, cyl(shaft, float(seat["d"]), z - float(design[shaft][2])), axis=True)
        mate(shaft + "_end", plane("housing_base", front), plane(shaft, front - float(design[shaft][2])))
        mate(bearing + "_axis", bore, cyl(bearing, float(seat["D"]), z - float(design[bearing][2])), axis=True)
        left = z - float(seat["B"]) / 2.0
        mate(bearing + "_end", plane("housing_base", front), plane(bearing, left - float(design[bearing][2])), offset=left - front)

    for number, gear in enumerate(("gear_z2", "gear_z3", "gear_z4"), 2):
        dims = raw_spec["gears"]["gear_" + str(number)]
        shaft = shaft_names[("shaft_I", "shaft_II", "shaft_III").index(dims["shaft"])]
        width, diameter = float(dims["b"]), float(dims["bore_d"])
        start = float(design[gear][2]) - float(design[shaft][2])
        mate(gear + "_axis", cyl(shaft, diameter, start + width / 2.0), cyl(gear, diameter, width / 2.0), axis=True)
        local = 0.0 if number == 3 else width
        mate(gear + "_end", plane(shaft, start + local), plane(gear, local), opposed=(number != 4))

    net.Solve()
    net.ApplyToModel()
    net.EndDrag()
    pos.EndAssemblyConstraints()
    upd_err = session.UpdateManager.DoUpdate(mark)

    c_list = list(pos.Constraints)
    solved = sum(1 for c in c_list if c.GetConstraintStatus() == Constraint.SolverStatus.Solved and not c.Suppressed)
    return {
        "total": len(c_list),
        "solved": solved,
        "all_solved": (upd_err == 0 and len(c_list) == 22 and solved == len(c_list)),
        "update_errors": upd_err,
    }


def main():
    spec_path = os.environ.get("AUTOLAB_CAD_SPEC", "")
    if not spec_path and len(sys.argv) > 1:
        spec_path = sys.argv[1]
    if not spec_path:
        spec_path = os.path.join(os.getcwd(), "gearbox_cad_spec.json")

    with open(spec_path, "r", encoding="utf-8") as fh:
        raw_spec = json.load(fh)

    out_dir = os.environ.get("AUTOLAB_OUT_DIR", os.path.dirname(os.path.abspath(spec_path)))
    _ensure_dir(out_dir)

    norm = _normalize_spec(raw_spec)
    the_session = NXOpen.Session.GetSession()
    placements = {}
    generated_parts = []

    # 1. Build 3 shafts
    for s in norm["shafts"]:
        pname = s["name"]
        prt_p = os.path.join(out_dir, "{0}.prt".format(pname))
        stl_p = os.path.join(out_dir, "{0}.stl".format(pname))
        s["keys"]=[v for v in raw_spec.get("hardware",{}).values() if v["kind"]=="key" and v["shaft"]==pname]
        offset=0.0
        if (norm["gears"][0]).get("construction")=="integral" and pname=="high_speed_shaft":
            offset=norm["gears"][0]["x_pos"]
            shaft=dict(raw_spec["shafts"]["shaft_I"],keys=s["keys"])
            build_integral(the_session,prt_p,stl_p,shaft,offset)
        else:
            build_shaft_part(the_session, prt_p, stl_p, s)
        placements[pname] = [float(s["x_center"]), 0.0, offset]
        generated_parts.append({"name": pname, "prt": prt_p, "stl": stl_p, "category": "shaft"})

    # 2. Build 4 gears
    for idx, g in enumerate(norm["gears"]):
        if g.get("construction")=="integral":
            continue
        pname = g["name"]
        prt_p = os.path.join(out_dir, "{0}.prt".format(pname))
        stl_p = os.path.join(out_dir, "{0}.stl".format(pname))
        if raw_spec.get("gear_source") == "ocp":
            wp, load = the_session.Parts.OpenBaseDisplay(prt_p)
            load.Dispose()
            assert len([body for body in wp.Bodies if body.IsSolidBody]) == 1, pname
            _save_and_export_stl(the_session, wp, prt_p, stl_p, 0.025)
            wp.Close(NXOpen.BasePart.CloseWholeTree.TrueValue, NXOpen.BasePart.CloseModified.CloseModified, None)
        else:
            build_gear_part(the_session, prt_p, stl_p, g)
        s_idx = int(g.get("shaft_index", 0))
        x_c = norm["x_centers"][s_idx]
        z_pos = float(g.get("z_pos", g.get("x_pos", 40.0)))
        placements[pname] = [float(x_c), 0.0, z_pos]
        generated_parts.append({"name": pname, "prt": prt_p, "stl": stl_p, "category": "gear"})

    for pname, item in sorted(raw_spec.get("hardware",{}).items()):
        prt_p=os.path.join(out_dir,pname+".prt")
        stl_p=os.path.join(out_dir,pname+".stl")
        build_accessory(the_session,prt_p,stl_p,item)
        placements[pname]=[item['axis'],item.get('y',0.0),item['z']]
        generated_parts.append(dict(name=pname,prt=prt_p,stl=stl_p,category=item["kind"]))
    # 3. Build 3 bearing sets
    for b in norm["bearings"]:
        pname = b["name"]
        prt_p = os.path.join(out_dir, "{0}.prt".format(pname))
        stl_p = os.path.join(out_dir, "{0}.stl".format(pname))
        build_bearing_part(the_session, prt_p, stl_p, b)
        placements[pname] = [float(b["x_center"]), 0.0, 0.0]
        generated_parts.append({"name": pname, "prt": prt_p, "stl": stl_p, "category": "bearing"})

    # 4. Build housing base, housing cover, and end caps
    for pname, is_cov in (("housing_base", False), ("housing_cover", True)):
        prt_p = os.path.join(out_dir, "{0}.prt".format(pname))
        stl_p = os.path.join(out_dir, "{0}.stl".format(pname))
        build_housing_half(the_session, prt_p, stl_p, norm["housing"], is_cov)
        placements[pname] = [0.0, 0.0, 0.0]
        generated_parts.append({"name": pname, "prt": prt_p, "stl": stl_p, "category": "housing"})

    caps_prt = os.path.join(out_dir, "end_caps.prt")
    caps_stl = os.path.join(out_dir, "end_caps.stl")
    build_end_caps(the_session, caps_prt, caps_stl, norm["housing"])
    placements["end_caps"] = [0.0, 0.0, 0.0]
    generated_parts.append({"name": "end_caps", "prt": caps_prt, "stl": caps_stl, "category": "end_cap"})

    # 5. Create gearbox_assembly.prt and add all components
    asm_prt = os.path.join(out_dir, "gearbox_assembly.prt")
    asm_part = _new_mm_part(the_session, asm_prt)
    ident = _identity_matrix()
    comps = {}

    for item in generated_parts:
        pname = item["name"]
        pos = placements[pname]
        comp, comp_status = asm_part.ComponentAssembly.AddComponent(
            item["prt"],
            "COURSE_SOLIDS" if raw_spec.get("hardware") else "MODEL",
            pname,
            NXOpen.Point3d(float(pos[0]), float(pos[1]), float(pos[2])),
            ident,
            -1,
            True,
        )
        comp_status.Dispose()
        comps[pname] = comp

    constraints_summary = None
    if raw_spec.get("hardware"):
        constraints_summary = _apply_native_assembly_constraints(
            the_session, asm_part, comps, placements, norm["housing"], raw_spec
        )

    asm_part.Save(
        NXOpen.BasePart.SaveComponents.TrueValue,
        NXOpen.BasePart.CloseAfterSave.FalseValue,
    )

    # 6. Run NX interference check
    interference = _run_nx_interference_check(the_session, asm_part, placements)
    interference["center_distances"] = {"a1": norm["a1"], "a2": norm["a2"], "x_centers": norm["x_centers"]}
    if constraints_summary is not None:
        interference["constraints_summary"] = constraints_summary
    interference_path = os.path.join(out_dir, "interference_report.json")
    with open(interference_path, "w", encoding="utf-8") as fh:
        json.dump(interference, fh, indent=2)

    placements_path = os.path.join(out_dir, "assembly_placements.json")
    with open(placements_path, "w", encoding="utf-8") as fh:
        json.dump({
            "expected_solids": raw_spec.get("expected_solids"),
            "required_contacts": raw_spec.get("required_contacts", []),
            "placements": placements,
            "parts": generated_parts,
            "center_distances": {"a1": norm["a1"], "a2": norm["a2"]},
            "constraints_summary": constraints_summary,
        }, fh, indent=2)

    the_session.Parts.CloseAll(NXOpen.BasePart.CloseModified.CloseModified, None)
    print("NX_GEARBOX_BUILD_SUCCESS:", asm_prt)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("NX_GEARBOX_BUILD_ERROR:", str(exc))
        traceback.print_exc()
        sys.exit(1)

