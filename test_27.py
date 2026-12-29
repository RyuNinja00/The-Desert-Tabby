"""2.7 regressions. Each block names the fault it guards against. BROWSER_TEST=1 adds the interface."""
import base64,json,os,re,signal,sqlite3,subprocess,sys,tempfile,threading,time
from contextlib import closing
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request,urlopen

root=Path(__file__).resolve().parent
tmp=tempfile.TemporaryDirectory()
key,admin='k'*32,'a'*32

# A stand-in for ntfy or Discord that records what arrives.
received=[]
class Inbox(BaseHTTPRequestHandler):
    def do_POST(self):
        received.append((self.headers.get('Title'),self.rfile.read(int(self.headers['Content-Length'])).decode()))
        self.send_response(500 if self.path=='/broken' else 200)
        self.end_headers()
    def log_message(self,*args): pass
inbox=ThreadingHTTPServer(('127.0.0.1',0),Inbox)
threading.Thread(target=inbox.serve_forever,daemon=True).start()
os.environ.update(DB=tmp.name+'/new.db',SENSOR_KEY=key,ADMIN_KEY=admin,NOTIFY_URL=f'http://127.0.0.1:{inbox.server_port}/topic')
import server,storage,lab,notify,pico_bridge

class Quiet(server.API):
    def log_message(self,*args): pass
http=ThreadingHTTPServer(('127.0.0.1',0),Quiet)
url=f'http://127.0.0.1:{http.server_port}'
threading.Thread(target=http.serve_forever,daemon=True).start()

def post(path,body,token=admin):
    try:
        with urlopen(Request(url+path,json.dumps(body).encode(),{'X-Key':token}),timeout=10) as r: return r.status,json.load(r)
    except HTTPError as exc: return exc.code,json.load(exc)
def read(path='/live'): return json.load(urlopen(url+path))
def push(seq,h=15,**extra):
    body=dict(id='Box',board='AA000001',serial='0022AABB',sensor='SHT41',boot='1234567890ABCDEF',
              seq=seq,t=20,h=h,signal=-51,interval=2,ok=True)
    return post('/sample',{**body,**extra},key)[0]
def control(**body): return post('/control',body)

# One version number everywhere a person can see it.
page=(root/'index.html').read_text(encoding='utf-8')
assert f'The Desert Tabby {server.VERSION} ·' in page
assert f'# The Desert Tabby {server.VERSION} ' in (root/'README.md').read_text(encoding='utf-8')
assert f'# The Desert Tabby {server.VERSION} ' in (root/'HANDOFF.md').read_text(encoding='utf-8')
embedded=re.search(r'id="bridgeDownload" href="data:text/plain;base64,([^"]+)',page)[1]
assert base64.b64decode(embedded)==(root/'pico_bridge.py').read_bytes(),'Run python3 make_offline.py to refresh the embedded bridge'

# Humidity hovering at the limit is one alert, not one every few seconds.
assert push(1)==200
assert control(op='rule',sensor='Box',rh=20,timeout=35)[0]==200
for i in range(60): push(2+i,20.1 if i%2 else 19.9)
high=[a for a in read('/lab?alerts=1')['alerts'] if a['kind']=='High RH']
assert len(high)==1 and high[0]['closed'] is None,high
push(70,19.4)
assert read('/lab?alerts=1')['alerts'][0]['closed']
# A limit of zero must still be able to clear.
control(op='rule',sensor='Box',rh=0,timeout=35); push(71,1); push(72,0)
assert all(a['closed'] for a in read('/lab?alerts=1')['alerts'])
control(op='rule',sensor='Box',rh=20,timeout=35)

# Restarting the collector is not a sensor outage, but silence after the restart is.
with closing(sqlite3.connect(server.DB)) as db:
    stamp=time.time()+300
    def offline(now,since):
        storage.watchdog(db,now,server.latest(db),since)
        found=db.execute("select opened from alerts where kind='Offline' and closed is null").fetchall()
        db.rollback()
        return found
    assert not offline(stamp,stamp-3)
    assert offline(stamp+40,stamp)==[(stamp+35,)]

# Refusals say why, and malformed identifiers are the client's mistake.
assert control(op='ack',aid=[1])[0]==400
assert post('/projects',dict(action='create',name='x'*40,revision=1))==(400,{'error':'Use a project name of 1 to 36 characters.'})
status,reply=post('/control',dict(op='archive',kind='project',project=1,hide=True))
assert status==400 and 'first project' in reply['error']
assert post('/control',{},'wrong')[1]['error'].startswith('Wrong key')
assert control(op='start',name='Seal',sensor='Box',room='',goal=20,setup='',batch='',tare=0)[0]==200
status,reply=control(op='archive',kind='sensor',sensor='Box',hide=True)
assert status==409 and 'Seal' in reply['error']
status,reply=control(op='start',name='Again',sensor='Box',room='',goal=20,setup='',batch='',tare=0)
assert status==409 and 'already running' in reply['error']
assert control(op='finish',rid=1)[0]==200

