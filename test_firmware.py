"""Real browser downloads, packet checks and relay smoke tests. Uses only fake Wi-Fi details."""
import base64,gzip,json,os,struct,threading,tempfile,zlib
from pathlib import Path
from urllib.request import urlopen
from playwright.sync_api import sync_playwright
import pico_bridge
from build_images import TARGETS
tmp=tempfile.TemporaryDirectory()
os.environ.update(SENSOR_KEY='f'*48,DB=tmp.name+'/check.db')
import server
srv=server.ThreadingHTTPServer(('127.0.0.1',0),server.API)
url='http://127.0.0.1:%d'%srv.server_port
threading.Thread(target=srv.serve_forever,daemon=True).start()

def check(binary,id,sensor,usb):
    img=json.loads((Path('firmware')/(id+'.json')).read_text())
    src=gzip.decompress(base64.b64decode(img['data']))
    if id.startswith('pico'):
        family=0xe48bff59 if '2' in id else 0xe48bff56
        assert len(binary)==len(src)+1024
        pages=[]
        for i in range(0,len(binary),512):
            block=binary[i:i+512]
            magic,m2,flags,addr,size,n,total,fam=struct.unpack_from('<8I',block)
            assert magic==0x0a324655 and m2==0x9e5d5157 and size==256 and block[-4:]==bytes.fromhex('306fb10a')
            if fam!=family:
                assert fam==0xe48bff57 and block==src[i:i+512]
                continue
            assert n==len(pages)
            pages.append(addr)
            if i<len(src):
                assert block[:24]+block[28:]==src[i:i+24]+src[i+28:i+512]
        assert len(pages)==total and pages[-2:]==[0x101e0000,0x101e0100]
        cfg=binary[-992:-736]+binary[-480:-224]
    else:
        offset=0xff000 if id=='esp8266' else 0x190000
        assert binary[:len(src)]==src and len(binary)==offset+4096
        cfg=binary[offset:offset+512]
    assert len(cfg)==512
    assert cfg[:8]==b'TABBY22\x00' and zlib.crc32(cfg[:508])==int.from_bytes(cfg[508:],'little')
    def field(i):return cfg[i:].split(b'\0')[0].decode()
    assert cfg[426]==2
    assert field(8)=='Upper-Tray' and field(415)==sensor
    assert list(cfg[423:426])==([21,22,68] if id=='esp32' else [4,5,68])
    if usb: assert not any(cfg[41:415])
    else:
        assert field(41)=='Desk WiFi' and field(74)=='sample-pass'
        assert field(138)=='http://192.168.1.50:8787/sample' and field(318)=='f'*48
    if os.getenv('TEST_EXPORT'):
        (Path(os.environ['TEST_EXPORT'])/(id+('.uf2' if id.startswith('pico') else '.bin'))).write_bytes(binary)

