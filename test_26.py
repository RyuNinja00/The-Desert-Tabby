"""Isolated 2.6 regressions. Set BROWSER_TEST=1 for the full operator flow."""
import io,json,os,sqlite3,tempfile,threading,time,zipfile
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen,Request
from contextlib import closing

tmp=tempfile.TemporaryDirectory()
root=Path(tmp.name)
key='d'*32
admin='a'*32
os.environ.update(DB=str(root/'test.db'),SENSOR_KEY=key,ADMIN_KEY=admin)
import server,storage,backup,pico_bridge
class Quiet(server.API):
    def log_message(self,*args): pass
http=server.ThreadingHTTPServer(('127.0.0.1',0),Quiet)
url='http://127.0.0.1:%d'%http.server_port
threading.Thread(target=http.serve_forever,daemon=True).start()

def post(path,obj,token=admin,status=200):
    try:
        with urlopen(Request(url+path,json.dumps(obj).encode(),{'X-Key':token}),timeout=10) as r:
            assert r.status==status
            return r.read()
    except HTTPError as exc:
        assert exc.code==status,(path,exc.code,status)
def read(path='/live'):
    return json.load(urlopen(url+path))
def push(i,h=15,status=200,**fields):
    body=dict(id='Inside',board='AA000001',serial='0022AABB',sensor='SHT41',boot='1234567890ABCDEF',
              seq=i,t=20,h=h,signal=-51,interval=2,ok=True)
    return post('/sample',{**body,**fields},key,status)

base=time.time()-1000
server.now=lambda:base
push(1)
post('/control',dict(op='rule',sensor='Inside',timeout=35,rh=25))
post('/projects',{},key,403)
post('/sample',{},admin,403)
post('/backup',{},key,403)
for i,h in [(2,40),(3,20),(4,15),(4,15)]: push(i,h)
assert len(urlopen(url+'/log.csv').readlines())==5
assert read()['alerts'][0]['peak']==40 and read()['alerts'][0]['closed']
server.now=lambda:base+.25
post('/projects',dict(action='create',name='Cabinet',revision=1,sensors=['Inside']))
server.now=lambda:base+.5
push(5,12)
assert len(urlopen(url+'/log.csv?project=2').readlines())==2
assert len(urlopen(url+'/log.csv').readlines())==5
server.now=lambda:base+4
push(8,16,history=[[6,3900,23,14,'0022AABB',True],[7,2000,22,41,'0022AABB',True]])
push(8,16,history=[[6,3900,23,14,'0022AABB',True],[7,2000,22,41,'0022AABB',True]])
assert read()['nodes']['Inside'][2]==16 and read()['alerts'][0]['peak']==41
assert len(urlopen(url+'/log.csv').readlines())==6
assert len(urlopen(url+'/log.csv?project=2').readlines())==4
push(10,history=[[9,500,22,150,'0022AABB',True]],status=400)
assert read()['nodes']['Inside'][2]==16
server.now=lambda:base+10
push(11,ok=False)
for age in (46,61,181):
    server.now=lambda age=age:base+10+age
    assert read()['boards'][0]['ok'] is False
with closing(sqlite3.connect(server.DB)) as db,db:
    storage.watchdog(db,server.now(),server.latest(db))
assert {a['kind'] for a in read()['alerts'] if not a['closed']}=={'Offline','Probe fault'}
push(12)
assert all(a['closed'] for a in read()['alerts'])
assert read()['boards'][0]['ok'] is True
post('/projects',dict(action='move',sensors=['Inside'],project=1,revision=2))
post('/control',dict(op='start',name='Seal test',sensor='Inside',room='',goal=20,setup='EPDM',batch='B1',tare=10,initial=180))
server.now=lambda:base+193
push(13,40)
post('/control',dict(op='door',rid=1))
server.now=lambda:base+201
push(14,20)
server.now=lambda:base+845
push(15,15)
post('/control',dict(op='finish',rid=1,final=183))
run=read('/lab')['runs'][0]
assert run['recovered']==[8] and run['gain']==3 and run['gaps']==1 and run['rate']<0
archive=zipfile.ZipFile(io.BytesIO(urlopen(url+'/bundle.zip').read()))
assert set(archive.namelist())=={'window.json','samples.csv','calibrated.csv','events.csv','runs.csv','alerts.csv','faults.csv'}
assert b'Seal test' in archive.read('runs.csv')
assert read('/health')['separateKeys']
path=root/'backup.db'
path.write_bytes(post('/backup',{}))
backup.copy(path,root/'restored.db')
try: backup.copy(path,root/'restored.db')
except FileExistsError: pass
else: raise AssertionError('Overwrote existing destination')
with closing(sqlite3.connect(root/'restored.db')) as db,closing(sqlite3.connect(server.DB)) as orig:
    for table in ('samples','runs','alerts','bins','assignments','events','faults'):
        assert list(db.execute('select * from '+table))==list(orig.execute('select * from '+table))
