"""Generate external, unshifted, normal-system gears for NX import, local axis +Z."""
from math import sin,cos,tan,atan,acos,radians,pi
from OCP.gp import gp_Pnt,gp_Ax2,gp_Dir
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeWire,BRepBuilderAPI_MakeEdge
from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.GC import GC_MakeArcOfCircle
from OCP.GeomAPI import GeomAPI_Interpolate
from OCP.TColgp import TColgp_HArray1OfPnt
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs
from OCP.IFSelect import IFSelect_RetDone

def section(g,wheel,h):
    beta=radians(g['beta_deg'])
    alpha=atan(tan(radians(20))/cos(beta))
    z=g['z']
    pitch=2*pi/z
    rp=g['d']/2
    root,tip=g['df']/2,g['da']/2
    rb=rp*cos(alpha)
    phase=(pi+pitch/2 if wheel else 0)+(h-g['b']/2)*tan(beta)/rp
    def point(r,a):
        return gp_Pnt(r*cos(a),r*sin(a),h)
    def half(r):
        t=acos(min(1,rb/r))
        return pitch/4+tan(alpha)-alpha-tan(t)+t-g.get('backlash_mm',0)/(4*rp)
    wire=BRepBuilderAPI_MakeWire()
    def edge(*args):
        wire.Add(BRepBuilderAPI_MakeEdge(*args).Edge())
        if not wire.IsDone(): raise ValueError('disconnected tooth')
    start=max(root,rb)
    if half(start)>=pitch/2 or half(tip)<=0: raise ValueError('invalid involute')
    for idx in range(z):
        a=phase+idx*pitch
        for side in (-1,1):
            def p(r): return point(r,a+side*half(r))
            if side<0 and start>root: edge(p(root),p(start))
            pts=TColgp_HArray1OfPnt(1,13)
            for i in range(13):
                j=i if side<0 else 12-i
                pts.SetValue(i+1,p(start+(tip-start)*(j/12)**1.5))
            curve=GeomAPI_Interpolate(pts,False,1e-8)
            curve.Perform()
            edge(curve.Curve())
            if side<0: edge(GC_MakeArcOfCircle(p(tip),point(tip,a),point(tip,a+half(tip))).Value())
            elif start>root: edge(p(start),p(root))
        edge(GC_MakeArcOfCircle(p(root),point(root,a+pitch/2),point(root,a+pitch-half(root))).Value())
    return wire.Wire()

def build(g,wheel,path):
    if g['bore_d']>=g['df']: raise ValueError('negative root wall')
    loft=BRepOffsetAPI_ThruSections(True,False,1e-6)
    loft.CheckCompatibility(False)
    n=6 if g['beta_deg'] else 1
    for i in range(n+1): loft.AddWire(section(g,wheel,g['b']*i/n))
    loft.Build()
    if not loft.IsDone(): raise RuntimeError('loft failed')
    axis=gp_Ax2(gp_Pnt(0,0,-1),gp_Dir(0,0,1))
    part=loft.Shape()
    if g['bore_d']:
        bore=BRepPrimAPI_MakeCylinder(axis,g['bore_d']/2,g['b']+2).Shape()
        part=BRepAlgoAPI_Cut(part,bore).Shape()
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    for key in g.get('slots',[]):
        w=key['width']
        depth=g['bore_d']/2+key['height']-key['depth']+key['top_clearance']
        box=BRepPrimAPI_MakeBox(gp_Pnt(-w/2,0 if key['side']==1 else -depth,-1),w,depth,g['b']+2)
        part=BRepAlgoAPI_Cut(part,box.Shape()).Shape()
    if g.get('web_relief') and g.get('web_spec'):
        ws=g['web_spec']
        recess=(g['b']-ws['web_thickness'])/2.0
        if recess>=3.0 and ws['rim_id']>ws['hub_od']+8.0:
            for z0,h_cut in ((-1.0,recess+1.0),(g['b']-recess,recess+1.0)):
                ax_cut=gp_Ax2(gp_Pnt(0,0,z0),gp_Dir(0,0,1))
                outer=BRepPrimAPI_MakeCylinder(ax_cut,ws['rim_id']/2.0,h_cut).Shape()
                inner=BRepPrimAPI_MakeCylinder(ax_cut,ws['hub_od']/2.0,h_cut).Shape()
                annulus=BRepAlgoAPI_Cut(outer,inner).Shape()
                part=BRepAlgoAPI_Cut(part,annulus).Shape()
            if ws.get('hole_count',0)>0 and ws.get('hole_diameter',0)>=8.0:
                r_mid=(ws['hub_od']+ws['rim_id'])/4.0
                r_hole=ws['hole_diameter']/2.0
                for k_idx in range(ws['hole_count']):
                    ang=(pi/4.0)+k_idx*(2.0*pi/ws['hole_count'])
                    hx,hy=r_mid*cos(ang),r_mid*sin(ang)
                    hole=BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(hx,hy,-1.0),gp_Dir(0,0,1)),r_hole,g['b']+2.0).Shape()
                    part=BRepAlgoAPI_Cut(part,hole).Shape()
    if not BRepCheck_Analyzer(part).IsValid(): raise ValueError('invalid BREP')
    writer=STEPControl_Writer()
    if writer.Transfer(part,STEPControl_AsIs)!=IFSelect_RetDone or writer.Write(str(path))!=IFSelect_RetDone:
        raise IOError(path)

def generate(spec,folder):
    folder.mkdir(exist_ok=True,parents=True)
    for i in range(1,5):
        build(spec['gears']['gear_'+str(i)],i%2==0,folder/f'gear_z{i}.stp')

if __name__=='__main__':
    import json,sys
    from pathlib import Path
    generate(json.loads(Path(sys.argv[1]).read_text('utf8')),Path(sys.argv[2]))