# Notes can be backdated, corrected and removed, only inside their own project.
now=time.time()
assert post('/event',dict(note='Earlier',ts=now-600))[0]==200
assert post('/event',dict(note='Tomorrow',ts=now+86400))[0]==400
data=read('/data')
row=[e[1] for e in data['events']].index('Earlier')
eid=data['eventIds'][row]
assert abs(data['events'][row][0]-(now-600))<.01
assert post('/projects',dict(action='create',name='Other',revision=1))[0]==200
assert control(op='noteEdit',project=2,id=eid,note='Stolen',ts=now)[0]==409
assert control(op='noteEdit',id=eid,note='Corrected',ts=now-500)[0]==200
assert [now-500,'Corrected'] in read('/data')['events']
assert control(op='noteDelete',project=2,id=eid)[0]==409
assert control(op='noteDelete',id=eid)[0]==200 and control(op='noteDelete',id=eid)[0]==409
assert 'Corrected' not in str(read('/data')['events'])

# Marking everything read must not hide an alert that arrived after the list was drawn.
push(80,30); push(81,10); shown=read('/lab?alerts=1')['alerts']
push(82,31)
assert control(op='ackAll',upto=max(a['aid'] for a in shown))[0]==200
unread=[a for a in read('/lab?alerts=1')['alerts'] if not a['ack']]
assert len(unread)==1 and unread[0]['peak']==31
push(83,10)

