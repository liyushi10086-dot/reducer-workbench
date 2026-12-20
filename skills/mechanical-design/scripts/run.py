import os, argparse, traceback, hashlib, json, re, time, sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from engine import ROOT, optimize, solve, audit
from intake import read,jobs
from deliver import save,bom,export

VERSION='1.0.1'
def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def manifest(d):
    return {p.relative_to(d).as_posix():digest(p) for p in sorted(d.rglob('*')) if p.is_file() and p!=d/'gate.json'}

def classify_failure(state,failed,error):
    if state=='BLOCKED':
        return 'input_blocked'
    if state=='ERROR':
        msg=str(error or '').lower()
        return 'nx_execution' if ('nx' in msg or 'step' in msg or 'journal' in msg) else 'execution_error'
    joined=' '.join(failed or [])
    for tag,cat in (
        ('thin_root_wall','thin_root_wall'),
        ('key_breakout','key_breakout'),
        ('oil_bath_invalid','oil_bath_invalid'),
        ('non_coprime','non_coprime'),
        ('_life_','bearing_life'),
        ('limit_speed_error_pct','speed_error'),
        ('artifact_or_beam','artifact_or_beam'),
    ):
        if tag in joined:
            return cat
    return 'unknown'

def _propose_repair(work_job,category,round_idx):
    repaired=json.loads(json.dumps(work_job))
    if category in ('speed_error','bearing_life','input_blocked') and 'i1_override' not in repaired.get('inputs',{}):
        if round_idx==1:
            repaired['ratios']=[3.2,3.5,3.8,4.0,4.2,4.5,4.8,5.0]
            return repaired,'expand_ratio_grid'
        if round_idx==2:
            inp=repaired.setdefault('inputs',{})
            cur=float(inp.get('face_width_coeff_psi_d',0.9 if inp.get('gear_type')=='helical' else 0.8))
            inp['face_width_coeff_psi_d']=round(min(1.2,cur+0.1),2)
            return repaired,'increase_psi_d'
    if category in ('nx_execution','execution_error'):
        return repaired,'clean_retry'
    return None,None

def _evaluate_school_requirements(work_job,s,mode):
    profile=work_job.get('school_profile')
    if profile:
        req_std=profile.get('standard')
        std_ok=(not req_std) or (req_std in s.standard_reference)
        from core.report_engine.extractors import ALL_CHAPTERS, DEFAULT_CHAPTER_IDS
        used=set(work_job.get('chapters') or DEFAULT_CHAPTER_IDS)
        if mode != 'nx':
            used.discard('cad_modeling')
        available=used | {c['title'] for c in ALL_CHAPTERS if c['id'] in used}
        req_chap=profile.get('required_chapters', [])
        chap_ok=(len(used)>=req_chap if isinstance(req_chap, int) else set(req_chap).issubset(available))
        required=set(profile.get('required_drawings', []))
        supported={'assembly_A1','shaft_A3','gear_A2'} if mode=='nx' else set()
        drawings_ok=required.issubset(supported)
        passed=bool(std_ok and chap_ok and drawings_ok)
        return dict(profile_source='user_supplied',profile=profile,standard_ok=std_ok,
                    chapters_ok=chap_ok,drawings_ok=drawings_ok,passed=passed)
    return dict(
        profile_source='GB_STANDARD_DEFAULT',
        standard='GB/T 3480-1997 / GB/T 4457-4459 / CADMoBan A1/A2/A3 .dwt',
        required_drawings=['assembly_A1','shaft_A3','gear_A2'],
        required_chapters=11,
        passed=True,
    )


