# NX 12 embedded Python 3.6
import NXOpen
import NXOpen.GeometricAnalysis as ga
import NXOpen.Positioning
import os, json, itertools, traceback

import math
def probes(part,folder,manifest):
    import ctypes as ct
    lib=ct.CDLL(os.path.join(os.environ.get('UGII_BIN_DIR',os.path.dirname(os.sys.executable)),'libufun.dll'))
    query=lib.UF_MODL_ask_point_containment
    query.argtypes=[ct.POINTER(ct.c_double),ct.c_uint,ct.POINTER(ct.c_int)]
    with open(os.path.join(folder,'gearbox_cad_spec.json'),encoding='utf8') as f:
        spec=json.load(f)
    h=spec['housing']
    tags={}
    for comp in part.ComponentAssembly.RootComponent.GetChildren():
        name=os.path.splitext(os.path.basename(comp.Prototype.FullPath))[0]
        tags[name]=[b.Tag for b in comp.Prototype.Bodies if b.IsSolidBody]
    results=[]
    def sample(name,x,y,z,expected,reason):
        local=[v-o for v,o in zip([x,y,z],manifest['placements'][name])]
        codes=[]
        for tag in tags[name]:
            value=ct.c_int()
            if query((ct.c_double*3)(*local),tag,ct.byref(value))!=0:
                raise RuntimeError('point containment failed')
            codes.append(value.value)
        actual=1 if 1 in codes else 3 if 3 in codes else 2
        results.append([name,reason,[x,y,z],expected,actual])
    for name,v in spec['hardware'].items():
        if v['kind']!='key':continue
        x=v['axis']
        z=v['z']+v['length']/2
        q=v['side']
        floor=v['diameter']/2-v['depth']
        sample(name,x,q*(floor+1),z,1,'key core')
        sample(v['shaft'],x,q*(floor+.2),z,2,'slot')
        sample(v['shaft'],x,q*(floor-.2),z,1,'shaft web')
        if v['connection'].endswith('_hub'):
            gear='gear_z'+v['connection'][5]
            sample(gear,x,q*(floor+v['height']+.1),z,2,'top clearance')
            sample(gear,x,q*(floor+v['height']+.4),z,1,'hub web')
    foot_mat_off=float(h.get('bolt_diameter',22.))/2.+1.5
    flange_mat_off=float(h.get('split_bolt_hole_d',14.))/2.+2.
    for x,z in h['feet']:
        sample('housing_base',x,-h['base_height']+5,z,2,'foot hole')
        sample('housing_base',x+foot_mat_off,-h['base_height']+5,z,1,'foot material')
    for x,z in h['bolts']+h['pins']:
        for p,y in [('housing_base',-6.),('housing_cover',6.)]:
            sample(p,x,y,z,2,'split hole')
            sample(p,x+flange_mat_off,y,z,1,'flange seat')
    for i,shaft in enumerate(['shaft_I','shaft_II','shaft_III']):
        x=manifest['placements']['bearing_s'+str(i+1)][0]
        for j,b in enumerate(spec['bearings'][shaft]):
            z=b['x_pos']+(-1 if not j else 1)*b['B']/2
            sample('end_caps',x,b['D']/2-1,z,3,'outer abutment')
            sample('end_caps',x,b['d']/2+1,z,2,'inner relief')
    design=h.get('support_design')
    if design:
        for support in design['supports']:
            for end in support['ends']:
                sign=end['sign']
                for index,(dx,dy) in enumerate(support['holes'],1):
                    x=support['axis']+dx
                    name='cap_screw_{}_{}'.format(end['code'],index)
                    half='housing_cover' if dy>0 else 'housing_base'
                    z=(end['outside']+end['seat'])/2.
                    sample('end_caps',x,dy,z,2,'cap clearance hole')
                    sample(name,x,dy,z,1,'cap screw shank')
                    sample(half,x,dy,end['seat']+sign*2.,2,'housing thread envelope')
                    sample(half,x,dy,end['seat']+sign*(design['blind_depth']+.5),1,'blind hole bottom')
                if end['side']=='L':
                    sample('housing_base',support['axis'],-h['base_height']+h['foot'],
                           h['z_min']-support['rib_projection']/2.,1,'bearing rib')
    for x,z in h['bolts']:
        for i in range(12):
            for name,y in [('housing_base',-h['flange_thickness']-5),('housing_cover',h['flange_thickness']+5)]:
                sample(name,x+15*math.cos(i*math.pi/6),y,z+15*math.sin(i*math.pi/6),2,'socket radius 15')
    x,z=h['vent']
    for i in range(12):
        y=h['cover_height']-h['wall_thickness']-1+i
        sample('housing_cover',x,y,z,2,'vent hole')
        sample('breather',x,y,z,2,'vent centreline')
    y,z=h['drain']
    for i in range(12):
        sample('housing_base',h['x_min']-1+i,y-5.9,z,2,'drain with plug removed')
    return results


