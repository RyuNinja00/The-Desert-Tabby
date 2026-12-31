"""Live collector with synthetic scans. No devices or GitHub access required."""
from contextlib import closing
import json, os, sqlite3, tempfile, threading
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch

tmp=tempfile.TemporaryDirectory()
key='s'*48
admin='a'*48
os.environ.update(DB=str(Path(tmp.name)/'data.db'),SENSOR_KEY=key,ADMIN_KEY=admin,NOTIFY_URL='')
import server, updates

http=server.ThreadingHTTPServer(('127.0.0.1',0),server.API)
url='http://127.0.0.1:%d'%http.server_port
threading.Thread(target=http.serve_forever,daemon=True).start()

def api(path='/live',body=None,status=200,token=None):
    req=Request(url+path,None if body is None else json.dumps(body).encode(),
                {'X-Key':token or (key if path=='/sample' else admin)})
    try: response=urlopen(req,timeout=10)
    except HTTPError as e: response=e
    with response:
        result=json.load(response)
        assert response.status==status,(response.status,result)
        return result

def sweep(seq,places,boot='0000001122334455'):
    items=[]
    for i in range(8):
        sn=places.get(i,'00000000')
        items.append(dict(board=f'AABBCCDD-{i}',boot=boot,id='SHT-'+sn,serial=sn,seq=seq,history=[],
                          fw='2.9',signal=-50,interval=2,sensor='SHT4x',ok=i in places,t=21,h=38))
    return dict(mux=112,errors=0,channels=items)

a,b,c='A0000001','B0000002','C0000003'
sensor='SHT-'+a
assert api('/sample',sweep(1,{}))=={'accepted':255}
assert not api()['boards']
api('/sample',sweep(2,{0:a,1:b}))
def identify(name,project=1,model='SHT45',status=200,token=admin):
    return api('/projects',dict(action='identify',sensor=sensor,model=model,
               label=name,project=project,revision=api()['revision']),status,token)

identify('Bad',status=403,token=key)
identify('Bad',model='SHT40',status=400)
identify('Bad',project=True,status=400)
identify('SHT-'+b,status=422)
identify('  ',status=400)
identify('Upper Fridge')
api('/projects',dict(action='create',name='Wine fridge',revision=api()['revision']))
identify('Upper Fridge',2)
api('/control',dict(op='rule',project=2,sensor=sensor,timeout=35,rh=25))
api('/control',dict(op='profile',project=2,sensor=sensor,serial=a,dt=1,dh=-2,note='Bench'))
api('/sample',sweep(3,{7:a,0:c}))
api('/sample',sweep(3,{7:a,0:c}))
state=api()
assert state['owners'][sensor]==2 and state['profiles'][sensor]['serial']==a
assert state['labels'][sensor]=='Upper Fridge' and state['rules'][sensor]==[25,35]
assert any(r['sensor']==sensor and r['kind']=='High RH' for r in state['alerts'])
assert state['muxes']['AABBCCDD']['ports']==[c,None,None,None,None,None,None,a]
boards={entry['name']:entry for entry in state['boards']}
assert boards[sensor]['sensor']=='SHT45' and boards[sensor]['diag']['port']==7
assert boards['SHT-'+b]['missing'] and boards['SHT-'+c]['sensor']=='SHT4x'
assert 'SHT-'+c not in state['labels'] and 'SHT-'+c not in state['rules']
identify('Upper Fridge 2',2)
corrupt=sweep(4,{0:a,1:b,7:c})
corrupt['channels'][7]['t']=999
api('/sample',corrupt,400)
api('/sample',sweep(4,{1:a,4:a}),400)
assert state['muxes']['AABBCCDD']['controller']=='esp32'
mixed=sweep(4,{0:a,1:b})
mixed['channels'][7]['controller']='picow'
api('/sample',mixed,400)
for channel in mixed['channels']:channel['controller']='unsupported'
api('/sample',mixed,400)
assert api()['muxes']['AABBCCDD']['seq']==3
api('/sample',sweep(1,{3:a,6:c},'0000001122334456'))
with closing(sqlite3.connect(server.DB)) as db:
    assert db.execute('pragma user_version').fetchone()==(29,)
    assert list(db.execute('select project,serial from samples where id=? order by sid',(sensor,)))==[(1,a),(2,a),(2,a)]
    saved=server.snapshot(db)
    assert saved['labels'][sensor]=='Upper Fridge 2'
    assert saved['muxes']['AABBCCDD']['last']==[None,b,None,a,None,None,c,None]
    assert db.execute('select count(*) from alerts where sensor=? and closed is null',(sensor,)).fetchone()[0]==1
print('Serial identity, unplug, replacement, move, rename, permissions, rollback and reboot passed')

api('/update',{'action':'check'},403,key)
api('/update',{'action':'install','url':'invalid'},400)
if os.getenv('BROWSER_TEST'):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.getenv('CHROME'))
        page=browser.new_page(viewport={'width':1280,'height':900})
        page.set_default_timeout(7000)
        errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto(url+'/#sensors')
        page.wait_for_selector('[data-probe="'+sensor+'"]')
        assert page.locator('.ports > *').count()==8
        for w in (320,390,1280):
            page.set_viewport_size({'width':w,'height':900})
            assert page.evaluate('document.body.scrollWidth<=innerWidth'),w
        page.click('[data-probe="'+sensor+'"]')
        page.fill('#probeLabel','Top shelf & rear')
        page.select_option('#probeModel','SHT41')
        page.fill('#workKey',admin)
        page.click('#submit')
        page.wait_for_function("live.labels['SHT-A0000001']==='Top shelf & rear'")
        assert 'Top shelf & rear' in page.inner_text('#manageGrid')
        assert 'SHT41' in page.inner_text('#scanList')
        page.fill('#search','Top shelf')
        assert page.locator('#manageGrid article').count()==1
        page.fill('#search','')
        if os.getenv('TEST_EXPORT'):
            page.screenshot(path=str(Path(os.environ['TEST_EXPORT'])/'sensors29.png'))
        page.click('#settings')
        page.click('#software')
        result=dict(installed=server.VERSION,latest='2.10.1',available=True,supported=True,commit='a'*40)
        with patch.object(updates,'check',return_value=(result,{})):
            page.click('#submit')
            page.wait_for_function("document.querySelector('#submit').textContent==='Update to 2.10.1'")
            if os.getenv('TEST_EXPORT'):
                page.screenshot(path=str(Path(os.environ['TEST_EXPORT'])/'updates29.png'))
        # Confirm the browser submits exactly the displayed commit and reloads on a matching health reply.
        requests=[]
        def install(route):
            requests.append(route.request.post_data_json)
            route.fulfill(json=dict(version=result['latest'],commit=result['commit'],backup='snapshot.db'))
        page.route('**/update',install)
        page.route('**/health',lambda r:r.fulfill(json=dict(version=result['latest'],release=result['commit'])))
        with page.expect_navigation():
            page.click('#submit')
        assert requests==[dict(action='install',commit=result['commit'])]
        page.unroute('**/update')
        page.unroute('**/health')
        page.wait_for_selector('[data-probe="'+sensor+'"]')
        page.click('#settings')
        page.click('#software')
        page.fill('#workKey',admin)
        with patch.object(updates,'check',return_value=({**result,'available':False,'latest':server.VERSION},{})):
            page.click('#submit')
            page.wait_for_function("document.querySelector('#fields').textContent.includes('up to date')")
        assert not errors,errors
        browser.close()
    print('Probe map, model, display name, search, mobile width and update confirmations passed')
http.shutdown()
