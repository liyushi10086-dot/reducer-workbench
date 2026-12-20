from pathlib import Path
import subprocess
from core.modeling_engine.ug_nx_backend import UGNXBackend,build_offline_nx_env

def layout(spec):
    h=spec['housing']
    axes=[0.0,spec['a1'],spec['a1']+spec['a2']]
    left,right=[seg for seg in spec['shafts']['shaft_I']['segments'] if seg['name'].startswith('bearing_')]
    zmin=left['x_start_mm']
    zmax=right['x_start_mm']+right['length_mm']
    r=max(g['da']/2 for g in spec['gears'].values())
    lo=min(axes[int(g['shaft'].count('I'))-1]-g['da']/2 for g in spec['gears'].values())
    hi=max(axes[int(g['shaft'].count('I'))-1]+g['da']/2 for g in spec['gears'].values())
    width=h['envelope']['L_mm']-44
    if width<hi-lo+2*h['delta_mm']: raise ValueError('housing too narrow')
    h.update(z_min=zmin,z_max=zmax,wall_thickness=h['delta_mm'],seat_depth=left['length_mm'],
             half_height=h['envelope']['H_mm']/2,x_min=(hi+lo-width)/2,x_max=(hi+lo+width)/2,
             cap_bores={str(a):pair[0]['d']+2 for a,pair in zip(axes,spec['bearings'].values())})
    spec['gear_source']='ocp'

def native(spec,cad,source):
    from solid import generate
    backend=UGNXBackend()
    cad.mkdir(parents=True,exist_ok=True)
    if 'hardware' in spec:
        from translate import prepare
        prepare(spec,(cad,source),cad.parent.parent/'.gear-cache04')
        return backend.build_gearbox_assembly(spec,cad)
    if not source.exists(): generate(spec,source)
    translator=backend.step214_exe
    for i in range(1,5):
        stem='gear_z'+str(i)
        dst=cad/(stem+'.prt')
        result=subprocess.run([str(translator),str(source/(stem+'.stp')),'o='+str(dst),
            'd='+str(translator.with_name('step214ug.def'))],cwd=cad,env=build_offline_nx_env(),capture_output=True,timeout=180)
        (cad/(stem+'.log')).write_bytes(result.stdout+result.stderr)
        if result.returncode or not dst.exists(): raise ValueError('NX translation failed '+stem)
    return backend.build_gearbox_assembly(spec,cad)