def inspect(part, folder):
    bodies=[]
    refs={}
    for comp in part.ComponentAssembly.RootComponent.GetChildren():
        p=comp.Prototype
        name=os.path.splitext(os.path.basename(p.FullPath))[0]
        assert os.path.samefile(os.path.dirname(p.FullPath),folder),p.FullPath
        assert name not in refs
        solid=[b for b in p.Bodies if b.IsSolidBody]
        assert solid,name
        refs[name]=len(solid)
        for i,b in enumerate(solid):
            occ=comp.FindOccurrence(b)
            assert occ is not None,name
            bodies.append((name,i,occ))
    expected=set(os.path.splitext(f)[0] for f in os.listdir(folder) if f.lower().endswith('.prt') and f!='gearbox_assembly.prt')
    with open(os.path.join(folder,"assembly_placements.json")) as f:
        manifest=json.load(f)
    design=manifest.get("expected_solids")
    declared=[item["name"] for item in manifest["parts"]]
    assert declared and len(set(declared))==len(declared) and set(refs)==expected==set(declared),refs
    if design:
        assert refs==design, (refs,design)

    if design:
        for comp in part.ComponentAssembly.RootComponent.GetChildren():
            name=os.path.splitext(os.path.basename(comp.Prototype.FullPath))[0]
            origin,orientation=comp.GetPosition()
            actual=(origin.X,origin.Y,origin.Z)
            assert max(abs(a-b) for a,b in zip(actual,manifest['placements'][name]))<.001,name
            assert min(orientation.Xx,orientation.Yy,orientation.Zz)>.999999,name
    pairs=[]
    for (a,i,x),(b,j,y) in itertools.combinations(bodies,2):
        if a==b and not design: continue
        si=part.AnalysisManager.CreateSimpleInterferenceObject()
        try:
            si.InterferenceType=ga.SimpleInterference.InterferenceMethod.InterferenceSolid
            si.FaceInterferenceType=ga.SimpleInterference.FaceInterferenceMethod.FirstPairOnly
            si.FirstBody.SetValue(x,part.ModelingViews.WorkView,NXOpen.Point3d(0.0,0.0,0.0))
            si.SecondBody.SetValue(y,part.ModelingViews.WorkView,NXOpen.Point3d(0.0,0.0,0.0))
            r=si.PerformCheck()
            state={ga.SimpleInterference.Result.NoInterference:'clear',
                   ga.SimpleInterference.Result.OnlyEdgesOrFacesInterfere:'contact',
                   ga.SimpleInterference.Result.InterferenceExists:'overlap'}.get(r,'unknown')
            pairs.append([a,i,b,j,state])
        finally:
            si.Destroy()
    collisions=[p for p in pairs if p[-1]=='overlap']
    unknown=[p for p in pairs if p[-1]=='unknown']
    touching={frozenset([a,b]) for a,i,b,j,r in pairs if r=="contact"}
    missing=[pair for pair in manifest.get("required_contacts",[]) if frozenset(pair) not in touching]
    points=probes(part,folder,manifest) if design else []
    bad=[p for p in points if p[-1]!=p[-2]]
    c_list=list(part.ComponentAssembly.Positioner.Constraints)
    c_solved=sum(1 for c in c_list if c.GetConstraintStatus()==NXOpen.Positioning.Constraint.SolverStatus.Solved and not c.Suppressed)
    c_ok=(len(c_list)==0) or (c_solved==len(c_list))
    return dict(offline_mode=True,measurements=points,failed_probes=bad,missing_contacts=missing,center_distances=manifest["center_distances"],components=refs,pairs=pairs,interfering_pairs=collisions,
        interference_count=len(collisions) if not unknown else None,
        constraints_total=len(c_list),constraints_solved=c_solved,all_constraints_solved=c_ok,
        status='FAIL' if collisions or missing or bad or not c_ok else ('UNVERIFIED' if unknown or not pairs else 'PASS'))

if __name__=='__main__':
    folder=os.environ['AUTOLAB_OUT_DIR']
    try:
        session=NXOpen.Session.GetSession()
        session.Parts.LoadOptions.UsePartialLoading=False
        part,status=session.Parts.OpenBaseDisplay(os.path.join(folder,'gearbox_assembly.prt'))
        assert status.NumberUnloadedParts==0
        status.Dispose()
        report=inspect(part,folder)
    except Exception:
        report=dict(status='UNVERIFIED',error=traceback.format_exc())
    with open(os.environ['NX_AUDIT'],'w') as f: json.dump(report,f,indent=2)




