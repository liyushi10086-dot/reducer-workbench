"""Unshifted involutes. X along shaft. Radial root extension, no cutter fillet."""
import numpy as np
import trimesh

def gear(g,wheel=False):
    z=g['z']
    r=g['d']/2
    beta=np.radians(g['beta_deg'])
    alpha=np.arctan(np.tan(np.radians(20))/np.cos(beta))
    rb=r*np.cos(alpha)
    rf=g['df']/2
    rr=np.linspace(max(rb,rf),g['da']/2,9)
    angle=np.arccos(np.clip(rb/rr,0,1))
    half=np.pi/(2*z)+np.tan(alpha)-alpha-(np.tan(angle)-angle)-g.get('backlash_mm',0)/(4*r)
    if half[-1]<=0 or half[0]>=np.pi/z: raise ValueError('invalid tooth thickness')
    if rf<rb:
        rr=np.r_[rf,rr]
        half=np.r_[half[0]+1e-5,half]
    theta=np.r_[-half,0,half[::-1],np.pi/z]
    radius=np.tile(np.r_[rr,rr[-1],rr[::-1],rf],z)
    phi=(theta+np.arange(z)[:,None]*2*np.pi/z).ravel()
    if wheel: phi+=np.pi+np.pi/z
    n=len(phi)
    x=np.linspace(-g['b']/2,g['b']/2,25 if beta else 2)
    twist=x*np.tan(beta)/r
    def ring(pos,rot,rad):
        a=phi+rot
        return np.column_stack([np.full(n,pos),rad*np.cos(a),rad*np.sin(a)])
    rings=[ring(pos,rot,radius) for pos,rot in zip(x,twist)]
    for pos,rot in zip(x[::-1],twist[::-1]):
        rings.append(ring(pos,rot,g['bore_d']/2))
    a=np.arange(n*len(rings)).reshape(-1,n)
    b=np.roll(a,-1,axis=1)
    c=np.roll(b,-1,axis=0)
    d=np.roll(a,-1,axis=0)
    faces=np.stack([a,b,c,a,c,d],axis=-1).reshape(-1,3)
    m=trimesh.Trimesh(np.vstack(rings),faces,process=False)
    if not m.is_volume: raise ValueError('invalid gear mesh')
    return m

def assembly(spec,path):
    path.mkdir(exist_ok=True)
    scene=trimesh.Scene()
    for k,g in spec['gears'].items():
        m=gear(g,k in ('gear_2','gear_4'))
        m.export(path/(k+'.stl'))
        m.visual.face_colors=[207,151,67,255] if k in ('gear_1','gear_3') else [78,128,163,255]
        m.apply_translation([g['x_center_mm'],spec['shafts'][g['shaft']]['y_pos_mm'],0])
        scene.add_geometry(m,node_name=k)
    for k,s in spec['shafts'].items():
        pieces=[]
        for seg in s['segments']:
            part=trimesh.creation.cylinder(seg['diameter_mm']/2,seg['length_mm'],sections=64)
            part.apply_transform(trimesh.transformations.rotation_matrix(np.pi/2,[0,1,0]))
            part.apply_translation([seg['x_start_mm']+seg['length_mm']/2,s['y_pos_mm'],0])
            pieces.append(part)
        scene.add_geometry(trimesh.util.concatenate(pieces),node_name=k)
    scene.export(path/'train.glb')

