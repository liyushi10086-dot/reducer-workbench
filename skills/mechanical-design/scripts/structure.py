"""Course configuration 04. Dimensions in mm. Trial clearances, not manufacturing fits."""
from math import hypot,isclose
from plugins.gearbox.catalogs import lookup_flat_key
from plugins.gearbox.housing_lubrication import compute_oil_bath_volume

IDS=('shaft_I','shaft_II','shaft_III')
NAMES=('high_speed_shaft','intermediate_shaft','low_speed_shaft')
TOP=.2

FLANGE_BOLT_SPEC={
    'M8':dict(od=8.,flats=13.,head=5.3,washer_bore=9.,washer_od=16.,washer_t=1.6,nut_h=6.8,hole_d=9.,bolt_len=35.),
    'M10':dict(od=10.,flats=16.,head=6.4,washer_bore=11.,washer_od=20.,washer_t=2.0,nut_h=8.4,hole_d=11.,bolt_len=40.),
    'M12':dict(od=12.,flats=18.,head=7.5,washer_bore=13.,washer_od=24.,washer_t=2.5,nut_h=10.8,hole_d=14.,bolt_len=45.),
    'M16':dict(od=16.,flats=24.,head=10.0,washer_bore=17.,washer_od=30.,washer_t=3.0,nut_h=14.8,hole_d=18.,bolt_len=55.),
}
FOUNDATION_HOLE_D={'M12':14.,'M16':18.,'M20':22.,'M24':26.}

def min_root_wall_mm(mn):
    """Minimum radial wall from keyway corner to tooth root per 濮良贵《机械设计》第10版."""
    return max(2.0,1.6*float(mn))

def root_limit(d):
    row=lookup_flat_key(d)
    return 2*hypot(d/2+row['h_mm']-row['t1_mm']+TOP,row['b_mm']/2)

def seats(sh,selected):
    """Adjust the journals around the original load centres before re-solving beam loads."""
    for i,k in enumerate(IDS,1):
        s=sh[k]
        segs=s['segments']
        by={q['name']:q for q in segs}
        for side,offset in [('L',1),('R',-1)]:
            journal=by['bearing_'+side]
            neighbor=segs[segs.index(journal)+offset]
            gap=(journal['length_mm']-selected[k]['B_mm'])/2
            if gap<0: raise ValueError('bearing wider than shared seat envelope')
            journal['length_mm']-=gap
            if side=='R': journal['x_start_mm']+=gap
            else: neighbor['x_start_mm']-=gap
            neighbor['length_mm']+=gap
            if i==2 or (i==3 and side=='R'):
                neighbor.update(diameter_mm=s['d_bearing_mm'],feature='sleeve_seat')
            elif i==3:
                neighbor.update(diameter_mm=s['d_gear_mm']+6,feature='locating_shoulder')
        if i==2:
            by['spacer_2'].update(diameter_mm=s['d_gear_mm']+6,feature='locating_shoulder')
        if i==3:
            # The ring slides on from the output end before the hub and its keys.
            a=by['spacer_1']
            a['length_mm']-=5
            segs.insert(segs.index(a)+1,dict(name='thrust_land',feature='thrust_land',
                x_start_mm=a['x_start_mm']+a['length_mm'],length_mm=5.,diameter_mm=s['d_gear_mm']))
            a=by['coupling_end']
            segs.insert(segs.index(a),dict(name='tool_relief',feature='turning_relief',
                x_start_mm=a['x_start_mm'],length_mm=2.,diameter_mm=a['diameter_mm']-1))
            a['length_mm']-=2
            a['x_start_mm']+=2
        if i==1:
            by['gear_1_pinion']['feature']='integral_pinion'

