"""Clock-controlled continuity checks. FULL_DAY=1 also ingests four simulated boards for a day."""
import os, tempfile, sqlite3, json, time, threading
from contextlib import closing
from urllib.request import Request,urlopen

tmp=tempfile.TemporaryDirectory()
key='a'*32
os.environ.update(SENSOR_KEY='s'*32,ADMIN_KEY=key,DB=tmp.name+'/field.db')
import server, fieldcheck, storage, lab
base=1760000000
with closing(sqlite3.connect(server.DB)) as db,db:
    def sample(seq,ts,h=18,**extra):
        payload=dict(id='Box',board='00112233',serial='FE810000',boot='0123456700000000',
                     t=21,h=h,signal=-50,interval=2,seq=seq)
        assert storage.receive(db,dict(payload,**extra),'127.0.0.1',base+ts)==200
    sample(1,-1)
    data=dict(op='checkStart',project=1,duration=900,sensors={'Box':2})
    cid=lab.control(db,data,base)['cid']
    for invalid in (dict(op='archive',hide=True,kind='sensor',sensor='Box'),data):
        try: lab.control(db,invalid,base+1)
        except lab.Conflict: pass
        else: raise AssertionError('active check was not protected')
    clock=server.now
    server.now=lambda:base+1
    try: server.change(db,dict(action="create",sensors=["Box"],name="Wine",revision=1))
    except lab.Conflict as exc: assert "sensor check" in str(exc)
    else: raise AssertionError("active check was not protected")
    server.now=clock
    sample(2,0)
    sample(3,2,ok=False)
    sample(5,6)
    sample(5,6)
    sample(7,10)
    sample(8,12,history=[[6,4000,21,22,'FE810000',True]])
    sample(1,14,boot='1123456700000000')
    sample(2,16,boot='1123456700000000',serial='FF112233')
    r=fieldcheck.report(db,1,cid,base+20)['sensors'][0]
    assert (r['valid'],r['faults'],r['missing'],r['delayed'],r['restarts'])==(7,1,1,1,1),r
    assert r['longest']==6 and 'Probe changed' in r['issues']
    assert fieldcheck.report(db,2,cid,base+20) is None
    lab.control(db,dict(op='checkStop',cid=cid),base+21)
    assert not fieldcheck.active(db,base+22)
    sample(3,21,boot='1123456700000000')
    db.commit()
with closing(sqlite3.connect(server.DB)) as db,db:
    stopped=fieldcheck.report(db,1,cid,base+9000)
    assert stopped['status']=='Stopped early' and stopped['sensors'][0]['valid']==7
    other=lab.control(db,data,base+22)['cid']
    blank=fieldcheck.report(db,1,other,base+922)
    assert blank['status']=='Complete'
    assert blank['sensors'][0]['longest']==900 and blank['sensors'][0]['valid']==0
    assert not fieldcheck.active(db,base+922)
    print('Check lifecycle, recovery, gaps, faults, restart, probe change, silence and boundaries passed')
    if os.getenv('FULL_DAY'):
        spec={f'Trial{i}':2 for i in range(4)}
        for n in spec: db.execute('insert into owners values(?,1)',(n,))
        start=base+1000
        c=fieldcheck.start(db,1,spec,86400,start)
        before=time.monotonic()
        for seq in range(1,43201):
            for i,n in enumerate(spec):
                frame=dict(id=n,signal=-48,board='%08X'%(i+10),serial='%08X'%(i+30),sensor='SHT41',
                           ok=True,t=21+i,h=19+i,interval=2,seq=seq,boot='000A111122223333')
                assert storage.receive(db,frame,'127.0.0.1',start+seq*2-2+i*.25)==200
            if seq%3600==0: db.commit()
        print('Simulated day ingested in',round(time.monotonic()-before,2),'seconds')
        before=time.monotonic()
        report=fieldcheck.report(db,1,c,start+86400)
        print('Report seconds',round(time.monotonic()-before,3))
        assert len(report['sensors'])==4 and report['status']=='Complete'
        for result in report['sensors']:
            assert result['expected']==result['valid']==43200 and not result['issues'],result
        print('172,800 / 172,800 synthetic readings accounted for')

if os.getenv('BROWSER_TEST'):
    from playwright.sync_api import sync_playwright
    srv=server.ThreadingHTTPServer(('127.0.0.1',0),server.API)
    threading.Thread(target=srv.serve_forever,daemon=True).start()
    url='http://127.0.0.1:%d'%srv.server_port
    def upload(seq):
        payload=dict(id='Box',signal=-41,board='00112233',serial='FE810000',boot='DEAF010101010101',seq=seq,
                     t=21,h=17,sensor='SHT45',interval=2)
        with urlopen(Request(url+'/sample',json.dumps(payload).encode(),{'X-Key':'s'*32})) as r:
            assert r.status==200
    upload(1)
    with sync_playwright() as pw:
        b=pw.chromium.launch(executable_path=os.getenv('CHROME'),args=['--no-sandbox'])
        page=b.new_page(viewport={'width':360,'height':770})
        page.set_default_timeout(7000)
        errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto(url)
        page.click('#check')
        page.click('#startCheck')
        page.select_option('#duration','86400')
        assert page.input_value('#period0')=='2'
        assert '43,200' in page.inner_text('#nominal') or os.getenv('FULL_DAY')
        page.fill('#workKey',key)
        page.click('#submit')
        page.wait_for_selector('#stopCheck')
        upload(2)
        upload(4)
        page.reload()
        page.click('#check')
        page.wait_for_selector('.checkIssue')
        assert 'Sequence gaps' in page.inner_text('#fields')
        assert page.evaluate('document.querySelector("#workflow").scrollWidth<=document.querySelector("#workflow").clientWidth')
        if os.getenv('CHECK_SHOT'): page.screenshot(path=os.environ['CHECK_SHOT'])
        with page.expect_download() as data:
            page.click('#exportCheck')
        assert 'Sequence gaps' in data.value.path().read_text()
        page.click('#stopCheck')
        page.fill('#workKey',key)
        page.click('#submit')
        page.wait_for_selector('#startCheck')
        assert 'Stopped early' in page.inner_text('#fields')
        page.select_option('#checkHistory',str(other))
        page.wait_for_selector('.checkHero:has-text("Complete")')
        assert 'No valid samples' in page.inner_text('#fields')
        assert not errors,errors
        b.close()
    srv.shutdown()
    print('New check, reload, mobile summary, CSV, early stop and previous history passed')