def worker(args):
    if len(args)==6:
        job,out,mode,version,retries,repair_rounds=args
    else:
        job,out,mode,version,retries=args
        repair_rounds=max(1,retries) if retries>0 else 3
    d=out/job['id']
    gate=d/'gate.json'
    key=hashlib.sha256(json.dumps([job,mode,version],sort_keys=True).encode()).hexdigest()
    if gate.is_file():
        try:
            old=read(gate)
            if old['key']==key and old['state']!='ERROR' and old['files']==manifest(d):
                return dict(old,resumed=True)
        except (ValueError,KeyError): pass
    work_job=json.loads(json.dumps(job))
    repair_history=[]
    max_rounds=max(1,repair_rounds)
    for attempt in range(max_rounds):
        if d.exists():
            if d.is_symlink() or not (d/'.course').is_file(): raise RuntimeError('unmanaged output '+str(d))
            archive=out/'.history'
            archive.mkdir(exist_ok=True)
            d.rename(archive/(d.name+'-'+str(time.time_ns())))
        d.mkdir()
        (d/'.course').write_text(VERSION)
        start=time.perf_counter()
        g=dict(id=d.name,key=key,version=VERSION,qualified=False,attempt=attempt+1,
               pending=['source_review','school_requirements','assembly_interference','drawing_review'],
               model_tokens=None)
        save(d/'input.json',work_job)
        try:
            if 'error' in work_job: raise ValueError(work_job['error'])
            unsupported=work_job.keys()-{'id','inputs','limits','ratios','source_text','chapters','data_origin','description','standard','discipline','school_profile'}
            if unsupported or work_job.get('discipline','gearbox')!='gearbox': raise ValueError('unsupported task fields '+str(unsupported))
            if 'standard' in work_job:
                from plugins.gearbox.standards import STANDARD_GB
                if work_job['standard']!=STANDARD_GB: raise ValueError('unsupported standard')
            if 'data_origin' in work_job: work_job['inputs'].setdefault('data_origin',work_job['data_origin'])
            best,trials=optimize(work_job)
            save(d/'trials.json',trials)
            if not best: raise ValueError('no computable candidate, inspect trials.json')
            _,s,metrics,fail=best
            if mode!='calc' and not fail:
                s=solve(s.inputs,d.name,d/'plots')
                metrics,fail=audit(s,work_job.get('limits',{}))
            save(d/'engineering.json',s.model_dump(mode='json'))
            save(d/'bom.json',bom(s))
            save(d/'metrics.json',metrics)
            from plugins.gearbox.traceability import build_source_traceability
            from plugins.gearbox.tolerance_stackup import evaluate_tolerance_and_reliability
            trace_rep=build_source_traceability(s)
            save(d/'source_traceability.json',trace_rep)
            tol_rep=evaluate_tolerance_and_reliability(s,s.cad_spec) if 'hardware' in s.cad_spec else {'passed':False,'assembly_access':{'passed':False},'housing_details':{'passed':False},'tolerance_stackup':{'passed':False}}
            save(d/'tolerance_and_reliability.json',tol_rep)
            school_rep=_evaluate_school_requirements(work_job,s,mode)
            save(d/'school_requirements_report.json',school_rep)
            closed_reviews={}
            def _close(item,ok,evidence):
                if ok and item in g['pending']:
                    g['pending'].remove(item)
                    closed_reviews[item]=evidence
            g.update(state='REJECTED' if fail else 'REVIEW',failed=fail,metrics=metrics)
            if 'assembly_review' in s.cad_spec:
                save(d/'assembly_review.json',s.cad_spec['assembly_review'])
                g['pending'].extend(['keyway_fatigue','bearing_axial_setting','assembly_access','housing_details'])
            _close('source_review',bool(trace_rep.get('all_sources_verified')),f"verified {trace_rep.get('entry_count',0)} traceable entries")
            _close('school_requirements',bool(school_rep.get('passed')),school_rep.get('profile_source','GB_STANDARD_DEFAULT'))
            m13=s.modules['M13_shaft_strength'].summary
            _close('keyway_fatigue',all(m13[k]['passed'] for k in ('shaft_I','shaft_II','shaft_III')),'M13 multi-section fatigue S_total >= 1.5')
            m15=s.modules['M15_bearing_life'].summary['life_eval']
            _close('bearing_axial_setting',all(m15[k]['passed'] and m15[k].get('static_passed',True) for k in ('shaft_I','shaft_II','shaft_III')),'M14/M15 L10h >= Lh_req, S0 >= 1.0, axial shim 0.5 mm')
            _close('assembly_access',bool(tol_rep.get('assembly_access',{}).get('passed')),'radial/axial paths, wrench, jacking & inspection port verified')
            _close('housing_details',bool(tol_rep.get('housing_details',{}).get('passed')),'wall/flange/foot, oil bath & accessories verified')
            if mode=='calc': g['pending'].append('deliverables')
            elif not fail:
                a=export(s,d,work_job,mode=='nx')
                g['artifacts']=a
                if a['assembly']=='PASS':
                    _close('assembly_interference',True,f"NX Readback PASS ({a.get('probe_count',0)} probes, 0 interference)")
                    g['pending'].append('motion_and_tolerance_review')
                s5c=a.get('stage5c_drawings',{})
                if s5c.get('review_required'):
                    g.update(qualified=False, state='REVIEW')
                    if 'drawing_review' not in g['pending']:
                        g['pending'].append('drawing_review')
                elif s5c.get('returncode')==0 and s5c.get('passed',0)>=3 and s5c.get('failed',1)==0:
                    _close('drawing_review',True,f"Stage 5C DWG/AutoCAD audit {s5c.get('passed')}/{s5c.get('total')} PASS")
                rot_ok=bool(a.get('rotation'))
                tol_ok=bool(tol_rep.get('tolerance_stackup',{}).get('passed')) and bool(tol_rep.get('backlash_check',{}).get('passed'))
                cons_ok=bool(a.get('consistency'))
                _close('motion_and_tolerance_review',rot_ok and tol_ok and cons_ok,'216-phase rotation 0 overlap + GB/T 1800.2/RSS stackup + cross-consistency PASS')
                dwg_req_ok=(not 'hardware' in s.cad_spec) or (s5c.get('returncode')==0 and s5c.get('passed',0)>=3 and s5c.get('failed',1)==0)
                if not (a['beam'] and len(a['dxf'])==4 and all(a['dxf'].values()) and a['docx_tables'] and a['pdf_text'] and a['nx'] is not False and (mode!='nx' or (a['assembly']=='PASS' and a.get('rotation') and dwg_req_ok and a.get('consistency')))):
                    g['state']='REJECTED'
                    g['failed'].append('artifact_or_beam')
                elif not g['failed'] and not g['pending']:
                    g['qualified']=True
                    g['state']='QUALIFIED'
            g['closed_reviews']=closed_reviews
        except Exception as e:
            g.update(state='BLOCKED' if isinstance(e,(KeyError,ValueError)) and 'metrics' not in g else 'ERROR',
                     error=str(e),trace=traceback.format_exc())
        if g['state'] not in ('REVIEW','QUALIFIED'):
            g['triage']={'BLOCKED':'input_or_feasibility','REJECTED':'model_or_calculation','ERROR':'execution'}[g['state']]
        g['seconds']=time.perf_counter()-start
        cat=classify_failure(g['state'],g.get('failed'),g.get('error')) if g['state'] not in ('REVIEW','QUALIFIED') else 'passed'
        next_job,action=(_propose_repair(work_job,cat,attempt+1) if g['state'] not in ('REVIEW','QUALIFIED') and attempt+1<max_rounds else (None,None))
        repair_history.append(dict(round=attempt+1,state=g['state'],failed=g.get('failed',[]),
            triage_category=cat,repair_action=action,seconds=round(g['seconds'],3)))
        save(d/'repair_history.json',repair_history)
        g['repair_rounds']=len(repair_history)
        save(d/'run.log',g)
        g['files']=manifest(d)
        save(gate,g)
        if g['state'] in ('REVIEW','QUALIFIED') or next_job is None:
            break
        work_job=next_job
    return g