def configure(s):
    c=s.cad_spec
    keys=s.modules['M16_flat_keys'].summary['keys']
    h=c['housing']
    seat_d=float(s.modules['M11_shaft_design'].summary.get('bearing_seat_depth_mm',22.0))
    h['seat_depth']=seat_d
    h['z_max']=c['bearings']['shaft_I'][1]['x_pos']+seat_d/2.0
    hardware={}
    expected={name:1 for name in NAMES}
    expected.update(housing_base=1,housing_cover=1,end_caps=6,gear_z2=1,gear_z3=1,gear_z4=1)
    contacts=[]
    for i,(k,name) in enumerate(zip(IDS,NAMES),1):
        bearing='bearing_s'+str(i)
        expected[bearing]=2
        contacts.extend([[name,bearing],[bearing,'end_caps'],[bearing,'housing_base'],[bearing,'housing_cover']])
        shaft=c['shafts'][k]
        shaft['material']=s.inputs['shaft_material']
        for q in shaft['segments']:
            if q['feature']=='thrust_land':
                hardware['thrust_ring']=dict(kind='ring',shaft=name,axis=shaft['y_pos_mm'],z=q['x_start_mm'],
                    length=q['length_mm'],bore=q['diameter_mm'],od=q['diameter_mm']+10)
                contacts.extend([['thrust_ring',name],['thrust_ring','gear_z4']])
            if q['feature']=='sleeve_seat':
                label='sleeve_'+str(i)+'_'+q['name']
                hardware[label]=dict(kind='sleeve',shaft=name,axis=shaft['y_pos_mm'],z=q['x_start_mm'],
                    length=q['length_mm'],bore=q['diameter_mm'],od=q['diameter_mm']+12)
                contacts.extend([[label,bearing],[label,name],[label,'gear_z'+str(4 if i==3 else (2 if q['name']=='spacer_1' else 3))]])
            connection=None
            if q['name']=='coupling_end':
                connection='input_coupling' if i==1 else 'output_coupling'
            if q['name'].startswith('gear_'):
                tag=q['name'][:6]
                gear=c['gears'][tag]
                gear['material']=s.inputs['pinion_material' if tag in ('gear_1','gear_3') else 'gear_material']
                if tag=='gear_1':
                    gear.update(construction='integral',core_d=gear['bore_d'],bore_d=0)
                    continue
                connection=tag+'_hub'
                gear['construction']='keyed'
                contacts.append([name,'gear_z'+tag[-1]])
            if not connection: continue
            v=keys[connection]
            for j in range(v['key_count']):
                label='key_'+connection+'_'+str(j+1)
                p=dict(kind='key',shaft=name,axis=shaft['y_pos_mm'],z=q['x_start_mm']+(q['length_mm']-v['L_mm'])/2,
                       length=v['L_mm'],width=v['b_mm'],height=v['h_mm'],depth=lookup_flat_key(v['d_mm'])['t1_mm'],
                       diameter=v['d_mm'],side=1 if j==0 else -1,connection=connection,top_clearance=TOP)
                hardware[label]=p
                contacts.append([label,name])
                if connection.endswith('_hub'):
                    gear.setdefault('slots',[]).append(p)
                    contacts.append([label,'gear_z'+tag[-1]])
    for name,part in hardware.items():
        part['axis']=dict(zip(NAMES,[0,c['a1'],c['a1']+c['a2']]))[part['shaft']]
    h['bearing_widths']=[c['bearings'][k][0]['B'] for k in IDS]
    c['shafts']['shaft_I']['blend_radius']=.6
    for tag in ('gear_2','gear_4'):
        g=c['gears'][tag]
        bore=float(g['bore_d'])
        hub_od=round(max(bore*1.6,root_limit(bore)+12.),1)
        rim_id=round(float(g['df'])-2.*max(2.5*float(g['mn']),8.),1)
        web_t=round(max(10.,0.3*float(g['b'])),1)
        span_r=rim_id-hub_od
        if float(g['da'])>160. and span_r>=24. and float(g['b'])-web_t>=8.:
            h_cnt=4 if span_r>=60. else 0
            h_dia=round(min(0.25*span_r,24.),1) if h_cnt else 0.
            g['structure_type']='webbed'
            g['web_relief']=True
            g['web_spec']=dict(hub_od=hub_od,rim_id=rim_id,web_thickness=web_t,hole_count=h_cnt,hole_diameter=h_dia)
        else:
            g['structure_type']='solid'
            g['web_relief']=False
    configure_case(c,s.modules['M18_housing_design'].summary,hardware,contacts)
    from bearing_support import install_supports
    install_supports(c,hardware,contacts,FLANGE_BOLT_SPEC["M8"])
    m19=s.modules['M19_lubrication_sealing']
    lube=m19.summary
    if lube.get('gear_lubrication_method')=='splash_oil_bath':
        bath=compute_oil_bath_volume(c['housing'],c['gears'],c['shafts'],lube['immersion_depth_mm'])
        bath['thermal_min_oil_volume_L']=lube.get('thermal_min_oil_volume_L',0.)
        bath['recommended_oil_volume_L']=bath['mid_litres']
        c['housing']['oil_bath']=bath
        lube['recommended_oil_volume_L']=bath['mid_litres']
        lube['geometric_oil_range_L']=[round(bath['min_litres'],4),round(bath['max_litres'],4)]
        lube['oil_level_mm']=bath['oil_level_mm']
        lube['floor_mm']=bath['floor_mm']
        lube['wetted_gears']=bath['wetted_gears']
        lube['oil_volume_basis']='cavity_immersion_coupled'
        if m19.steps:
            m19.steps[0].final_result['recommended_oil_volume_L']=bath['mid_litres']
    expected.update({n:1 for n in hardware})
    c.update(schema_version='1.1',hardware=hardware,expected_solids=expected,required_contacts=contacts,
             design_basis='course04: integral input; nominal shoulder +6, sleeve OD +12, trial top clearance .2; all mm')
    c['assembly_review']=inspect(c,keys)

