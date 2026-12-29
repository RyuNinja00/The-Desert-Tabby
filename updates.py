"""Local release launcher and operator-initiated application updates. No Docker API."""
from contextlib import closing
from pathlib import Path
import hashlib
import http.client
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile

REPO = 'RyuNinja00/The-Desert-Tabby'
FILES = ('server.py','storage.py','lab.py','fieldcheck.py','notify.py','updates.py','index.html') + tuple(
    'firmware/'+name+'.json' for name in
    'esp8266 esp32 esp32c2 esp32c2_26 esp32c3 esp32c5 esp32c6 esp32c61 pico picow pico2 pico2w'.split())
ROOT = Path(__file__).resolve().parent
STORE = Path(os.getenv('TABBY_RELEASES','/releases'))
FORMAT = 1

class UpdateError(Exception):
    pass

def require(ok, message='Release verification failed. Keep the current version and check GitHub.'):
    if not ok:
        raise UpdateError(message)

def version(v):
    require(isinstance(v,str) and re.fullmatch(r'\d{1,5}\.\d{1,5}\.\d{1,5}',v))
    return tuple(map(int,v.split('.')))

def metadata(folder):
    text=(folder/'server.py').read_text(encoding='utf-8')
    v=re.search(r"^VERSION = '([^']+)'$",text,re.M)
    require(v and version(v[1]))
    return dict(version=v[1],format=FORMAT,files={
        name:hashlib.sha256((folder/name).read_bytes()).hexdigest() for name in FILES})

def fetch(host,path,limit):
    # Fixed HTTPS origins only. Never forward operator headers or follow redirects.
    with closing(http.client.HTTPSConnection(host,timeout=20)) as conn:
        conn.request('GET',path,headers={'User-Agent':'Desert-Tabby-Updater'})
        with conn.getresponse() as res:
            if res.status==404 and path.endswith('/release.json'):
                raise UpdateError('No update manifest on GitHub main yet. Try again after 2.9 is published.')
            require(res.status==200,f'GitHub returned HTTP {res.status}. Try again later.')
            data=res.read(limit+1)
            require(len(data)<=limit)
            return data

def check(installed):
    ref=json.loads(fetch('api.github.com',f'/repos/{REPO}/git/ref/heads/main',32768))
    sha=ref['object']['sha']
    require(re.fullmatch('[a-f0-9]{40}',sha))
    info=json.loads(fetch('raw.githubusercontent.com',f'/{REPO}/{sha}/release.json',65536))
    available=version(info['version'])>version(installed)
    supported=info['format']==FORMAT and bool(os.getenv('TABBY_LAUNCHER'))
    return dict(installed=installed,latest=info['version'],commit=sha,available=available,
                supported=supported),info

def prepare(installed,commit,db_path):
    status,info=check(installed)
    require(status['available'] and status['supported'],'Use the Unraid terminal instructions for this installation.')
    require(commit==status['commit'],'The GitHub version changed. Check for updates again.')
    require(set(info['files'])==set(FILES))
    raw=fetch('codeload.github.com',f'/{REPO}/zip/{commit}',32*1024**2)
    with tempfile.TemporaryDirectory(dir=STORE) as tmp:
        candidate=Path(tmp)/'app'
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            for name in FILES:
                # The path comes from this install's allowlist, never an archive entry.
                entry=z.getinfo(f'The-Desert-Tabby-{commit}/'+name)
                require(0<entry.file_size<=4*1024**2)
                body=z.read(entry)
                require(hashlib.sha256(body).hexdigest()==info['files'][name])
                path=candidate/name
                path.parent.mkdir(exist_ok=True,parents=True)
                path.write_bytes(body)
        require(metadata(candidate)==info)
        require(f"The Desert Tabby {status['latest']} ·" in (candidate/'index.html').read_text(encoding='utf-8'))
        # Exercise imports and schema initialization against a disposable database.
        env={**os.environ,'DB':str(Path(tmp)/'check.db'),'NOTIFY_URL':'','NOTIFY_TOKEN':'',
             'SENSOR_KEY':'s'*32,'ADMIN_KEY':'a'*32}
        test=subprocess.run([sys.executable,'-B','-c','import server, updates'],cwd=candidate,
                            env=env,timeout=40,capture_output=True)
        require(test.returncode==0,'The new logger failed its startup check. The current version is still running.')
        (candidate/'release.json').write_text(json.dumps(info),encoding='utf-8')
        dest=STORE/commit
        if dest.exists():
            require(metadata(dest)==info==json.loads((dest/'release.json').read_bytes()))
        else:
            candidate.rename(dest)
    path=Path(db_path).resolve()
    require(shutil.disk_usage(STORE).free > path.stat().st_size+32*1024**2,
            'Free space for a database backup before updating.')
    backup=STORE/f'before-{installed}-{time.time_ns()}.db'
    with closing(sqlite3.connect(path)) as src,closing(sqlite3.connect(backup)) as dst:
        src.backup(dst,pages=512)
        require(dst.execute('pragma quick_check').fetchone()==('ok',),'The pre-update backup failed verification.')
    return dict(commit=commit,version=status['latest'],backup=backup.name)

def point(name,commit):
    with tempfile.NamedTemporaryFile('w',dir=STORE,delete=False) as f:
        f.write(commit)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name,STORE/name)

def ready():
    # A trial only becomes the default once the new server has opened SQLite and bound HTTP.
    trial=os.environ.pop('TABBY_TRIAL',None)
    if trial and ROOT==STORE/trial:
        point('current',trial)

def launch():
    os.umask(0o077)
    os.environ['TABBY_LAUNCHER']=str(ROOT/'updates.py')
    os.environ.pop('TABBY_TRIAL',None)
    app=ROOT
    baseline=version(metadata(ROOT)['version'])
    for marker in ('current','pending'):
        pointer=STORE/marker
        if not pointer.is_file():
            continue
        sha=pointer.read_text().strip()
        if marker=='pending':
            pointer.unlink()  # on a failed trial Docker restarts the last working version
        try:
            require(re.fullmatch('[a-f0-9]{40}',sha))
            target=STORE/sha
            info=metadata(target)
            require(info==json.loads((target/'release.json').read_bytes()))
            v=version(info['version'])
            if v>baseline:
                app,baseline=target,v
                if marker=='pending':
                    os.environ['TABBY_TRIAL']=sha
        except (OSError,UpdateError,ValueError):
            print('Ignoring invalid release pointer',marker,flush=True)
    os.chdir(app)
    os.execv(sys.executable,[sys.executable,'-Bu',str(app/'server.py')])

if __name__=='__main__':
    if sys.argv[1:]==['manifest']:
        (ROOT/'release.json').write_text(json.dumps(metadata(ROOT),indent=2)+'\n',encoding='utf-8',newline='\n')
    elif sys.argv[1:]==['launch']:
        launch()
    else:
        raise SystemExit('Use updates.py manifest or updates.py launch')