with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=os.getenv('CHROME'),args=['--no-sandbox'])
    page=browser.new_page()
    page.set_default_timeout(8000)
    errors=[];requests=[]
    page.on('pageerror',lambda e:errors.append(e))
    page.on('request',lambda req:requests.append((req.url,req.post_data)))
    page.goto(os.getenv('TEST_BUILDER_URL',url))
    if page.locator('#builder').is_hidden():page.click('#firmwareTab')
    page.wait_for_selector('#fwForm')
    for width in (320,375,768,1320):
        page.set_viewport_size({'width':width,'height':900})
        assert page.evaluate('document.body.scrollWidth<=innerWidth'),width
        if os.getenv('TEST_EXPORT'):
            page.screenshot(path=os.environ['TEST_EXPORT']+'/builder'+str(width)+'.png',full_page=True)
    def local_file(board):
        if page.locator('#localImage').is_visible():
            page.locator('#templateFile').set_input_files('firmware/'+board+'.json')
    local_file('esp8266')
    page.fill('#fwName','Upper-Tray')
    page.fill('#fwSSID','Desk WiFi')
    page.fill('#fwPassword','sample-pass')
    page.fill('#fwURL','http://localhost:8787')
    page.fill('#fwKey','f'*48)
    page.click('#fwBuild')
    assert 'LAN' in page.inner_text('#fwStatus')
    page.fill('#fwURL','http://192.168.1.50:8787')
    for id in TARGETS:
        page.select_option('#fwBoard',id)
        local_file(id)
        usb=id in ('pico','pico2')
        assert page.locator('#wifiFields').is_hidden()==usb
        for sensor in ('SHT41','SHT45'):
            page.select_option('#fwSensor',sensor)
            with page.expect_download() as item:
                page.click('#fwBuild')
                page.wait_for_function("document.getElementById('fwBuild').disabled===false")
                assert page.inner_text('#fwStatus').startswith('Built'),page.inner_text('#fwStatus')
            download=item.value
            assert id in download.suggested_filename and sensor in download.suggested_filename
            check(download.path().read_bytes(),id,sensor,usb)
        print('Verified both sensor builds:',id,flush=True)
    page.select_option('#fwBoard','esp32')
    local_file('esp32')
    page.check('#fwMux')
    page.click('#fwBuild')
    assert 'at least one' in page.inner_text('#fwStatus')
    page.click('#muxPreset')
    for width in (320,375,768,1320):
        page.set_viewport_size({'width':width,'height':900})
        assert page.evaluate('document.body.scrollWidth<=innerWidth'),width
    page.fill('#muxName1','Fridge-Upper')
    page.click('#fwBuild')
    assert 'unique' in page.inner_text('#fwStatus')
    page.click('#muxPreset')
    with page.expect_download() as item:page.click('#fwBuild')
    assert 'TCA9548A' in item.value.suggested_filename
    raw=item.value.path().read_bytes()
    assert b'TABBYM1' in raw[:0x190000]
    cfg=raw[0x190000:0x190000+788]
    assert cfg[:8]==b'TABBYM1\0' and list(cfg[423:428])==[21,22,68,10,112]
    assert zlib.crc32(cfg[:508])==int.from_bytes(cfg[508:512],'little')
    assert zlib.crc32(cfg[512:784])==int.from_bytes(cfg[784:],'little')
    for i,model in enumerate([41,45,41,45,41,41,0,0]):
        off=512+i*34
        assert cfg[off]==model
        assert cfg[off+1:off+34].split(b'\0')[0].decode()==page.input_value('#muxName'+str(i))
    if os.getenv('TEST_EXPORT'):(Path(os.environ['TEST_EXPORT'])/'mux.profile').write_bytes(cfg)
    page.select_option('#muxAddr','119')
    assert page.is_hidden('#fwAgain')
    page.select_option('#muxModel0','0')
    page.select_option('#muxModel7','45')
    page.fill('#muxName7','Last-Port')
    with page.expect_download() as item:page.click('#fwBuild')
    cfg=item.value.path().read_bytes()[0x190000:]
    assert cfg[427]==119 and cfg[512]==0 and cfg[750:761]==bytes([45])+b'Last-Port\0'
    page.select_option('#fwBoard','esp32c61')
    assert page.is_hidden('#muxSettings') and not page.is_checked('#fwMux')
    local_file('esp32c61')
    print('Verified mixed six-probe and sparse TCA9548A downloads',flush=True)
    assert not any(body or 'sample-pass' in dest or 'Desk%20WiFi' in dest for dest,body in requests)
    if page.url.startswith('file:'):assert all(dest.startswith('file:') for dest,_ in requests)
    else:
        page.route('**/firmware/esp32c61.json',lambda r:r.fulfill(json={**json.loads(Path('firmware/esp32c61.json').read_text()),'crc':0}))
        page.click('#fwBuild')
        page.wait_for_function("document.getElementById('fwBuild').disabled===false")
        assert 'verification failed' in page.inner_text('#fwStatus')
        assert page.locator('#fwAgain').is_hidden()
    page.click('#fwBack')
    assert page.locator('#fwPassword').input_value()==''
    assert page.locator('#fwKey').input_value()==''
    if not page.url.startswith('file:'):
        # Rebuilding from a channel must not silently replace its siblings with a direct profile.
        from urllib.request import Request
        channels=[dict(id='Wine'+str(i),board='ABCDEF12-'+str(i),serial='1234567'+str(i),
                       boot='0123456789ABCDEF',sensor=model,ok=True,t=20,h=15,seq=1,interval=10,signal=-51)
                  for i,model in [(0,'SHT41'),(7,'SHT45')]]
        with urlopen(Request(url+'/sample',json.dumps(dict(channels=channels)).encode(),{'X-Key':'f'*48})) as response:
            assert json.load(response)=={'accepted':129}
        page.click('#sensors')
        page.click('[data-more="Wine7"]')
        assert 'TCA9548A channel' in page.inner_text('#manageGrid')
        page.click('[data-build="Wine7"]')
        assert page.is_checked('#fwMux') and page.is_visible('#muxAddressHint')
        assert page.input_value('#muxModel0')=='41' and page.input_value('#muxModel7')=='45'
        assert page.input_value('#muxName0')=='Wine0' and page.input_value('#fwInterval')=='10'
        page.select_option('#muxAddr','112')
        assert page.is_hidden('#muxAddressHint')
    assert not errors,errors
    browser.close()

sample=dict(id='PicoDesk',board='ABC00123',serial='ABC00234',sensor='SHT45',ok=True,t=22.2,h=33.3)
pico_bridge.forward(json.dumps(sample),url+'/sample','f'*48)
pico_bridge.forward(json.dumps(dict(sample,ok=False)),url+'/sample','f'*48)
assert json.load(urlopen(url+'/live'))['nodes']['PicoDesk'][1:3]==[22.2,33.3]
pico=next(b for b in json.load(urlopen(url+'/live'))['boards'] if b['name']=='PicoDesk')
assert not pico['ok'] and pico['sensor']=='SHT45'
srv.shutdown()
print('Firmware downloads and Pico bridge passed')
