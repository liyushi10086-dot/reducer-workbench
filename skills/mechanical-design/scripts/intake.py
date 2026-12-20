from pathlib import Path
import json,re

def read(path):
    return json.loads(path.read_text('utf-8-sig'))

def parse(text):
    x={}
    rules=[
        ('belt_force_N',r'拉力|牵引力|F',{'kN':1000,'N':1}),
        ('belt_speed_ms',r'速度|带速|v',{'m/min':1/60,'m/s':1}),
        ('drum_diameter_mm',r'卷筒直径|滚筒直径|D',{'mm':1,'m':1000}),
        ('service_life_h',r'寿命|Lh',{'h':1,'小时':1,'天':24}),
        ('helix_angle_deg',r'螺旋角|β',{'°':1,'度':1})]
    for key,label,units in rules:
        hits=re.findall(r'(?:'+label+r')\s*[:：=]?\s*(\d+(?:\.\d+)?)\s*('+'|'.join(units)+r')(?![a-zA-Z/])',text)
        values={float(n)*units[u] for n,u in hits}
        if len(values)>1: raise ValueError('conflicting '+key)
        if values: x[key]=values.pop()
    kinds=[k for k,v in [('spur','直齿'),('helical','斜齿')] if v in text]
    if len(kinds)==1: x['gear_type']=kinds[0]
    if 'TEST_BENCHMARK_DATA' in text: x['data_origin']='TEST_BENCHMARK_DATA'
    return x

def jobs(p):
    if p.is_dir():
        for f in sorted(p.iterdir()):
            if f.suffix.lower() in ('.json','.xlsx','.txt','.docx','.pdf') and not f.name.endswith('.profile.json'):
                try: yield from jobs(f)
                except Exception as e: yield {'id':f.stem,'error':str(e)}
        return
    ext=p.suffix.lower()
    if ext=='.json':
        data=read(p)
        for i,j in enumerate(data if isinstance(data,list) else [data],1):
            yield {'id':p.stem+('_'+str(i) if isinstance(data,list) else ''),**j}
        return
    if ext=='.xlsx':
        from openpyxl import load_workbook
        wb=load_workbook(p,read_only=True,data_only=True)
        rows=iter(wb.active.values)
        keys=next(rows)
        if len(set(keys))!=len(keys): raise ValueError('duplicate headers')
        for i,row in enumerate(rows,2):
            d={k:v for k,v in zip(keys,row) if v is not None}
            if d: yield dict(id=str(d.pop('id',p.stem+str(i))),inputs=d)
        wb.close()
        return
    if ext=='.docx':
        from docx import Document
        doc=Document(p)
        text='\n'.join([a.text for a in doc.paragraphs]+[' '.join(c.text for c in r.cells) for t in doc.tables for r in t.rows])
    elif ext=='.pdf':
        import fitz
        with fitz.open(p) as doc: text='\n'.join(page.get_text() for page in doc)
    elif ext=='.txt': text=p.read_text('utf-8-sig')
    else: raise ValueError(ext)
    profile=p.with_suffix('.profile.json')
    j=read(profile) if profile.exists() else {}
    x=parse(text)
    for k,v in j.get('inputs',{}).items():
        if k in x and x[k]!=v: raise ValueError('profile conflict '+k)
        x[k]=v
    yield {'id':p.stem,**j,'inputs':x,'source_text':text}