server.now=time.time
with closing(sqlite3.connect(root/'usb.db')) as db:
    db.execute('create table spool(id integer primary key,ts real,body text)')
    pico_bridge.enqueue(db,json.dumps(dict(id='Room',board='BB000000',serial='CC000000',sensor='SHT45',ok=True,t=21,h=45)))
    try: pico_bridge.deliver(db,url+'/sample','wrong')
    except HTTPError: pass
    assert db.execute('select count(*) from spool').fetchone()==(1,)
with closing(sqlite3.connect(root/'usb.db')) as db:
    assert pico_bridge.deliver(db,url+'/sample',key)
    assert not pico_bridge.deliver(db,url+'/sample',key)
assert read()['nodes']['Room'][2]==45
print('Identity, migration boundaries, replay, alerts, roles, backup, archive and USB recovery passed.')
if os.getenv('BROWSER_TEST'):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b=pw.chromium.launch(executable_path=os.getenv('CHROME'),args=['--no-sandbox'])
        page=b.new_page(viewport={'width':375,'height':820})
        page.set_default_timeout(8000)
        errors=[]
        page.on('pageerror',lambda e: errors.append(str(e)))
        page.route('**/live',lambda route: route.abort())
        page.goto(url)
        page.wait_for_selector('#connection:text("Server unavailable")')
        assert page.is_disabled('#printReport') and page.is_disabled('#lab')
        page.unroute('**/live')
        page.reload()
        page.wait_for_function('!!data && streamUp')
        def click(s): page.click('#'+s)
        def save():
            if page.is_visible('#workKey'): page.fill('#workKey',admin)
            click('submit')
            page.wait_for_selector('#workflow',state='hidden')
        click('sensors')
        page.click('[data-build="Inside"]')
        assert page.input_value('#fwName')=='Inside'
        page.select_option('#fwInterval','1')
        assert page.evaluate("makeProfile('pico')[426]")==1
        click('fwBack')
        click('sensors')
        page.click('[data-config="Inside"]')
        click('profile')
        page.fill('#source','Reference A')
        page.fill('#deltaH','1.2')
        save()
        click('sensors')
        push(16,18)
        page.wait_for_selector('#cards :text("Raw 18.00% RH")')
        click('lab')
        click('startRun')
        page.fill('#runName','Second seal')
        page.select_option('#inside','Inside')
        page.select_option('#room','Room')
        save()
        push(17,42)
        push(17,45,id='Room',board='BB000000',serial='CC000000',sensor='SHT45')
        click('lab')
        click('door')
        save()
        push(18,18)
        click('lab')
        click('finish')
        save()
        assert read('/lab')['runs'][0]['pairs']>=1
        click('lab')
        page.wait_for_selector('#printRuns')
        page.evaluate('window.print=()=>window.report=document.querySelector("#reportBody").innerText')
        click('printRuns')
        assert 'Second seal' in page.evaluate('window.report')
        click('alerts')
        # Reading an alert keeps the list open so the next one can be read too.
        page.click('button[id^="ack"]')
        page.wait_for_selector('#fields small:text-is("Read")')
        click('submit')
        click('sensors')
        page.click('[data-config="Inside"]')
        click('hideNode')
        save()
        page.wait_for_function("!ids().includes('Inside')")
        click('settings')
        click('maintenance')
        click('restore0')
        save()
        page.wait_for_function("ids().includes('Inside')")
        click('sensors')
        click('back')
        page.wait_for_function('data&&!!fixed')
        frozen=page.evaluate('data.end')
        push(19,19)
        page.wait_for_function('live.nodes.Inside[2]===20.2&&live.rawNodes.Inside[2]===19')
        assert page.evaluate('data.end')==frozen
        click('follow')
        page.wait_for_function('data?.nodes.Inside.edges[1][2]===20.2')
        page.evaluate('stream.close();stream.onerror()')
        push(20,20)
        page.wait_for_function('live.nodes.Inside[2]===21.2&&live.rawNodes.Inside[2]===20')
        page.reload()
        page.wait_for_function('streamUp&&data?.nodes.Inside.edges[1][2]===21.2')
        assert page.evaluate('document.body.scrollWidth<=innerWidth')
        assert not errors,errors
        b.close()
    print('Operator workflows, paused chart, fallback and reconnect passed.')
http.shutdown()
