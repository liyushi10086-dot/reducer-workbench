"""Per-job isolated NX import staging. Cache validated parts by geometry and translator."""
import hashlib,json,subprocess,shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from core.modeling_engine.ug_nx_backend import UGNXBackend,build_offline_nx_env
from solid import build
from threading import Lock
from filelock import FileLock
WRITE=Lock()

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def prepare(spec,dest,cache):
    exe=UGNXBackend().step214_exe
    settings=exe.with_name('step214ug.def')
    fingerprint=[sha(exe),sha(settings),sha(Path(__file__).with_name('solid.py'))]
    def one(i):
        g=spec['gears'][f'gear_{i}']
        signature=hashlib.sha256(json.dumps([g,fingerprint,i],sort_keys=True).encode()).hexdigest()
        folder=(cache/signature[:24]).resolve()
        folder.mkdir(parents=True,exist_ok=True)
        stem='gear_z'+str(i)
        step=folder/(stem+'.stp')
        part=folder/(stem+'.prt')
        meta=folder/'import.json'
        with FileLock(str(folder/'build.lock'), timeout=300):
            return staged(i,g,signature,folder,stem,step,part,meta)
    def staged(i,g,signature,folder,stem,step,part,meta):
        if not (meta.exists() and step.exists() and part.exists() and json.loads(meta.read_text())==[signature,sha(part),sha(step)]):
            if part.exists():
                import time
                part.rename(folder/(stem+'.invalid-'+str(time.time_ns())))
            with WRITE: build(g,i%2==0,step)
            r=subprocess.run([str(exe),step.name,'o='+part.name,'d='+str(settings)],cwd=folder,
                env=build_offline_nx_env(),capture_output=True,timeout=180)
            (folder/'import.log').write_bytes(r.stdout+r.stderr)
            if r.returncode or not part.exists(): raise RuntimeError('NX import failed '+stem)
            meta.write_text(json.dumps([signature,sha(part),sha(step)]))
        if dest:
            cad,source=dest
            source.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(step,source/step.name)
            shutil.copyfile(part,cad/('high_speed_shaft.prt' if i==1 else part.name))
            shutil.copyfile(meta,source/(stem+'.json'))
            shutil.copyfile(folder/'import.log',source/(stem+'.log'))
    with ThreadPoolExecutor(2) as pool: list(pool.map(one,range(1,5)))