def inspect(c,keys):
    failed=[]
    paths=[]
    for i,k in enumerate(IDS):
        segs=c['shafts'][k]['segments']
        for a,b in zip(segs,segs[1:]):
            if not isclose(a['x_start_mm']+a['length_mm'],b['x_start_mm'],abs_tol=1e-5):
                failed.append(k+'_continuity')
        for pos,q in enumerate(segs):
            if q['length_mm']<=0: failed.append(k+'_length')
            if q['name'].startswith('bearing_') or q['name'].startswith(('gear_2','gear_3','gear_4')) or q['feature'] in ('sleeve_seat','thrust_land'):
                side='L' if q['name'] in ('gear_2_wheel','bearing_L','spacer_1') else 'R'
                route=segs[:pos] if side=='L' else segs[pos+1:]
                margin=q['diameter_mm']-max([r['diameter_mm'] for r in route] or [0])
                paths.append(dict(shaft=k,seat=q['name'],from_end=side,diametral_margin=margin))
                if margin<0: failed.append(q['name']+'_path')
    for key,v in keys.items():
        pieces=[p for p in c['hardware'].values() if p.get('connection')==key]
        if len(pieces)!=v['key_count'] or not v['passed']: failed.append(key+'_count_or_load')
        for p in pieces:
            if p['length']<=p['width'] or p['height']<=p['depth'] or p['diameter']!=v['d_mm']:
                failed.append(key+'_geometry')
    walls={}
    for tag,g in c['gears'].items():
        if tag=='gear_1':
            if g['bore_d'] or g['construction']!='integral': failed.append('pinion_disconnected')
        else:
            if len(g.get('slots',[]))!=keys[tag+'_hub']['key_count']: failed.append(tag+'_slots')
            walls[tag]=(g['df']-root_limit(g['bore_d']))/2
            if walls[tag]<=0: failed.append(tag+'_key_breakout')
            elif walls[tag]<min_root_wall_mm(g['mn']): failed.append(tag+'_thin_root_wall')
    bath=c['housing'].get('oil_bath')
    if bath:
        rec=bath.get('recommended_oil_volume_L',0.)
        if not (bath.get('shaft_clear') and bath.get('hub_clear') and bath['min_litres']<=rec<=bath['max_litres'] and rec>=bath.get('thermal_min_oil_volume_L',0.)):
            failed.append('oil_bath_invalid')
    return dict(failed=failed,paths=paths,root_wall_after_slot_mm=walls,
        sequence=['Slide thrust ring from output end','Fit hub keys and gears toward shoulders','Slide sleeves inward','Seat bearings from each end',
        'Lower shaft sets onto split base with meshes phased','Fit cover and end caps','Fit coupling keys last'],
        limits=['Axial diameter screen only','No force-fit, fatigue notch or thermal growth approval'])


