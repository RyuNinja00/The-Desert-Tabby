import os, tempfile, json, threading, time, math
from urllib.request import Request, urlopen
from urllib.error import HTTPError

tmp=tempfile.TemporaryDirectory()
os.environ.update(DB=tmp.name+'/test.db', SENSOR_KEY='a'*32)
import server
http=server.ThreadingHTTPServer(('127.0.0.1',0),server.API)
url='http://127.0.0.1:%d'%http.server_port
threading.Thread(target=http.serve_forever,daemon=True).start()

def post(name,h,key='a'*32):
    body=json.dumps(dict(id=name,t=20,h=h,signal=-55)).encode()
    try:
        return urlopen(Request(url+'/sample',body,{'X-Key':key})).status
    except HTTPError as e:
        return e.code

assert post('Box',45,'wrong')==403
assert post('Box',101)==400
assert post('<tag>',25)==400
assert post('Box',50)==200
assert abs(json.load(urlopen(url+'/live'))['nodes']['Box'][3]-8.62)<.05
assert len(urlopen(url+'/log.csv').readlines())==2
end=int(time.time())
with server.closing(server.sqlite3.connect(server.DB)) as db,db:
    db.execute('delete from samples')
    db.executemany('insert into samples(id,ts,t,h,ah,signal) values(?,?,?,?,?,?)',
       ((name,end-i*10,21+math.sin(i/60)+(0 if name=='BoxTurtle' else 1),h,0.183*h,-56)
        for name in ('BoxTurtle','Room','Spare') for i in range(60 if name=='Spare' else 0,2200)
        for h in [round((45 if name=='Room' else (18 if name=='Spare' else 15)+20*min(i/360,1))+math.sin(i/20),2)]))
assert len(json.load(urlopen(url+'/data?seconds=86400'))['nodes']['Room']['rows'])<200
def event(note, key='a'*32):
    try:
        return urlopen(Request(url+'/event',json.dumps(dict(note=note)).encode(),{'X-Key':key})).status
    except HTTPError as e:
        return e.code

assert event('bad key','invalid')==403
assert event('  ')==event('x'*141)==400
assert event('Opened door <b>test</b>')==200
assert len(json.load(urlopen(url+'/live'))['nodes'])==3
for span in [900,3600,21600,43200,86400,604800,2592000]:
    suffix='?seconds=%d&end=%d'%(span,end)
    hist=json.load(urlopen(url+'/data'+suffix))
    count=sum(r[5] for node in hist['nodes'].values() for r in node['rows'])
    csv=urlopen(url+'/log.csv'+suffix).readlines()
    assert count==len(csv)-1
    assert hist['end']==end
    assert max(r[9] for r in hist['nodes']['Room']['rows'])==max(float(r.split(b',')[3]) for r in csv[1:] if b',Room,' in r)