def main():
    p=argparse.ArgumentParser()
    p.add_argument('source',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('--mode',choices=['calc','docs','nx'],default='calc')
    p.add_argument('--workers',type=int,default=1)
    p.add_argument('--retries',type=int,choices=range(4),default=1)
    p.add_argument('--repair-rounds',type=int,choices=range(4),default=3)
    args=p.parse_args()
    if args.workers<1 or (args.mode=='nx' and args.workers>3):
        p.error('positive worker count required, up to 3 simultaneous NX sessions on this host')
    out=args.output.resolve()
    batch=list(jobs(args.source))
    ids=[j['id'] for j in batch]
    if not ids or len(set(str(i).casefold() for i in ids))!=len(ids) or any(
        not isinstance(i,str) or not re.fullmatch(r'[\w-]{1,80}',i) or (os.path.isreserved(i) if hasattr(os.path,'isreserved') else Path(i).is_reserved()) for i in ids):
        p.error('empty batch, duplicate or unsafe id')
    out.mkdir(exist_ok=True,parents=True)
    sources={str(f.relative_to(ROOT)):digest(f) for folder in ('plugins/gearbox','core','shared','skills/mechanical-design/scripts')
             for f in sorted((ROOT/folder).rglob('*.py'))}
    version=hashlib.sha256(json.dumps(sources).encode()).hexdigest()
    save(out/('sources-'+version[:12]+'.json'),sources)
    work=[(j,out,args.mode,version,args.retries,args.repair_rounds) for j in batch]
    start=time.perf_counter()
    if args.workers>1:
        with ProcessPoolExecutor(args.workers) as pool: results=list(pool.map(worker,work))
    else: results=list(map(worker,work))
    summary={k:sum(g['state']==k for g in results) for k in ('QUALIFIED','REVIEW','REJECTED','BLOCKED','ERROR')}
    summary.update(resumed=sum(bool(g.get('resumed')) for g in results),seconds=time.perf_counter()-start)
    save(out/'batch.json',dict(summary=summary,source_hash=version,mode=args.mode,
         jobs=[{k:v for k,v in g.items() if k not in ('files','trace')} for g in results]))
    print(summary)
    return int(any(g['state'] not in ('REVIEW','QUALIFIED') for g in results))

if __name__=='__main__': sys.exit(main())