def configure_case(c,m,hardware,contacts):
    h=c['housing']
    length=h['envelope']['L_mm']
    z0,z1=h['z_min'],h['z_max']
    span=z1-z0
    mid=(h['x_min']+h['x_max'])/2
    fb_name=m['housing_flange_bolt']
    fd_name=m['foundation_bolt']
    if fb_name not in FLANGE_BOLT_SPEC or fd_name not in FOUNDATION_HOLE_D:
        raise ValueError(f'unsupported course fixture bolt spec: {fb_name} / {fd_name}')
    bs=FLANGE_BOLT_SPEC[fb_name]
    fd_hole=FOUNDATION_HOLE_D[fd_name]
    width=40. if fb_name=='M12' else max(32.,2.*bs['od']+16.)
    h.update(x_min=mid-length/2+width,x_max=mid+length/2-width,
             base_height=m['shaft_center_height_mm'],cover_height=h['envelope']['H_mm']-m['shaft_center_height_mm'],
             flange_width=width,flange_thickness=m['flange_lower_mm'],foot=m['base_flange_mm'],
             split_bolt_hole_d=bs['hole_d'],dowel_diameter=8.,
             bolts=[],feet=[],pins=[],rib_z=z0+.5*span,vent=[mid,z0+.55*span],drain=[-m['shaft_center_height_mm']+m['base_flange_mm']+11,z0+.38*span])
    f=h['flange_thickness']
    for i,x in enumerate((h['x_min']-width/2,h['x_max']+width/2)):
        for z in (z0+20,z1-20): h['feet'].append([x,z])
        for j,z in enumerate((z0+.28*span,z0+.72*span)):
            suffix=str(i*2+j+1)
            h['bolts'].append([x,z])
            hardware['bolt_'+suffix]=dict(kind='bolt',axis=x,z=z,y=f+bs['washer_t'],od=bs['od'],length=bs['bolt_len'],flats=bs['flats'],head=bs['head'])
            hardware['washer_'+suffix]=dict(kind='washer',axis=x,z=z,y=f,bore=bs['washer_bore'],od=bs['washer_od'],length=bs['washer_t'])
            hardware['nut_'+suffix]=dict(kind='nut',axis=x,z=z,y=-f-bs['nut_h'],bore=bs['od'],flats=bs['flats'],length=bs['nut_h'])
            contacts.extend([['bolt_'+suffix,'washer_'+suffix],['nut_'+suffix,'housing_base'],
                             ['bolt_'+suffix,'nut_'+suffix],['washer_'+suffix,'housing_cover']])
        z=z0+(.15 if i==0 else .85)*span
        h['pins'].append([x,z])
        hardware['pin_'+str(i+1)]=dict(kind='pin',axis=x,z=z,y=-f,od=8.,length=2*f)
    hardware['breather']=dict(kind='vent',axis=mid,z=h['vent'][1],y=h['cover_height']-h['wall_thickness'],
        od=16.,bore=6.,length=h['wall_thickness']+16)
    hardware['drain_plug']=dict(kind='plug',axis=h['x_min']-8,y=h['drain'][0],z=h['drain'][1],od=12.,length=h['wall_thickness']+8)
    hardware['drain_gasket']=dict(kind='washer_x',axis=h['x_min']-2.0,y=h['drain'][0],z=h['drain'][1],bore=12.0,od=18.0,length=2.0)
    contacts.extend([['drain_gasket','drain_plug'],['drain_gasket','housing_base']])

    # Inspection cover + gasket + 4 M6 screws on housing_cover top (clear of breather)
    inner_x0=h['x_min']+h['wall_thickness']+4.0
    inner_x1=h['x_max']-h['wall_thickness']-4.0
    left_span=(mid-14.0)-inner_x0
    right_span=inner_x1-(mid+14.0)
    if right_span>=left_span and right_span>=34.0:
        lx_i=min(56.0,right_span-4.0)
        x_insp=mid+14.0+right_span/2.0
    else:
        lx_i=min(56.0,max(32.0,left_span-4.0))
        x_insp=inner_x0+left_span/2.0
    lz_i=min(44.0,max(30.0,0.32*span))
    z_insp=z0+0.30*span
    dx_s=lx_i/2.0-5.5
    dz_s=lz_i/2.0-5.5
    h['inspection']=dict(x=x_insp,z=z_insp,lx=lx_i,lz=lz_i,port_lx=max(12.0,lx_i-20.0),port_lz=max(10.0,lz_i-16.0),
                         screw_dx=dx_s,screw_dz=dz_s,screw_d=6.5)
    hardware['inspection_gasket']=dict(kind='plate',axis=x_insp,y=h['cover_height'],z=z_insp,lx=lx_i,lz=lz_i,length=2.0,
                                       port_lx=h['inspection']['port_lx'],port_lz=h['inspection']['port_lz'],
                                       screw_dx=dx_s,screw_dz=dz_s,screw_d=6.5)
    hardware['inspection_cover']=dict(kind='plate',axis=x_insp,y=h['cover_height']+2.0,z=z_insp,lx=lx_i,lz=lz_i,length=6.0,
                                      port_lx=0.0,port_lz=0.0,screw_dx=dx_s,screw_dz=dz_s,screw_d=6.5)
    contacts.extend([['inspection_gasket','housing_cover'],['inspection_cover','inspection_gasket']])
    s_idx=0
    for sx in (-dx_s,dx_s):
        for sz in (-dz_s,dz_s):
            s_idx+=1
            sname='insp_screw_'+str(s_idx)
            hardware[sname]=dict(kind='bolt',axis=x_insp+sx,y=h['cover_height']+8.0,z=z_insp+sz,
                                 od=6.0,length=14.0,flats=10.0,head=4.0)
            contacts.append([sname,'inspection_cover'])

    # 2 M8 jacking screws on free diagonal flange corners
    jack_pts=[[h['x_min']-width/2,z0+0.85*span],[h['x_max']+width/2,z0+0.15*span]]
    h['jacking_holes']=jack_pts
    for j_idx,(jx,jz) in enumerate(jack_pts,1):
        jname='jacking_screw_'+str(j_idx)
        hardware[jname]=dict(kind='bolt',axis=jx,y=f,z=jz,od=8.0,length=f,flats=13.0,head=5.3)
        contacts.extend([[jname,'housing_cover'],[jname,'housing_base']])

    # Oil level dipstick on lower right housing wall (clear of gear_4)
    y_dip=-h['base_height']+h['foot']+10.0
    z_dip=z0+0.62*span
    h['dipstick']=[y_dip,z_dip]
    hardware['oil_dipstick']=dict(kind='plug',axis=h['x_max']-h['wall_thickness'],y=y_dip,z=z_dip,od=10.0,length=h['wall_thickness']+12.0)
    contacts.append(['oil_dipstick','housing_base'])
    for i,side in [(0,'L'),(2,'R')]:
        shaft=c['shafts'][IDS[i]]
        seg=next(q for q in shaft['segments'] if q['name']=='seal_shoulder_'+side)
        hardware['seal_'+side]=dict(kind='seal',axis=[0.,0.,c['a1']+c['a2']][i],z=z0-17 if i==0 else z1+9,
            bore=seg['diameter_mm'],od=c['bearings'][IDS[i]][0]['d']+2,length=8.)
        contacts.extend([['seal_'+side,'end_caps'],['seal_'+side,NAMES[i]]])
    contacts.extend([['drain_plug','housing_base'],['breather','housing_cover']])
    h['bolt_count']=len(h['feet'])
    h['bolt_diameter']=fd_hole
    h['fixture_basis']=f"Parametric {fb_name} x {int(bs['bolt_len'])} split bolt ({bs['hole_d']}mm hole), {fd_hole}mm foundation ({fd_name}), 8mm dowel, {width}mm flange reach. No production rating."
