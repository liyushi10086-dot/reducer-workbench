"""Two-stage conveyor drive. Import solve() without the web server."""
from pathlib import Path
import sys, math
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from plugins.gearbox.pipeline import (GEARBOX_MODULES, EngineeringDataStore, resolve_standard,
    build_gearbox_cad_spec, verify_gearbox_store, utc_now_iso)
from plugins.gearbox.catalogs import GEAR_STEELS

NUM = ('belt_force_N','belt_speed_ms','drum_diameter_mm','service_life_h')
MAT = ('pinion_material','gear_material','shaft_material')

def positive(x):
    if isinstance(x,bool) or not math.isfinite(float(x)) or float(x)<=0:
        raise ValueError(f'expected finite positive value, received {x}')
    return float(x)

def normalize(raw):
    x = dict(raw)
    for key,target,factor in [('belt_force_kN',NUM[0],1000),('belt_speed_mmin',NUM[1],1/60),
                              ('drum_diameter_m',NUM[2],1000),('service_life_d',NUM[3],24)]:
        if key in x:
            if target in x: raise ValueError('duplicate units '+target)
            x[target]=positive(x.pop(key))*factor
    missing=set(NUM+MAT+('gear_type',))-x.keys()
    if missing: raise ValueError('missing '+str(sorted(missing)))
    extra=x.keys()-set(NUM+MAT+('gear_type','helix_angle_deg','i1_override','data_origin','face_width_coeff_psi_d','backlash_mm','shaft_system','front_drive','i_vbelt','vbelt_KA','min_bearing_bores'))
    if extra: raise ValueError('unsupported inputs '+str(extra))
    if 'min_bearing_bores' in x:
        mb=x['min_bearing_bores']
        if not isinstance(mb,dict) or (mb.keys()-{'shaft_I','shaft_II','shaft_III'}):
            raise ValueError('invalid min_bearing_bores')
        for sk,bv in mb.items():
            b_int=int(positive(bv))
            if not (25<=b_int<=80): raise ValueError('min_bearing_bores out of 25..80 range')
            mb[sk]=b_int
    for k in (*NUM,'i1_override','face_width_coeff_psi_d','i_vbelt','vbelt_KA'):
        if k in x: x[k]=positive(x[k])
    if x.get('front_drive','direct') not in ('direct','vbelt'): raise ValueError('unsupported front_drive')
    if 'i_vbelt' in x and not (1.5<=x['i_vbelt']<=5.0): raise ValueError('i_vbelt must be in 1.5..5.0')
    for k in MAT:
        if x[k] not in GEAR_STEELS: raise ValueError(k+' outside catalog')
    if x['gear_type']=='helical':
        if not 8<=float(x.get('helix_angle_deg',0))<=20: raise ValueError('initial helix angle required, 8..20 deg')
    elif x['gear_type']!='spur' or float(x.get('helix_angle_deg',0))!=0:
        raise ValueError('unsupported gear type or nonzero spur angle')
    if 'backlash_mm' in x:
        x['backlash_mm']=positive(x['backlash_mm'])
    if x.get('shaft_system','legacy') not in ('legacy','integral'): raise ValueError('unsupported shaft system')
    if x.get('shaft_system')=='integral' and x['shaft_material']!=x['pinion_material']:
        raise ValueError('integral pinion and shaft require same material')
    x.setdefault('data_origin','用户任务书 / GB 标准计算')
    return x

