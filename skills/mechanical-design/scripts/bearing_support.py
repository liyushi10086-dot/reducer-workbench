"""Course prototype v1. All lengths mm. No manufacturing tolerance implied."""
from math import hypot, sqrt, isfinite


def plan_supports(c, screw):
    """Split bearing seats, four fasteners per cap, paired flats at close centres.

    Sources: structure.FLANGE_BOLT_SPEC, Stage 15 compose_endcap (D+36, D+20),
    NX journal (8 boss projection, 10 flange, bearing abutment). Hole angles,
    2 mm web/edge screening and 3 mm cap gap are project trial geometry.
    """
    h = c["housing"]
    axes = [0., float(c["a1"]), float(c["a1"]+c["a2"])]
    boss, face, gap, edge = 8., 10., 3., 2.
    tool = screw["flats"]/sqrt(3)
    engage = screw["bolt_len"]-face
    if not all(isfinite(screw[k]) and screw[k]>0 for k in ("od","bolt_len","head","flats","hole_d")):
        raise ValueError("Invalid fastener geometry")
    if not screw["od"]<screw["hole_d"]<screw["flats"]:
        raise ValueError("Invalid cap clearance hole or screw seating")
    if engage <= 0 or engage+edge+edge > boss+h["seat_depth"]:
        raise ValueError("Cap screw depth exceeds available housing material")
    plans = []
    for i, key in enumerate(("shaft_I","shaft_II","shaft_III")):
        x = axes[i]
        pair = sorted(c["bearings"][key], key=lambda b:b["x_pos"])
        if len(pair)!=2 or any(pair[0][k]!=pair[1][k] for k in ("D","d","B","designation")):
            raise ValueError("Unsupported bearing pair: "+key)
        D = float(pair[0]["D"])
        r, pitch = D/2+18., D/2+10.
        if not all(isfinite(v) and v>0 for v in (D, pitch, h["wall_thickness"])):
            raise ValueError("Invalid support dimensions")
        if min(x-h["x_min"],h["x_max"]-x,h["cover_height"],h["base_height"]-h["foot"]) < r:
            raise ValueError("Boss outside housing wall: "+key)
        p = dict(shaft=key, axis=x, seat_d=D, boss_od=2*r, boss_projection=boss,
                 flange_t=face, left=-r, right=r, pcd=2*pitch, holes=[], ends=[],
                 rib_width=h["wall_thickness"], rib_projection=boss*.75)
        for side, b, sign in zip(("L","R"), pair, (1,-1)):
            wall = h["z_min"] if sign==1 else h["z_max"]
            seat = wall-sign*boss
            abut = b["x_pos"]-sign*b["B"]/2
            reach = sign*(abut-seat)
            if not (0 < b["d"]+2 < D and b["B"]>0 and boss <= reach
                    and reach+b["B"] <= boss+h["seat_depth"]+1e-6):
                raise ValueError("Bearing face outside seat: "+key)
            through = (i==0 and side=="L") or (i==2 and side=="R")
            bore = float(b["d"])+2
            p["ends"].append(dict(side=side, sign=sign, through=through, seat=seat,
                outside=seat-sign*face, abutment=abut, reach=reach, bore=bore if through else 0.,
                relief=(D+bore)/2, register_d=D, designation=b["designation"],
                code="EC-"+str(i+1)+side))
        plans.append(p)
    for a,b in zip(plans,plans[1:]):
        distance=b["axis"]-a["axis"]
        if distance < (a["boss_od"]+b["boss_od"])/2+gap:
            land=(distance-(a["seat_d"]+b["seat_d"])/2-gap)/2
            if land<edge:
                raise ValueError("Insufficient radial land between bearing seats")
            a["right"]=a["seat_d"]/2+land
            b["left"]=-b["seat_d"]/2-land
    for p in plans:
        pitch=p["pcd"]/2
        for sx in (-1,1):
            for sy in (-1,1):
                dx,dy=sx*pitch/2,sy*pitch*sqrt(3)/2
                margin=min(dx-p["left"],p["right"]-dx,p["boss_od"]/2-pitch,pitch-p["seat_d"]/2)
                if margin < max(tool,screw["hole_d"]/2+edge):
                    raise ValueError("Screw head or hole breaks cap edge")
                p["holes"].append([dx,dy])
    for i,p in enumerate(plans):
        for other in plans[i+1:]:
            for dx,dy in p["holes"]:
                for u,v in other["holes"]:
                    if hypot(p["axis"]+dx-other["axis"]-u,dy-v)<2*tool+edge:
                        raise ValueError("Adjacent cap screw head interference")
    return dict(version="course-support-v1", supports=plans, fastener=dict(screw),
                engagement=engage, blind_depth=engage+edge,
                review=["thread_engagement","cap_load","tool_access","bearing_setting",
                        "register_tolerances","casting_and_seal_detail"])


def install_supports(c, hardware, contacts, screw):
    design=plan_supports(c,screw)
    c["housing"]["support_design"]=design
    for p in design["supports"]:
        for end in p["ends"]:
            for j,(dx,dy) in enumerate(p["holes"],1):
                name="cap_screw_{}_{}".format(end["code"],j)
                hardware[name]=dict(kind="cap_screw",axis=p["axis"]+dx,y=dy,z=end["outside"],
                    direction=end["sign"],od=screw["od"],head=screw["head"],
                    flats=screw["flats"],length=screw["bolt_len"])
                contacts.extend([[name,"end_caps"],[name,"housing_cover" if dy>0 else "housing_base"]])
