"""End-to-end calibration checks. Set BROWSER_TEST=1 for the two-viewer workflow."""
from contextlib import closing
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import csv, io, json, os, sqlite3, tempfile, threading, zipfile

tmp=tempfile.TemporaryDirectory()
admin,key='a'*32,'s'*32
os.environ.update(DB=str(Path(tmp.name)/'test.db'),ADMIN_KEY=admin,SENSOR_KEY=key,NOTIFY_URL='')
import server, storage

class Quiet(server.API):
    def log_message(self,*args): pass

http=server.ThreadingHTTPServer(('127.0.0.1',0),Quiet)
url=f'http://127.0.0.1:{http.server_port}'
threading.Thread(target=http.serve_forever,daemon=True).start()
stamp=1700000400
server.now=lambda:stamp
a,b='A1234567','B1234567'

def api(path='/live',body=None,status=200,token=None):
    req=Request(url+path,None if body is None else json.dumps(body).encode(),
                {'X-Key':token or (key if path=='/sample' else admin)})
    try: response=urlopen(req,timeout=10)
    except HTTPError as e: response=e
    with response:
        data=json.load(response)
        assert response.status==status,(response.status,data)
        return data

def push(i,h=38.64,sn=a,room=False,**kw):
    api('/sample',dict(id='Room' if room else 'Box',board='11111111' if room else '22222222',
                       boot='ABCD1234ABCD1234',seq=i,serial=sn,t=22,h=h,signal=-60,**kw))

def save(dt=0,dh=-3.02,sn=a,status=200,token=admin,**extra):
    api('/control',dict(op='profile',sensor='Box',serial=sn,dt=dt,dh=dh,
                        note='Bench <test> & probe',**extra),status,token)

def history():
    return api('/calibration?sensor=Box&serial='+a)

def high():
    return [x for x in api()['alerts'] if x['kind']=='High RH' and not x['closed']]

# An existing 2.9 profile must take effect without waiting for another frame.
push(1)
with closing(sqlite3.connect(server.DB)) as db,db:
    db.execute('alter table alerts drop column peak_profile')
    db.execute("insert into profiles values(1,'Box',?,?,0,-3.02,'Original')",(a,stamp))
    before=db.execute('select * from samples').fetchall()
    storage.migrate(db)
    storage.migrate(db)
    assert db.execute('select * from samples').fetchall()==before
assert api()['nodes']['Box'][2]==35.62 and api()['rawNodes']['Box'][2]==38.64
save(status=403,token=key)
save(sn=b,status=409)
save(status=409,previous=0)
save(dh=31,status=400)
assert len(history())==1
api('/control',dict(op='rule',sensor='Box',rh=36,timeout=35))
stamp+=1
push(2)
assert not high()
save(dh=1)
assert high()[0]['peak']==39.64
save(dt=.5)
assert not high()
stamp+=10
push(5,history=[[3,4000,22,39.02,a,True],[4,2000,22,40,a,True]])
recovered=[x for x in api()['alerts'] if x['kind']=='Recovered high RH']
assert len(recovered)==1 and recovered[0]['peak']==36.98 and recovered[0]['peak_profile']==3
stamp+=1
push(6,1)
assert api()['nodes']['Box'][1:4]==[22.5,0,0]
stamp+=1
push(7,40,b)
assert api()['nodes']['Box'][2]==40 and 'Box' not in api()['applied']
save(sn=b,dh=5)
stamp+=1
push(8,99,b)
assert high()[0]['peak']==100 and high()[0]['peak_profile']==4
stamp+=1
push(9,35,a)
assert not high() and api()['profiles']['Box']['pid']==3

def check_graph():
    points=api('/data')['nodes']['Box']
    raw=api('/data?raw=1')['nodes']['Box']
    assert points['edges'][0][1:]==[22.5,35.62,storage.absolute(22.5,35.62)]
    assert raw['edges'][0][1:3]==[22,38.64]
    for span in [21600,43200,86400,604800,2592000]:
        series=api('/data?seconds='+str(span))['nodes']['Box']
        assert series['edges']==points['edges']
        assert len(series['rows'])==1
        r=series['rows'][0]
        assert r[5]==len(points['rows'])
        for i in (1,2,3):
            values=[v[i] for v in points['rows']]
            assert abs(r[i]-sum(values)/len(values))<=.000501
            assert r[4+2*i:6+2*i]==[min(values),max(values)]

