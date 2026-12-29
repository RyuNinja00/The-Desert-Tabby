"""Simulate GitHub, run a real stage/backup and exercise trial and fallback selection."""
from contextlib import closing
import io, json, os, sqlite3, subprocess, sys, tempfile, threading, zipfile
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen
from urllib.error import HTTPError

import updates

assert updates.metadata(updates.ROOT)==json.loads((updates.ROOT/'release.json').read_text()),'Run python3 updates.py manifest'

def release(root,commit):
    candidate=root/'fixture'
    package=io.BytesIO()
    with zipfile.ZipFile(package,'w',compression=zipfile.ZIP_DEFLATED) as archive:
        for name in updates.FILES:
            content=(updates.ROOT/name).read_bytes()
            if name in ('server.py','index.html'):
                content=content.replace(server.VERSION.encode(),b'9.8.7')
            dest=candidate/name
            dest.parent.mkdir(exist_ok=True,parents=True)
            dest.write_bytes(content)
            archive.writestr(f'The-Desert-Tabby-{commit}/'+name,content)
        archive.writestr('../../outside','unlisted')
        archive.writestr(f'The-Desert-Tabby-{commit}/sensor.env','unlisted')
    return package.getvalue(),updates.metadata(candidate)

def select_release():
    cwd=Path.cwd()
    try:
        with patch.object(os,'execv') as run:
            updates.launch()
            return Path(run.call_args.args[1][-1]).parent
    finally:
        os.chdir(cwd)

with tempfile.TemporaryDirectory() as temp:
    root=Path(temp)
    updates.STORE=root/'releases'
    updates.STORE.mkdir()
    db=root/'readings.db'
    os.environ.update(DB=str(db),ADMIN_KEY='a'*48,SENSOR_KEY='s'*48,NOTIFY_URL='',
                      TABBY_LAUNCHER=str(updates.ROOT/'updates.py'),TABBY_RELEASES=str(updates.STORE))
    import server
    with closing(sqlite3.connect(db)) as conn,conn:
        conn.execute("insert into events(ts,note,project) values(123,'keep this',1)")
    commit='a'*40
    package,manifest=release(root,commit)
    def fake(host,path,limit):
        if host=='api.github.com':
            assert path.endswith('/git/ref/heads/main')
            return json.dumps({'object':{'sha':commit}}).encode()
        if host=='raw.githubusercontent.com':
            assert path.endswith('/'+commit+'/release.json')
            return json.dumps(manifest).encode()
        assert host=='codeload.github.com' and path.endswith('/zip/'+commit)
        return package
    http=server.ThreadingHTTPServer(('127.0.0.1',0),server.API)
    def post(action,status=200,**kw):
        body=json.dumps(dict(action=action,**kw)).encode()
        request=Request(f'http://127.0.0.1:{http.server_port}/update',body,{'X-Key':'a'*48})
        try: res=urlopen(request,timeout=30)
        except HTTPError as e: res=e
        with res:
            data=json.load(res)
            assert res.status==status,(res.status,data)
            return data
    thread=threading.Thread(target=http.serve_forever,daemon=True)
    thread.start()
    with patch.object(updates,'fetch',fake):
        assert post('check')['available']
        post('install',503,commit='b'*40)
        with patch.dict(manifest,version=server.VERSION):
            assert not post('check')['available']
            post('install',503,commit=commit)
        with patch.dict(manifest,format=99):
            assert not post('check')['supported']
            post('install',503,commit=commit)
        with patch.dict(manifest['files'],{'server.py':'0'*64}):
            post('install',503,commit=commit)
        assert not list(updates.STORE.iterdir()) and not server.restarting.is_set()
        result=post('install',commit=commit)
        thread.join(5)
        assert server.restarting.is_set() and not thread.is_alive()
    http.server_close()
    with closing(sqlite3.connect(updates.STORE/result['backup'])) as snap:
        assert snap.execute('select note from events').fetchone()==('keep this',)
    target=updates.STORE/commit
    assert not (target/'sensor.env').exists() and not (root/'outside').exists()
    assert select_release()==target
    assert select_release()==updates.ROOT  # trial died before binding
    updates.point('pending',commit)
    assert select_release()==target
    with patch.object(updates,'ROOT',target): updates.ready()
    assert select_release()==target
    env=dict(os.environ,PORT='0',HOST='127.0.0.1')
    proc=subprocess.Popen([sys.executable,'-Bu','server.py'],cwd=target,env=env,
                          stdout=subprocess.PIPE,text=True)
    try:
        port=int(proc.stdout.readline().split()[-1])
        health=json.load(urlopen(f'http://127.0.0.1:{port}/health',timeout=5))
        assert health['version']=='9.8.7' and health['release']==commit
        with closing(sqlite3.connect(db)) as conn:
            assert conn.execute('select note from events').fetchone()==('keep this',)
    finally:
        proc.terminate()
        proc.wait(10)
    (target/'index.html').write_text('damaged')
    assert select_release()==updates.ROOT
print('Check, confirmation, downgrade refusal, integrity, backup, trial recovery and new logger passed')
