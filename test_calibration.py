"""End-to-end probe calibration with synthetic readings. Never contacts a live installation."""
from contextlib import closing
from pathlib import Path
import csv, io, json, os, sqlite3, tempfile, threading, time, zipfile
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

tmp=tempfile.TemporaryDirectory()
admin='a'*48
key='s'*48
os.environ.update(SENSOR_KEY=key,ADMIN_KEY=admin,DB=str(Path(tmp.name)/'cal.db'),NOTIFY_URL='')
import server,storage

class Quiet(server.API):
    def log_message(self,*args): pass

http=server.ThreadingHTTPServer(('127.0.0.1',0),Quiet)
threading.Thread(target=http.serve_forever,daemon=True).start()
url='http://127.0.0.1:%d'%http.server_port
stamp=int(time.time()//60)*60-1
server.now=lambda:stamp

def api(path='/live',body=None,status=200,token=admin):
    try:
        result=urlopen(Request(url+path,None if body is None else json.dumps(body).encode(),
                               {'X-Key':token}),timeout=10)
    except HTTPError as e:
        result=e
    with result:
        data=json.load(result)
        assert result.status==status,(result.status,status,data)
        return data

a,b,c='SHT-A0000001','SHT-B0000002','Top-C0000003'
names=[a,b,c]
# Unequal sampling rates, one missing reference interval and a common drift.
def seed():
    with closing(sqlite3.connect(server.DB)) as db,db:
        for idx,n in enumerate(names):
            sn=n[4:]
            db.execute('insert into boards values(?,?,?,?,?,?,?)',(f'EE00000{idx}',n,sn,1,'127.0.0.1',-50,stamp))
            db.execute('insert into board_models values(?,?)',(f'EE00000{idx}','SHT41' if n==c else 'SHT45'))
            for i in range(360):
                if i==5 and n==b: continue
                h=(35.80,35.58,38.73)[idx]+(i%3)*.1
                t=(22.,21.94,21.98)[idx]
                for j in range(2 if n==a else 1):
                    ts=stamp-60*i-j*10
                    db.execute('insert into samples(id,ts,t,h,ah,serial) values(?,?,?,?,?,?)',
                               (n,ts,t,h,storage.absolute(t,h),sn))
seed()

def preview(refs=(a,b),seconds=21600):
    return api('/comparison?'+urlencode(dict(project=1,seconds=seconds,ref=refs,sensor=names),doseq=True))

def submit(view,targets=names,axes='h',status=200,token=admin):
    return api('/control',dict(op='calibrate',project=1,axes=axes,targets=targets,preview=view),status,token)

def manual(n,t,h):
    return api('/control',dict(op='profile',sensor=n,serial=n[4:],dt=t,dh=h,note='Bench reading'))

def originals():
    with closing(sqlite3.connect(server.DB)) as db:
        return [db.execute('select * from '+table+' order by 1,2').fetchall() for table in ('samples','bins')]

before=originals()
view=preview()
assert [view['rows'][n]['dh'] for n in names]==[-.11,.11,-3.04],view
assert [view['rows'][n]['dt'] for n in names]==[-.03,.03,-.01]
assert {v['pairs'] for v in view['rows'].values()}=={359}
assert preview([a])['rows'][c]['dh']==-2.93
submit(view,status=403,token=key)
submit(view,targets=[c,c],status=400)
submit(view,axes='other',status=400)
submit({**view,'refs':[a,a]},status=400)
changed=json.loads(json.dumps(view))
changed['rows'][c]['dh']=0
submit(changed,status=409)
assert not api()['profiles']
# Applying the new profile resolves the active episode without changing its historical peak.
api('/control',dict(op='rule',sensor=c,rh=37,timeout=35))
with closing(sqlite3.connect(server.DB)) as db,db:
    storage.episode(db,1,c,'High RH',stamp-3,True,38.73)

if os.getenv('BROWSER_TEST'):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.getenv('CHROME'))
        page=browser.new_page(viewport=dict(width=1240,height=920))
        page.set_default_timeout(8000)
        errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto(url)
        page.wait_for_function('data&&streamUp')
        page.click('#comparison summary')
        page.wait_for_selector('#offsets tr')
        page.check('#reference input[value="'+b+'"]')
        page.wait_for_selector('#offsets td:text-is("-3.04")')
        assert page.locator('#offsets input:checked').count()==3
        page.uncheck('#calT')
        for width in (375,320,1240):
            page.set_viewport_size(dict(width=width,height=920))
            assert page.evaluate('document.body.scrollWidth<=innerWidth')
            if os.getenv('CAL_CAPTURE'):
                page.locator('#comparison').screenshot(path=os.environ['CAL_CAPTURE']+'/compare'+str(width)+'.png')
        page.click('#reviewCalibration')
        assert '-3.04' in page.inner_text('#fields') and '°C' not in page.inner_text('#fields')
        page.fill('#calNote','Overnight in sealed box')
        page.fill('#workKey',admin)
        page.click('#submit')
        page.wait_for_selector('#workflow',state='hidden')
        page.wait_for_function('data?.calibrated&&live.calibrationRevision===3')
        assert 'Raw 38.73% RH' in page.inner_text('#cards') and '35.7' in page.inner_text('#cards'),page.inner_text('#cards')
        page.check('#rawView')
        page.wait_for_function('data?.raw&&data.nodes["Top-C0000003"].edges[1][2]===38.73')
        page.uncheck('#rawView')
        page.wait_for_function('data?.calibrated&&data.nodes["Top-C0000003"].edges[1][2]===35.69')
        page.reload()
        page.wait_for_function('data?.calibrated&&live.calibrationRevision===3')
        assert not errors,errors
        browser.close()
