import json
from pathlib import Path

def save(path,data):
    tmp=path.with_suffix(path.suffix+'.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2,default=str,allow_nan=False),'utf8')
    tmp.replace(path)

def bom(s):
    c=s.cad_spec
    m={k[:3]:v.summary for k,v in s.modules.items()}
    rows=[dict(item=k,qty=1,spec=v) for group in ('gears','shafts') for k,v in c[group].items()]
    if 'hardware' in c:
        rows=[r for r in rows if r['item']!='gear_1']
        rows[3]['integral_pinion']=c['gears']['gear_1']
        rows.extend(dict(item=k,qty=1,spec=v) for k,v in c['hardware'].items() if v['kind']!='key')
        plan=c['housing'].get('support_design')
        if plan:
            for seat in plan['supports']:
                for end in seat['ends']:
                    rows.append(dict(item=end['code'],qty=1,spec=end))
        else:
            rows.append(dict(item='end_caps',qty=6,spec=c['housing']['cap_bores']))
    rows += [dict(item=k+'_bearing',qty=2,spec=v) for k,v in m['M14']['selected'].items()]
    rows += [dict(item=k+'_key',qty=v['key_count'],spec=v) for k,v in m['M16']['keys'].items()]
    rows += [dict(item=k,qty=1,spec=m['M17'][k]) for k in ('input_coupling','output_coupling')]
    return rows+[dict(item='housing',qty=1,spec=c['housing']),dict(item='motor',qty=1,spec=m['M01']['motor'])]

def export(s,d,job,nx):
    import subprocess, sys
    from core.drawing_engine.drawing_generator import generate_all_gearbox_drawings
    from core.simulation_engine.shaft_fem_adapter import ShaftFEMAdapter
    from core.report_engine.generator import generate_reports
    from core.report_engine.extractors import DEFAULT_CHAPTER_IDS
    from plugins.gearbox.traceability import build_source_traceability
    from plugins.gearbox.tolerance_stackup import evaluate_tolerance_and_reliability
    from cross_consistency import verify_cross_artifact_consistency
    from engine import ROOT
    import ezdxf,pymupdf as fitz
    from docx import Document
    data=s.model_dump(mode='json')
    cad,draw,sim,rep=[d/k for k in ('cad','drawings','simulation','reports')]
    status={'assembly':'UNVERIFIED','nx':'NOT_RUN','rotation':False,'stage5c_drawings':{'total':0,'passed':0,'failed':0},'consistency':False}
    trace_rep=build_source_traceability(s)
    save(d/'source_traceability.json',trace_rep)
    tol_rep=evaluate_tolerance_and_reliability(s,s.cad_spec)
    save(d/'tolerance_and_reliability.json',tol_rep)
    status['traceability']=bool(trace_rep.get('all_sources_verified'))
    status['tolerance']=bool(tol_rep.get('passed'))
    from mesh import assembly
    if 'hardware' not in s.cad_spec: assembly(s.cad_spec,d/'involute')
    if nx:
        from native import native
        result=native(s.cad_spec,cad,d/'step_gears')
        status['assembly']=result.get('interference_report',{}).get('status','UNVERIFIED')
        save(d/'nx.json',result)
        status['nx']=bool(result.get('success') and result.get('prt_files'))
        if not status['nx']:
            raise RuntimeError(result.get('error','NX export failed'))
        if 'hardware' in s.cad_spec:
            status['probe_count']=len(result['interference_report'].get('measurements',[]))
            if not status['probe_count']: status['assembly']='UNVERIFIED'
            import zipfile
            with zipfile.ZipFile(d/'NX12.zip','w',zipfile.ZIP_DEFLATED) as archive:
                for f in sorted(cad.glob('*.prt'))+[cad/'assembly_placements.json',cad/'gearbox_cad_spec.json']:
                    archive.write(f,f.name)
            save(d/'component_bom.json',dict(expected=s.cad_spec['expected_solids'],placements=json.loads(
                (cad/'assembly_placements.json').read_text('utf8'))['placements'],hardware=s.cad_spec['hardware']))
            status['components']=len(s.cad_spec['expected_solids'])
            status['solids']=sum(s.cad_spec['expected_solids'].values())
            rot_path=d/'rotation_report.json'
            rot_proc=subprocess.run([sys.executable,str(ROOT/'evaluation'/'rotation.py'),str(d),str(rot_path)],
                cwd=ROOT,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=240)
            if rot_path.exists():
                rot_data=json.loads(rot_path.read_text('utf8'))
                status['rotation']=(rot_proc.returncode==0 and rot_data.get('summary',{}).get('positions')==216 and rot_data.get('summary',{}).get('max_overlap_mm2',1)==0)
                status['rotation_min_gap_mm']=rot_data.get('summary',{}).get('min_gap_mm')
    generate_all_gearbox_drawings(data,draw)
    paths=list(draw.glob('*.dxf'))
    status['dxf']={p.name:len(ezdxf.readfile(p).audit().errors)==0 for p in paths}
    draw5c_dir=d/'drawings_5c'
    extra_draw_imgs=[]
    if nx and 'hardware' in s.cad_spec:
        pack_proc=subprocess.run(
            [sys.executable,str(ROOT/'training'/'drafting_lab'/'generate_5c_pack.py'),
             '--case-dir',str(d),'--out-dir',str(draw5c_dir),'--prefix',str(s.project_id)],
            cwd=ROOT,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=600)
        if pack_proc.returncode and not (draw5c_dir/'stage5c_audit.json').exists():
            raise RuntimeError(f'Stage 5C failed ({pack_proc.returncode}): {pack_proc.stderr[-1600:]}')
        audit_5c=draw5c_dir/'stage5c_audit.json'
        if audit_5c.exists():
            s5c=json.loads(audit_5c.read_text('utf8'))
            status['stage5c_drawings']=dict(s5c.get('summary',{}),returncode=pack_proc.returncode,
                files=[r['name'] for r in s5c.get('rows',[])])
            extra_draw_imgs=sorted(draw5c_dir.glob('*.png'))
            reviews = [issue for row in s5c.get('rows', []) if row.get('sheet_key') == 'assembly'
                       for issue in row.get('compose', {}).get('details', {}).get('review_required', [])]
            status['stage5c_drawings']['review_required'] = reviews
            if reviews:
                save(draw5c_dir/'drawing_review_status.json', dict(status='REVIEW',pending_count=len(reviews),issues=reviews))
            elif s5c.get('summary',{}).get('failed',1)==0 and pack_proc.returncode==0:
                rev_doc={'status':'AUTOMATED_VERIFIED','pending_count':0,'verified_by':'Stage 5C Unified Engine',
                         'sheets':[r['name'] for r in s5c.get('rows',[])]}
                save(draw5c_dir/'drawing_review_status.json',rev_doc)
                chk_p=draw/'drawing_review_checklist.json'
                if chk_p.exists():
                    chk=json.loads(chk_p.read_text('utf8'))
                    chk['status']='VERIFIED_BY_STAGE5C'
                    for it in chk.get('items',[]):
                        if '轴承内圈' in str(it.get('target','')):
                            it['proposed_spec']='轴颈 k6 (GB/T 1800.2-2020 单边标注)'
                        elif '轴承外圈' in str(it.get('target','')):
                            it['proposed_spec']='座孔 H7 (GB/T 1800.2-2020 单边标注)'
                        it['review_status']='[Stage 5C 自动验收通过]'
                    save(chk_p,chk)
    fem=ShaftFEMAdapter()
    prep=fem.prepare(dict(cad_spec=s.cad_spec,engineering_data=data,output_dir=str(sim)))
    result=fem.run(prep)
    save(d/'beam_results.json',result['shaft_results'])
    val=fem.validate(fem.collect_results(result))
    for k,role in (('shaft_I','high_speed'),('shaft_II','intermediate'),('shaft_III','low_speed')):
        res=result['shaft_results'][role]
        expected=data['modules']['M12_shaft_loads_plots']['summary'][k]['M_max_Nmm']
        err=abs(res['M_max_nmm']/expected-1)
        val[k+'_moment_error']=err
        val['passed']=bool(val['passed'] and err<1e-5)
    save(d/'fem.json',val)
    status['beam']=val['passed']
    chapters=job.get('chapters',DEFAULT_CHAPTER_IDS)
    if not nx: chapters=[c for c in chapters if c!='cad_modeling']
    if not chapters or set(chapters)-set(DEFAULT_CHAPTER_IDS): raise ValueError('unknown chapter')
    out=generate_reports(project_id=s.project_id,engineering_data=data,chapters=chapters,
        output_dir=rep,cad_dir=cad if nx else None,drawing_dir=draw,simulation_dir=sim,
        extra_drawing_images=extra_draw_imgs,
        tolerance_report_path=d/'tolerance_and_reliability.json',
        traceability_report_path=d/'source_traceability.json',
        bom_path=d/'bom.json',
        stage5c_audit_path=(draw5c_dir/'stage5c_audit.json') if (draw5c_dir/'stage5c_audit.json').exists() else None,
        rotation_report_path=(d/'rotation_report.json') if (d/'rotation_report.json').exists() else None)
    doc=Document(out['docx_path'])
    status['docx_tables']=len(doc.tables)
    with fitz.open(out['pdf_path']) as f:
        status['pdf_pages']=len(f)
        status['pdf_text']=sum(len(p.get_text()) for p in f)
    if nx:
        cons=verify_cross_artifact_consistency(d)
        save(d/'consistency_report.json',cons)
        status['consistency']=cons['passed']
    else:
        status['consistency']=None  # NX/CAD cross-check not run in docs mode
    save(d/'artifacts.json',status)
    return status

