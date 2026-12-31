"""Build a standalone firmware page with embedded neutral templates and demo data.

Also refreshes the USB bridge that index.html offers for download, so the two never drift apart.
"""
import base64,html,json,re
from build_images import ROOT,TARGETS,MUX_TARGETS

PAGE=ROOT/'index.html'
BRIDGE=re.compile(r'(id="bridgeDownload" href="data:text/plain;base64,)[^"]*')

WIRING=re.compile(r'(id="picoWiring" [^>]*?href="data:image/svg\+xml;base64,)[^"]*')

def sync_wiring():
    page=PAGE.read_text(encoding='utf-8')
    svg=base64.b64encode((ROOT/'Pico-W-wiring.svg').read_bytes()).decode()
    fresh,found=WIRING.subn(lambda m:m[1]+svg,page)
    if found!=1: raise ValueError('Pico wiring diagram link not found')
    if fresh!=page: PAGE.write_text(fresh,encoding='utf-8',newline='\n')

def swap(text,old,new):
    if text.count(old)!=1: raise ValueError(f'Expected exactly one {old!r} in index.html')
    return text.replace(old,new)

def sync_bridge():
    page=PAGE.read_text(encoding='utf-8')
    code=base64.b64encode((ROOT/'pico_bridge.py').read_bytes()).decode()
    fresh,found=BRIDGE.subn(lambda m:m[1]+code,page)
    if found!=1: raise ValueError('Bridge download link not found in index.html')
    if fresh!=page: PAGE.write_text(fresh,encoding='utf-8',newline='\n')
    return fresh!=page

def version():
    return re.search(r'The Desert Tabby ([0-9.]+) ·',PAGE.read_text(encoding='utf-8'))[1]

def build():
    images={k:json.loads((ROOT/'firmware'/(k+'.json')).read_text()) for k in TARGETS}
    if any(v.get('version')!='2.6' or v['id']!=k for k,v in images.items()):
        raise ValueError('Rebuild mismatched firmware templates first')
    if any(images[k].get('mux')!=2 for k in MUX_TARGETS):
        raise ValueError('Rebuild the auto-discovery ESP32 and Pico W templates first')
    data=json.dumps(images,separators=(',',':')).replace('<',r'\u003c')
    notices=html.escape((ROOT/'THIRD_PARTY.txt').read_text(encoding='utf-8'))
    s=PAGE.read_text(encoding='utf-8')
    s,found=re.subn('^const demo=location.protocol.*','const demo=true',s,flags=re.M)
    if found!=1: raise ValueError('Demo switch not found in index.html')
    s=re.sub("^ if\\(location.protocol.*insertAdjacentHTML.*",'',s,flags=re.M)
    s=swap(s,'<script>','<script>window.TabbyImages='+data+';</script>\n<script>')
    s=swap(s,'Build a file for one sensor or up to eight on an ESP32 DevKit V1 or Pico W.','Offline builder · Real firmware downloads · Dashboard readings are simulated.')
    s=swap(s,'← Dashboard','← Demo dashboard')
    s=swap(s,'</footer>','<details><summary>Third-party firmware notices</summary><pre style="white-space:pre-wrap;overflow-wrap:anywhere">'+notices+'</pre></details></footer>')
    return swap(s,'\npoll()\n</script>','\npoll()\nshowBuilder()\n</script>')

if __name__=='__main__':
    sync_wiring()
    if sync_bridge(): print('Refreshed the USB bridge inside index.html')
    target=ROOT/f'The-Desert-Tabby-{version()}-Firmware.html'
    target.write_text(build(),encoding='utf-8')
    print('Wrote',target.name)