if os.getenv('BROWSER_TEST'):
    from playwright.sync_api import sync_playwright, expect
    from pathlib import Path
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=os.environ.get('CHROME'),args=['--no-sandbox'])
        page=browser.new_page()
        page.set_default_timeout(7000)
        errors=[]
        page.on('pageerror',lambda e:errors.append(e))
        page.goto(url)
        page.wait_for_selector('.offline')
        assert page.inner_text('h1')=='The Desert Tabby'
        assert page.title().startswith('The Desert Tabby')
        page.wait_for_function("document.querySelector('header .badge img').naturalWidth>0")
        assert 'TurtleLog' not in page.inner_text('body')
        page.wait_for_selector('#events li')
        assert page.locator('article').count()==3
        assert page.locator('#events b').count()==0
        assert '<b>test</b>' in page.inner_text('#events')
        # Require substantial plotted pixels of the first sensor color, not just axes.
        colored="""() => {
           const c=document.querySelector('canvas'),a=c.getContext('2d').getImageData(0,0,c.width,c.height).data
           let count=0
           for(let i=0;i<a.length;i+=4)if(a[i]===155&&a[i+1]===57&&a[i+2]===37&&a[i+3]>180)count++
           return count
        }"""
        assert page.evaluate(colored)>100
        page.locator('#legend input').first.click()
        assert page.evaluate(colored)==0
        page.locator('#legend input').first.click()
        for metric in ('1','3','2'):
            page.check(f'#metric input[value="{metric}"]')
            assert page.evaluate(colored)>100
        page.check('#range input[value="43200"]')
        page.wait_for_function("document.querySelector('#status').innerText.includes('Averages over 1 min')")
        page.click('#back')
        page.wait_for_function("document.querySelector('#status').innerText.includes('Paused')")
        assert page.locator('#events li').count()==0
        page.click('#follow')
        page.wait_for_selector('#events li')
        page.click('#alerts')
        page.click('#targets')
        page.select_option('#sensor','Room')
        page.fill('#limit','25')
        page.click('#save')
        page.wait_for_selector('.warn')
        page.reload()
        page.wait_for_selector('.warn')
        page.click('#add')
        page.fill('#note','Recharged sieves')
        page.fill('#key','wrong')
        page.click('#save')
        page.wait_for_selector('#error:not(:empty)')
        page.fill('#key','a'*32)
        page.click('#save')
        page.wait_for_selector('#events li:nth-child(2)')
        assert 'Recharged sieves' in page.inner_text('#events')
        with page.expect_download() as attachment:
            page.click('#eventExport')
        assert json.loads(attachment.value.path().read_text())[-1]['note']=='Recharged sieves'
        with page.expect_download() as attachment:
            page.click('#csv')
        assert len(attachment.value.path().read_text().splitlines())>6000
        for w in [320,375,768,1320]:
            page.set_viewport_size(dict(width=w,height=800))
            page.wait_for_timeout(100)
            assert page.evaluate('document.body.scrollWidth<=innerWidth')
        page.goto(Path('index.html').resolve().as_uri())
        page.wait_for_selector('#demo')
        assert page.locator('article').count()==4
        assert page.evaluate(colored)>100
        page.click('#add')
        page.fill('#note','Demo only')
        page.click('#save')
        assert 'Demo only' in page.inner_text('#events')
        assert len(json.load(urlopen(url+'/data'))['events'])==2
        # Demo projects, persistence, sensor manager and display preferences.
        page.click('#sensors')
        expect(page.locator('#manageGrid article')).to_have_count(6)
        page.fill('#search','fridge')
        expect(page.locator('#manageGrid article')).to_have_count(2)
        page.click('#sensors')
        page.click('[data-project="2"]')
        expect(page.locator('#cards article')).to_have_count(2)
        page.click('#newTab')
        page.fill('#name','Workshop')
        page.click('#submit')
        page.check('#choices input[value="Door"]')
        page.fill('#newID','Future')
        page.click('#submit')
        page.click('#submit')
        page.wait_for_selector('[data-project="3"].active')
        expect(page.locator('#cards article')).to_have_count(2)
        page.click('#sensors')
        page.click('[data-node="Door"]')
        page.select_option('#destination','2')
        page.click('#submit')
        page.wait_for_selector('#workflow',state='hidden')
        page.click('#settings')
        page.select_option('#height','400')
        page.check('#short')
        page.click('#submit')
        page.click('#sensors')
        page.reload()
        page.wait_for_selector('[data-project="3"].active')
        expect(page.locator('#cards article')).to_have_count(1)
        page.click('[data-project="2"]')
        expect(page.locator('#cards article')).to_have_count(3)
        assert page.evaluate("document.querySelector('canvas').style.height")=='400px'
        page.click('[data-project="1"]')
        for kind,grams in [('Sieves added','170'),('Sieves removed','173')]:
            page.click('#add')
            page.select_option('#kind',kind)
            page.fill('#mass',grams)
            page.click('#save')
        assert '3.00 g' in page.text_content('#cycles')
        assert page.locator('#offsets tr').count()>=2
        page.click('#sensors')
        page.click('#discover')
        page.click('#submit')
        page.wait_for_selector('[data-device="6"]')
        assert 'Sensor not reading' in page.inner_text('#fields')
        page.click('[data-device="6"]')
        page.select_option('#destination','2')
        page.click('#submit')
        page.wait_for_selector('[data-node="DryerProbe"]')
        # Live networked app. Check authenticated changes, legacy history and isolation.
        page.goto(url)
        page.click('#newTab')
        page.fill('#name','Storage')
        page.click('#submit')
        page.check('#choices input[value="Room"]')
        page.fill('#newID','Probe3')
        page.click('#submit')
        page.fill('#workKey','bad')
        page.click('#submit')
        page.wait_for_selector('#issue:not(:empty)')
        page.fill('#workKey','a'*32)
        page.click('#submit')
        page.wait_for_selector('[data-project="2"].active')
        expect(page.locator('#cards article')).to_have_count(2)
        assert page.locator('#cards .warn').count()==2
        assert post('Probe3',18)==200
        assert post('Room',35)==200
        page.reload()
        page.wait_for_selector('#cards article')
        assert '35.0' in page.inner_text('#cards')
        assert 'Opened door' not in page.inner_text('#events')
        page.click('#add')
        page.fill('#note','Storage only')
        page.fill('#key','a'*32)
        page.click('#save')
        page.wait_for_selector('#events li:text("Storage only")')
        page.click('#sensors')
        page.click('[data-node="Room"]')
        page.select_option('#destination','1')
        page.click('#submit')
        page.wait_for_selector('#workflow',state='hidden')
        page.click('#settings')
        page.click('#rename')
        page.fill('#name','Dry cabinet')
        page.click('#submit')
        page.wait_for_selector('#tabs button:text("Dry cabinet")')
        page.click('#sensors')
        expect(page.locator('#cards article')).to_have_count(1)
        assert 'Probe3' in page.inner_text('#cards')
        page.click('[data-project="1"]')
        page.wait_for_selector('#events li:text("Opened door")')
        assert 'Storage only' not in page.inner_text('#events')
        rows=urlopen(url+'/log.csv?project=2').readlines()
        assert len(rows)==3
        assert len(urlopen(url+'/log.csv?project=1').readlines())>300
        page.set_viewport_size(dict(width=320,height=800))
        page.click('#sensors')
        assert page.evaluate('document.body.scrollWidth<=innerWidth')
        page.click('#newTab')
        page.fill('#name','A'*36)
        page.click('#submit')
        assert page.evaluate('document.querySelector("#workflow").scrollWidth<=document.querySelector("#workflow").clientWidth')
        assert not errors,errors
        browser.close()