def solve(raw, name='course', plots=None):
    x=normalize(raw)
    s=EngineeringDataStore(project_id=name,discipline='gearbox',version=1,
        standard_reference=resolve_standard(None).display_name,inputs=x,
        data_origin=x['data_origin'],updated_at=utc_now_iso())
    ctx={'output_dir':str(plots)} if plots else {}
    if 'min_bearing_bores' in x:
        ctx['min_bearing_bores']=dict(x['min_bearing_bores'])
    def run(modules):
        for m in modules:
            result=m.execute(s,context=ctx)
            if result.errors: raise ValueError(result.module_id+str(result.errors))
    run(GEARBOX_MODULES[:4])
    structured=x.get('shaft_system')=='integral'
    from structure import root_limit,seats,configure,min_root_wall_mm
    if structured:
        ctx['stage1_keyed_margin']=(0.0,1.6)
        ctx['stage2_keyed_margin']=(1.6,1.6)
        ctx['enforce_coprime']=True
    for _ in range(16):
        run(GEARBOX_MODULES[4:8])
        g=s.modules['M08_gear_geometry'].summary
        ratios=tuple(g[k]['z2']/g[k]['z1'] for k in ('stage1','stage2'))
        if ctx.get('mesh_ratios')==ratios:
            run(GEARBOX_MODULES[8:11])
            sh=s.modules['M11_shaft_design'].summary
            seat=[sh[k]['d_gear_mm'] for k in ('shaft_I','shaft_II','shaft_III')]
            if structured:
                seat=[seat[0],root_limit(seat[1]),root_limit(seat[2])]
                s1,s2=g['stage1'],g['stage2']
                low=sh['shaft_III']
                r_s3_est=max(low['d_gear_mm']+6.0,low['d_bearing_mm']+12.0)/2.0
                envelope=s1['da2_mm']/2.0+r_s3_est
                if s2['a_mm']-envelope<6.0:
                    ctx['stage2_min_a_mm']=max(ctx.get('stage2_min_a_mm',0.0),envelope+6.5)
                    ctx.pop('mesh_ratios',None)
                    continue
                ok_walls=(
                    s1['df1_mm']>seat[0]
                    and s1['df2_mm']>=seat[1]+2.0*min_root_wall_mm(s1['mn_mm'])
                    and s2['df1_mm']>=seat[1]+2.0*min_root_wall_mm(s2['mn_mm'])
                    and s2['df2_mm']>=seat[2]+2.0*min_root_wall_mm(s2['mn_mm'])
                )
            else:
                ok_walls=all(g['stage'+str(j+1)]['df'+str(i+1)+'_mm']>seat[j+i] for i in range(2) for j in range(2))
            if ok_walls:
                if structured:
                    run(GEARBOX_MODULES[15:16])
                    k_map=s.modules['M16_flat_keys'].summary['keys']
                    widen=False
                    if not k_map['gear_2_hub']['passed'] and s1['b2_mm']<120.0:
                        ctx['stage1_min_b2_mm']=max(ctx.get('stage1_min_b2_mm',0.0),s1['b2_mm']+8.0)
                        widen=True
                    if (not k_map['gear_3_hub']['passed'] or not k_map['gear_4_hub']['passed']) and s2['b2_mm']<140.0:
                        ctx['stage2_min_b2_mm']=max(ctx.get('stage2_min_b2_mm',0.0),s2['b2_mm']+8.0)
                        widen=True
                    if widen:
                        ctx.pop('mesh_ratios',None)
                        continue
                break
            for j in range(2):
                key='stage'+str(j+1)+'_bores'
                ctx[key]=tuple(map(max,ctx.get(key,(0,0)),seat[j:j+2]))
            ctx.pop('mesh_ratios')
            continue
        ctx['mesh_ratios']=ratios
    else: raise ValueError('mesh iteration did not converge')
    if structured:
        for _brg_round in range(6):
            run(GEARBOX_MODULES[10:16])
            sh=s.modules['M11_shaft_design'].summary
            m13=s.modules['M13_shaft_strength'].summary
            selected=s.modules['M14_bearing_selection'].summary['selected']
            life_eval=s.modules['M15_bearing_life'].summary['life_eval']
            m16=s.modules['M16_flat_keys'].summary['keys']
            bumped=False
            for sk in ('shaft_I','shaft_II','shaft_III'):
                key_bad=(
                    (sk=='shaft_I' and not m16['input_coupling']['passed'])
                    or (sk=='shaft_II' and (not m16['gear_2_hub']['passed'] or not m16['gear_3_hub']['passed']))
                    or (sk=='shaft_III' and (not m16['gear_4_hub']['passed'] or not m16['output_coupling']['passed']))
                )
                if (not life_eval[sk]['passed'] or not m13[sk]['passed'] or key_bad) and int(selected[sk]['d_mm'])<80:
                    ctx.setdefault('min_bearing_bores',{})[sk]=int(selected[sk]['d_mm'])+5
                    bumped=True
            p_in_kw=float(s.modules['M04_shaft_powers'].summary['P_I'])
            if not bumped and (x.get('front_drive')=='vbelt' or p_in_kw>5.0):
                import tempfile
                from core.simulation_engine.shaft_fem_adapter import ShaftFEMAdapter
                run(GEARBOX_MODULES[16:])
                tmp_spec=build_gearbox_cad_spec(s)
                fem=ShaftFEMAdapter()
                with tempfile.TemporaryDirectory() as td:
                    prep=fem.prepare(dict(cad_spec=tmp_spec,engineering_data=s.model_dump(mode='json'),output_dir=td))
                    fem_res=fem.run(prep)
                for sk_fem,sk_brg in zip(('high_speed','intermediate','low_speed'),('shaft_I','shaft_II','shaft_III')):
                    sr=fem_res['shaft_results'].get(sk_fem,{})
                    if sr and not sr.get('stiffness_passed',True) and int(selected[sk_brg]['d_mm'])<80:
                        ctx.setdefault('min_bearing_bores',{})[sk_brg]=int(selected[sk_brg]['d_mm'])+5
                        bumped=True
            if not bumped:
                break
        seats(sh,selected)
        g=s.modules['M08_gear_geometry'].summary
        s1,s2=g['stage1'],g['stage2']
        seat_a=[sh['shaft_I']['d_gear_mm'],root_limit(sh['shaft_II']['d_gear_mm']),root_limit(sh['shaft_III']['d_gear_mm'])]
        if not (s1['df1_mm']>seat_a[0] and s1['df2_mm']>=seat_a[1]+2.0*min_root_wall_mm(s1['mn_mm']) and s2['df1_mm']>=seat_a[1]+2.0*min_root_wall_mm(s2['mn_mm']) and s2['df2_mm']>=seat_a[2]+2.0*min_root_wall_mm(s2['mn_mm'])):
            for j in range(2):
                key='stage'+str(j+1)+'_bores'
                ctx[key]=tuple(map(max,ctx.get(key,(0,0)),seat_a[j:j+2]))
            ctx.pop('mesh_ratios',None)
            for _ in range(12):
                run(GEARBOX_MODULES[4:8])
                g=s.modules['M08_gear_geometry'].summary
                ratios=tuple(g[k]['z2']/g[k]['z1'] for k in ('stage1','stage2'))
                if ctx.get('mesh_ratios')==ratios:
                    run(GEARBOX_MODULES[8:16])
                    sh=s.modules['M11_shaft_design'].summary
                    selected=s.modules['M14_bearing_selection'].summary['selected']
                    seats(sh,selected)
                    break
                ctx['mesh_ratios']=ratios
    run(GEARBOX_MODULES[11:])
    if structured and selected!=s.modules['M14_bearing_selection'].summary['selected']:
        raise ValueError('bearing selection changed following seat rebuild')
    s.cad_spec=build_gearbox_cad_spec(s)
    for g in s.cad_spec['gears'].values():
        g['backlash_mm']=x.get('backlash_mm',0.1 if structured else 0.0)
    from native import layout
    layout(s.cad_spec)
    if structured: configure(s)
    s.verification=verify_gearbox_store(s)
    return s