check_graph()
# Replay between existing first and last timestamps invalidates the cached mean.
push(12,35,a,history=[[10,7000,20,10,a,True]])
check_graph()
with urlopen(url+'/log.csv') as r:
    rows=list(csv.DictReader(io.StringIO(r.read().decode())))
with urlopen(url+'/bundle.zip') as r,zipfile.ZipFile(io.BytesIO(r.read())) as z:
    packed=list(csv.DictReader(io.StringIO(z.read('samples.csv').decode())))
assert len(rows)==len(packed)==11
for row,other in zip(rows,packed):
    assert all(row[k]==other[k] for k in storage.CAL_COLUMNS)
    assert row['rh_percent']==other['h']
    assert row['calibration_id']==('3' if row['serial']==a else '4')
assert float(rows[0]['calibrated_rh_percent'])==35.62 and float(rows[0]['rh_percent'])==38.64
stamp+=3600
push(13)
assert api()['hourAgo']['Box'][1]!=api()['rawHourAgo']['Box'][1]
push(13,30,b,True)
stamp+=1
api('/control',dict(op='start',name='Test',sensor='Box',room='Room',goal=36,setup='',batch='',tare=0))
api('/control',dict(op='door',rid=1))
stamp+=5
push(14)
push(14,30,b,True)
api('/control',dict(op='finish',rid=1))
run=api('/lab')['runs'][0]
original=api('/lab?raw=1')['runs'][0]
assert run['recovered']==[5] and run['deltaH']==5.62 and run['high']==35.62
assert original['recovered']==[None] and original['deltaH']==8.64
assert run['deltaA']==round(storage.absolute(22.5,35.62)-storage.absolute(22,30),3)
assert len(history())==3
print('Migration, permissions, conflicts, clipping, swap, replay, alerts, charts, CSV, ZIP and runs passed')

if os.getenv('BROWSER_TEST'):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.getenv('CHROME'))
        p=browser.new_page(viewport=dict(width=375,height=820))
        q=browser.new_page()
        errors=[]
        for page in (p,q):
            page.set_default_timeout(8000)
            page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto(url)
            page.wait_for_function('streamUp&&data?.nodes.Box.edges[1][2]===35.62')
        def mode(value):
            p.check('#basis input[value="'+value+'"]')
            p.wait_for_function('data?.raw==='+str(value=='raw').lower())
        def edit():
            p.click('[data-limit="Box"]')
            p.click('#profile')
        def submit():
            if p.is_visible('#workKey'): p.fill('#workKey',admin)
            p.click('#submit')
            p.wait_for_selector('#workflow',state='hidden')
        assert '35.62' in p.inner_text('#cards') and 'Calibrated' in p.inner_text('#cards')
        mode('raw')
        assert p.evaluate('data.nodes.Box.edges[1][2]')==38.64
        assert not p.locator('#cards .state-warn').count()
        assert '38.64' in p.inner_text('#cards strong >> nth=0')
        p.reload()
        p.wait_for_function('data?.raw&&streamUp')
        p.click('#sensors')
        p.check('#basis input[value="calibrated"]')
        assert '35.62' in p.inner_text('#manageGrid')
        p.click('#return')
        edit()
        p.click('#zeroCal')
        submit()
        q.wait_for_function('data?.nodes.Box.edges[1][2]===38.64')
        p.wait_for_selector('#cards .state-warn')
        edit()
        p.click('#calHistory summary')
        p.wait_for_selector('#restoreCal3')
        assert '<test>' in p.inner_text('#pastProfiles') and not p.locator('#pastProfiles test').count()
        p.click('#restoreCal3')
        assert p.input_value('#deltaH')=='-3.02'
        submit()
        q.wait_for_function('data?.nodes.Box.edges[1][2]===35.62')
        assert history()[0]['pid']==6 and history()[0]['note'].startswith('Restored #3')
        mode('raw')
        stamp+=1
        push(15,38)
        p.wait_for_function('data?.nodes.Box.edges[1][2]===38')
        q.wait_for_function('data?.nodes.Box.edges[1][2]===34.98')
        assert p.evaluate('document.body.scrollWidth<=innerWidth')
        assert not errors,errors
        browser.close()
    print('Two viewers, per-browser mode, live updates, alert status, reset, safe notes and restore passed')
http.shutdown()
http.server_close()