else:
    submit(view)

assert api()['alerts'][0]['closed']==stamp and api()['alerts'][0]['peak']==38.73
submit(view,status=409)
state=api()
assert state['rawNodes'][c][2]==38.73
assert [state['nodes'][n][2] for n in names]==[35.69]*3
assert state['nodes'][a][1]==22 and state['nodes'][b][1]==21.94
assert state['hourAgo'][a][1]==state['hourAgo'][b][1]==state['hourAgo'][c][1]
assert state['nodes'][c][3]==storage.absolute(21.98,35.69)
# Recalibration always uses the same original values and replaces previous offsets.
submit(preview())
assert api()['nodes']==state['nodes']
assert originals()==before
for window in (900,3600,21600,43200,86400,604800,2592000):
    path='/data?seconds='+str(window)
    cal=api(path)['nodes'][c]
    raw=api(path+'&raw=1')['nodes'][c]
    assert cal['edges'][1][2]==35.69 and raw['edges'][1][2]==38.73
    assert abs(max(row[9] for row in raw['rows'])-max(row[9] for row in cal['rows'])-3.04)<1e-6
    assert len(cal['rows'])==len(raw['rows'])
export=list(csv.DictReader(io.StringIO(urlopen(url+'/log.csv').read().decode())))
assert export[-1]['rh_percent']=='35.69' and export[-1]['raw_rh_percent']=='38.73'
assert export[-1]['profile_id']==str(api()['applied'][c])
with zipfile.ZipFile(io.BytesIO(urlopen(url+'/bundle.zip').read())) as z:
    assert json.loads(z.read('window.json'))['calibrations'][-1]['preview']['refs']==[a,b]
    assert b'38.73' in z.read('samples.csv') and b'35.69' in z.read('calibrated.csv')
submit(preview(),targets=[a,b],axes='t')
assert [api()['nodes'][n][1] for n in names]==[21.97,21.97,21.98]
assert api()['nodes'][a][2]==35.69
assert originals()==before
print('Equal weights, shared windows, authentication, history, raw data, reports and calibration replacement passed')

# A fresh report and a late frame both use the correction, including derived humidity.
api('/control',dict(op='start',sensor=c,room=a,name='Calibration check',batch='',goal=36,tare=0,setup=''))
api('/control',dict(op='door',rid=1))
def report(seq,h,sn='C0000003',history=None):
    packet=dict(id=c,board='EE000002',serial=sn,boot='1234567890ABCDEF',seq=seq,interval=10,
                t=21.98,h=h,signal=-53,sensor='SHT41',ok=True,history=history or [])
    api('/sample',packet,token=key)
stamp+=10
report(3,39,history=[[1,9000,21.98,39,c[4:],True],[2,6000,21.98,42,c[4:],True]])
assert api()['nodes'][c][2]==35.96
alerts=api()['alerts']
assert any(r['kind']=='Recovered high RH' and r['peak']==38.96 for r in alerts)
assert not any(r['closed'] is None for r in alerts)
stamp+=10
report(4,43)
assert any(r['kind']=='High RH' and r['peak']==39.96 and r['closed'] is None for r in api()['alerts'])
api('/control',dict(op='finish',rid=1))
run=api('/lab')['runs'][0]
assert run['high']==39.96 and run['recovered']==[0] and run['pairs']>0
assert run['last'][3]==storage.absolute(21.98,39.96)
# Correct each observation before averaging and clip to the physical RH range.
manual(c,1,5)
stamp+=10
report(5,99)
assert api()['nodes'][c][1:4]==[22.98,100,storage.absolute(22.98,100)]
assert api()['rawNodes'][c][2]==99
manual(c,0,0)
assert api()['nodes'][c]==api()['rawNodes'][c]
manual(c,0,-3.04)
locked=preview()
stamp+=10
report(6,1)
assert api()['nodes'][c][2:4]==[0,0]
stamp+=10
report(7,40,'F0000003')
assert api()['nodes'][c][2]==40 and c not in api()['applied']
submit(locked,status=409)
submit(preview(),status=409)
source=api('/data?seconds=21600')['nodes'][c]
assert source['edges'][1][2]==40 and min(r[8] for r in source['rows'])==0
# A partial window and half-hundredth tie give equal and opposite reference offsets.
stamp+=1000
with closing(sqlite3.connect(server.DB)) as db,db:
    for n,t,h,sn in [(a,22,35.8,a[4:]),(b,21.95,35.58,b[4:]),(c,20,90,'F0000003')]:
        for slot in range(6):
            db.execute('insert into samples(id,ts,t,h,ah,serial) values(?,?,?,?,?,?)',
                       (n,stamp-slot*60,t,h,storage.absolute(t,h),sn))
outlier=preview(seconds=900)
assert [outlier['rows'][n]['dt'] for n in (a,b)]==[-.03,.03]
revision=api()['calibrationRevision']
submit(outlier,status=400)
assert api()['calibrationRevision']==revision
# Require five complete intervals and reject the whole batch if any selected row is invalid.
stamp+=3000
short=preview(seconds=900)
assert not short['rows'][a]['pairs']
submit(short,status=400)
print('Live alerts, replay, experiment reports, clipping, reset, serial changes and empty comparisons passed')
http.shutdown()