# A simulated board answers only the application protocol on loopback.
def check_device_search():
    import socket
    from unittest.mock import patch
    from contextlib import closing
    def request(route,body,key='a'*32):
        try:
            with urlopen(Request(url+route,json.dumps(body).encode(),{'X-Key':key})) as res:
                return res.status,json.load(res)
        except HTTPError as e:
            return e.code,None
    frame=dict(id='TestNode',board='00ABCDEF',serial='00000000',signal=-70,ok=False)
    assert request('/sample',frame)[0]==200
    live=json.load(urlopen(url+'/live'))
    assert 'TestNode' not in live['nodes'] and live['boards'][0]['ok'] is False
    assert request('/discover',{},'bad')[0]==403
    with closing(socket.socket(socket.AF_INET,socket.SOCK_DGRAM)) as board:
        board.bind(('127.0.0.1',0))
        board.settimeout(6)
        def respond():
            prefix,addr=board.recvfrom(256)
            board.sendto(b'TURTLELOG/2 wrong Nearby 00123456 1234ABCD 1 -60',addr)
            board.sendto(prefix+b' Nearby 00123456 1234ABCD 1 -60',addr)
        thread=threading.Thread(target=respond,daemon=True)
        thread.start()
        send=socket.socket.sendto
        def local(sock,payload,address):
            if address==('255.255.255.255',8788):
                address=board.getsockname()
            return send(sock,payload,address)
        with patch.object(socket.socket,'sendto',local):
            code,result=request('/discover',{})
        assert code==200 and len(result['devices'])==2
        assert any(d['name']=='Nearby' and d['serial']=='1234ABCD' for d in result['devices'])
    assert request('/sample',dict(frame,t=20,h=30,ok=True))[0]==200
    assert request('/sample',dict(frame,t=21,h=31,board='00ABCDAA',ok=True))[0]==409
    assert request('/projects',dict(action='create',name='Other',revision=-1))[0]==409
check_device_search()

http.shutdown()
print('Passed')