def _gear2_shaft3_clearance(cad):
    """Minimum radial gap over the gear face plus 2 mm at each end."""
    gear=cad['gears']['gear_2']
    half=gear['b']/2.0+2.0
    lo,hi=gear['x_center_mm']-half,gear['x_center_mm']+half
    spans=[(q['x_start_mm'],q['length_mm'],q['diameter_mm'])
           for q in cad['shafts']['shaft_III']['segments']]
    spans.extend((b['x_pos']-b['B']/2.0,b['B'],b['D'])
                 for b in cad['bearings']['shaft_III'])
    spans.extend((part['z'],part['length'],part['od'])
                 for name,part in cad.get('hardware',{}).items()
                 if name in ('thrust_ring','sleeve_3') or name.startswith('sleeve_3_'))
    max_r_s3=max((d/2.0 for start,length,d in spans if start<=hi and start+length>=lo),
                 default=0.0)
    return cad['a2']-gear['da']/2.0-max_r_s3

def audit(s,limits):
    m={k[:3]:v.summary for k,v in s.modules.items()}
    a,g,n=m['M01'],m['M08'],m['M05']
    fail=[k for k,v in s.modules.items() if not v.passed or v.summary.get('passed') is False]
    if not s.verification['passed']: fail.append('cross_check')
    fail.extend(s.cad_spec.get('assembly_review',{}).get('failed',[]))
    if _gear2_shaft3_clearance(s.cad_spec)<5.0:
        fail.append('gear2_shaft3_radial_interference')
    for k,part in s.cad_spec['gears'].items():
        if part['bore_d']>=part['df']: fail.append(k+'_bore_reaches_root')
        seg,=[a for a in s.cad_spec['shafts'][part['shaft']]['segments'] if a['name'].startswith(k+'_')]
        if abs(seg['diameter_mm']-part.get('core_d',part['bore_d']))>.001 or abs(seg['x_start_mm']+seg['length_mm']/2-part['x_center_mm'])>.01 or seg['length_mm']<part['b']:
            fail.append(k+'_seat')
    for shaft,pair in s.cad_spec['bearings'].items():
        for b,seat in zip(pair,('bearing_L','bearing_R')):
            seg,=[a for a in s.cad_spec['shafts'][shaft]['segments'] if a['name']==seat]
            mid=seg['x_start_mm']+seg['length_mm']/2
            if 'hardware' in s.cad_spec:
                mid+=(1 if seat=='bearing_L' else -1)*(seg['length_mm']-b['B'])/2
            if seg['diameter_mm']!=b['d'] or seg['length_mm']<b['B'] or abs(mid-b['x_pos'])>.01:
                fail.append(shaft+'_'+seat)
    for j in (1,2):
        stage=g['stage'+str(j)]
        if not math.isclose(n['n_'+'I'*j]*stage['z1'],n['n_'+'I'*(j+1)]*stage['z2']):
            fail.append('mesh_speed_'+str(j))
        if 'hardware' in s.cad_spec and math.gcd(int(stage['z1']),int(stage['z2']))!=1:
            fail.append('non_coprime_stage_'+str(j))
    if 'hardware' in s.cad_spec:
        for k in ('stage1','stage2'):
            st=g[k]
            for bw in (st['b1_mm'],st['b2_mm']):
                if abs(bw-round(bw))>1e-6:
                    fail.append('unrounded_dimension')
        for sk in ('shaft_I','shaft_II','shaft_III'):
            for seg in s.cad_spec['shafts'][sk]['segments']:
                if seg.get('feature')=='integral_pinion':
                    continue
                if seg['name'].startswith(('bearing_','gear_')) or seg['name']=='coupling_end':
                    d_val=float(seg['diameter_mm'])
                    if abs(d_val-round(d_val))>1e-6:
                        fail.append('unrounded_dimension')
        pw=m['M04']
        tq=m['M06']
        for tag in ('I','II','III'):
            p_kw=float(pw['P_'+tag])
            t_nm=float(tq['T_'+tag+'_Nm'])
            n_rpm=float(n['n_'+tag])
            if abs(t_nm-(9550.0*p_kw/n_rpm))/max(t_nm,1e-6)>1e-2:
                fail.append('power_torque_mismatch')
    for shaft,b in m['M14']['selected'].items():
        life=m['M15']['life_eval'][shaft]
        for side in ('1','2'):
            h=1e6/(60*n[shaft.replace('shaft','n')])*(1000*b['Cr_kN']/life['P'+side+'_N'])**(10/3 if b['type']=='tapered_roller' else 3)
            if h<s.inputs['service_life_h'] or not math.isclose(h,life['L10h_'+side+'_h'],rel_tol=1e-6):
                fail.append(shaft+'_life_'+side)
    metrics=dict(P_work_kW=a['P_w_kW'],n_drum_rpm=a['n_w_rpm'],actual_rpm=n['n_III'],
        speed_error_pct=100*abs(n['n_III']/a['n_w_rpm']-1),center_sum_mm=g['a1_mm']+g['a2_mm'],
        motor_kW=a['motor']['power_kw'],modules=len(m),checks=s.verification['passed_checks'])
    for k,v in limits.items():
        if k not in ('speed_error_pct','center_sum_mm','motor_kW'): raise ValueError('unknown limit '+k)
        if metrics[k]>positive(v): fail.append('limit_'+k)
    return metrics,fail

def optimize(job):
    x=normalize(job['inputs'])
    if 'ratios' in job and 'i1_override' in x: raise ValueError('ambiguous i1')
    candidates=list(dict.fromkeys(job.get('ratios',[x.get('i1_override')])))
    grids=[candidates]
    if 'i1_override' not in x and x.get('front_drive')=='vbelt':
        expanded=list(dict.fromkeys([2.2,2.4,2.6,2.8,3.0,*candidates]))
        grids=[expanded]

    best=None
    trials={}
    for grid in grids:
        for r in grid:
            if r in trials:
                continue
            params=x if r is None else dict(x,i1_override=positive(r))
            try:
                s=solve(params,job['id'])
                metrics,fail=audit(s,job.get('limits',{}))
                trials[r]=dict(i1=r,metrics=metrics,failed=fail)
                score=(bool(fail),len(fail),metrics['center_sum_mm'],metrics['speed_error_pct'])
                if best is None or score<best[0]: best=(score,s,metrics,fail)
            except ValueError as e:
                trials[r]=dict(i1=r,error=str(e))
        if best is not None and not best[3]:
            break
    return best,[trials[r] for r in grid]