# The hour-ago value is the ten-minute mean from that time.
with closing(sqlite3.connect(server.DB)) as db,db:
    slot=int((time.time()-3600)//600)*600
    for i,h in enumerate((40,42)): db.execute('insert into samples(id,ts,t,h,ah,signal,project) values(?,?,20,?,7,-50,1)',('Box',slot+10+i,h))
assert read()['hourAgo']['Box'][1]==41 or int((time.time()-3600)//600)*600!=slot

# Downloads announce their size, and one that fails midway is cut off instead of gaining an error page.
for path in ('/live','/','/bundle.zip','/firmware/pico.json'):
    with urlopen(url+path) as r: assert int(r.headers['Content-Length'])==len(r.read()),path
with urlopen(Request(url+'/backup',b'{}',{'X-Key':admin})) as r: assert int(r.headers['Content-Length'])==len(r.read())
def broken(self,*args):
    self.reply(b'time_utc,node\r\n','text/csv')
    raise sqlite3.OperationalError('disk I/O error')
def full(*args): raise OSError(28,'No space left on device')
keep=Quiet.export,lab.bundle
Quiet.export,lab.bundle=broken,full
assert urlopen(url+'/log.csv').read()==b'time_utc,node\r\n'
try: urlopen(url+'/bundle.zip')
except HTTPError as exc: assert exc.code==503
else: raise AssertionError('A full disk was not reported')
Quiet.export,lab.bundle=keep

# One message per problem and one when it clears. Backlog and quick repeats stay silent.
with closing(sqlite3.connect(server.DB,isolation_level=None)) as db:
    watcher=notify.Watcher(db)
    assert watcher.scan(db,1000)==[]
    def alert(kind,opened,closed=None): return db.execute('insert into alerts(project,sensor,kind,opened,peak,closed) values(1,?,?,?,31,?)',('Box',kind,opened,closed)).lastrowid
    aid=alert('High RH',1000)
    alert('Recovered high RH',900,950)
    assert watcher.scan(db,1003)==[('Box: High RH','Humidity is 31.0% RH, above the 20% limit. (BoxTurtle)')]
    db.execute('update alerts set closed=1300 where aid=?',(aid,))
    assert watcher.scan(db,1303)==[('Box: cleared','High RH ended after 5 min. (BoxTurtle)')]
    alert('High RH',1400)
    assert watcher.scan(db,1403)==[]
    alert('High RH',3000)
    assert len(watcher.scan(db,3003))==1
assert post('/notify',{})==(200,{'sent':True}) and received[-1][0]=='The Desert Tabby: test'
assert read('/health')['notify']['ok'] is True and notify.URL not in urlopen(url+'/health').read().decode()
good,notify.URL=notify.URL,notify.URL.replace('/topic','/broken')
assert post('/notify',{})[0]==502
notify.URL='https://discord.com/api/webhooks/1/x'
assert json.loads(notify.request('A','B').data)['allowed_mentions']=={'parse':[]}
notify.URL=''
assert post('/notify',{})[0]==409
notify.URL=good

# A damaged entry in the USB queue is skipped and costs no other reading.
with closing(sqlite3.connect(tmp.name+'/usb.db')) as db:
    db.execute('create table spool(id integer primary key,ts real,body text)')
    frame=lambda i:json.dumps(dict(id='Pico',board='BB000000',serial='CC000000',sensor='SHT45',ok=True,t=21,h=45,
        boot='A000000000000000',seq=i,fw='2.6',interval=2,queued=0,dropped=0,up=i))
    for i in range(1,9): pico_bridge.enqueue(db,frame(i)); time.sleep(.01)
    with db:
        db.executemany('update spool set body=? where id=?',[('null',1),('{damaged',3),('{}',6),('[]',7)])
    turns=0
    while pico_bridge.deliver(db,url+'/sample',key,turns%2==0): turns+=1
with closing(sqlite3.connect(server.DB)) as db:
    assert [r[0] for r in db.execute("select seq from samples where id='Pico' order by seq")]==[2,4,5,8]

# docker stop sends SIGTERM. Run from another folder to prove the paths no longer depend on it.
env={**os.environ,'DB':tmp.name+'/term.db','PORT':'0','HOST':'127.0.0.1','PYTHONUNBUFFERED':'1'}
proc=subprocess.Popen([sys.executable,str(root/'server.py')],cwd=tmp.name,env=env,stdout=subprocess.PIPE,text=True)
assert 'listening' in proc.stdout.readline()
began=time.monotonic(); proc.send_signal(signal.SIGTERM)
if os.name=='nt':
    # TerminateProcess on Windows does not deliver POSIX SIGTERM to Python.
    proc.wait(8)
else:
    assert proc.wait(8)==0 and time.monotonic()-began<4 and 'Stopped cleanly' in proc.stdout.read()
print('Alert noise, restarts, refusals, notes, trends, downloads, notifications, USB queue and shutdown passed')

if os.getenv('BROWSER_TEST'):
    from playwright.sync_api import sync_playwright
    # Two updates a second, as with four boards at two seconds.
    stop=threading.Event()
    def feed():
        i=100
        while not stop.wait(.25):
            i+=1; push(i,15+i%3)
    threading.Thread(target=feed,daemon=True).start()
    with sync_playwright() as pw:
        b=pw.chromium.launch(executable_path=os.getenv('CHROME'),args=['--no-sandbox'])
        errors=[]
        def open_page(path='',**options):
            context=b.new_context(**options); p=context.new_page()
            p.set_default_timeout(8000); p.on('pageerror',lambda e:errors.append(str(e)))
            p.goto(url+'/'+path); p.wait_for_function('!!data')
            return p
        p=open_page(viewport=dict(width=1280,height=900))
        # A press that spans live updates still counts.
        p.click('#sensors')
        p.wait_for_selector('[data-config=Box]')
        for _ in range(8):
            spot=p.evaluate("(()=>{const r=document.querySelector('[data-config=Box]').getBoundingClientRect();return [r.x+20,r.y+10]})()")
            p.mouse.move(*spot); p.mouse.down(); p.wait_for_timeout(600); p.mouse.up()
            p.wait_for_selector('#workflow',state='visible'); p.click('#abort')
        # Technical details stay open while cards refresh.
        p.click('summary[data-more="Box"]'); p.wait_for_timeout(900)
        assert p.locator('details[data-detail="Box"]').get_attribute('open') is not None
        assert '0022AABB' in p.inner_text('#manageGrid')
        # Address, back button and reload agree on the view.
        assert p.url.endswith('#sensors'); p.go_back(); p.wait_for_selector('#cards article')
        p.goto(url+'/#project-2'); p.reload(); p.wait_for_selector('#empty:visible')
        assert p.inner_text('#projectTitle')=='Other'
        p.click('[data-project="1"]')
        # Log a note in the past, fix it, delete it.
        p.wait_for_selector('#cards article')
        p.click('#add'); p.fill('#note','Typo hree')
        p.fill('#when',p.evaluate('localTime(live.now-300)')); p.click('#save')
        p.wait_for_selector('#error:has-text("operator key")')
        p.fill('#key',admin); p.click('#save'); p.wait_for_selector('#events li:has-text("Typo hree")')
        p.click('#events li:has-text("Typo hree") button'); p.fill('#note','Typo here'); p.click('#save')
        p.wait_for_selector('#events li:has-text("Typo here")')
        assert abs([e for e in read('/data')['events'] if e[1]=='Typo here'][0][0]-(time.time()-300))<30
        p.click('#events li:has-text("Typo here") button'); p.click('#removeNote'); p.click('#removeNote')
        p.wait_for_selector('#entry',state='hidden'); p.wait_for_function("!document.querySelector('#events').innerText.includes('Typo')")
        # Every alert in one press. The refusal text from the server reaches the person.
        p.click('#alerts'); p.click('#ackAll'); p.wait_for_selector('#ackAll',state='detached')
        assert 'On.' in p.inner_text('#push') or p.wait_for_selector('#push:has-text("On.")')
        p.click('#submit')
        # Check history shows dates.
        p.click('#check'); p.click('#startCheck'); p.click('#submit'); p.wait_for_selector('#checkHistory')
        assert 'Invalid' not in p.inner_text('#checkHistory')
        p.click('#submit')
        # Fahrenheit changes the screen, never the data.
        p.click('#settings'); p.select_option('#temp','F'); p.select_option('#theme','dark'); p.click('#submit')
        p.wait_for_selector('#cards :text("68.0 °F")')
        p.check('#metric input[value="1"]'); assert '°F' in p.inner_text('#summary') and '68.0' in p.inner_text('#totals')
        assert ',Box,20.0,' in urlopen(url+'/log.csv').read().decode() and p.evaluate('document.documentElement.dataset.theme')=='dark'
        # Printing always uses light colours and then restores the screen.
        p.evaluate("dispatchEvent(new Event('beforeprint'))"); assert p.evaluate("css('--grid')")=='#f0e4d9'
        p.evaluate("dispatchEvent(new Event('afterprint'))"); assert p.evaluate("css('--grid')")=='#3c2a22'
        # Commands use the real file name, at a readable size, and warn about addresses boards cannot reach.
        p.click('#firmwareTab')
        assert max(p.evaluate("[...document.querySelectorAll('#fwInstructions *')].map(e=>parseFloat(getComputedStyle(e).fontSize))"))<18
        for address,word in [('http://box.tail1.ts.net:8787','Tailscale'),('http://100.101.2.3:8787','Tailscale'),('http://tower.local:8787','IP address'),('http://192.168.1.50:8787','')]:
            p.fill('#fwURL',address); assert word in p.inner_text('#fwHint') if word else p.locator('#fwHint').is_hidden()
        p.fill('#fwName','Tray-2'); p.fill('#fwSSID','Net'); p.fill('#fwPassword','password1'); p.fill('#fwKey',key)
        with p.expect_download(): p.click('#fwBuild')
        assert 'Tabby-esp8266-Tray-2-SHT41.bin' in p.inner_text('#fwInstructions')
        p.click('#fwBack'); assert p.input_value('#fwKey')==''
        # A phone keeps the chart readout after the finger lifts, and nothing overflows sideways.
        phone=open_page(viewport=dict(width=390,height=844),has_touch=True,is_mobile=True)
        phone.locator('canvas').scroll_into_view_if_needed(); phone.locator('canvas').tap(position=dict(x=320,y=100)); phone.wait_for_timeout(700)
        assert 'Box' in phone.inner_text('#tip') and '% RH' in phone.inner_text('#tip')
        phone.touchscreen.tap(20,200); phone.wait_for_timeout(100); assert 'Tap the chart' in phone.inner_text('#tip')
        for button in ('#home','#sensors','#firmwareTab','#settings'):
            assert phone.locator(button).bounding_box()['height']>=44
        for width in (320,360,390,700,701,900,1101):
            phone.set_viewport_size(dict(width=width,height=800))
            for view in ('#sensors','#firmwareTab'):
                phone.click(view); assert phone.evaluate('document.documentElement.scrollWidth<=innerWidth'),(width,view)
            phone.click('[data-project="1"]'); assert phone.evaluate('document.documentElement.scrollWidth<=innerWidth'),width
        # One failed stream request is retried instead of leaving the page on slow polling forever.
        slow=b.new_page(); slow.on('pageerror',lambda e:errors.append(str(e)))
        slow.route('**/stream',lambda r:r.fulfill(status=503)); slow.goto(url); slow.wait_for_timeout(1500); assert not slow.evaluate('streamUp')
        slow.unroute('**/stream'); slow.wait_for_function('streamUp',timeout=12000)
        # Settings from an old version must not turn into a request loop.
        slow.evaluate("localStorage.setItem('TurtleLog:display',JSON.stringify({range:3600}))")
        hits=[]; slow.on('request',lambda r:hits.append(1) if r.url.endswith('/live') else None)
        slow.reload(); slow.wait_for_timeout(3000); assert len(hits)<6,len(hits)
        assert slow.evaluate('span()')==3600
        assert not errors,errors
        stop.set(); b.close()
    print('Clicks during updates, routing, notes, alerts, units, themes, firmware help, phone chart and stream recovery passed')
http.shutdown()
