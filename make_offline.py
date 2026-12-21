"""Build a standalone firmware page with embedded neutral templates and demo data."""
import html,json,re
from build_images import ROOT,TARGETS

def build():
    images={k:json.loads((ROOT/'firmware'/(k+'.json')).read_text()) for k in TARGETS}
    if any(v.get('version')!='2.6' or v['id']!=k for k,v in images.items()):
        raise ValueError('Rebuild mismatched firmware templates first')
    data=json.dumps(images,separators=(',',':')).replace('<',r'\u003c')
    notices=html.escape((ROOT/'THIRD_PARTY.txt').read_text(encoding='utf-8'))
    s=(ROOT/'index.html').read_text(encoding='utf-8')
    s=re.sub('^const demo=location.protocol.*','const demo=true',s,flags=re.M)
    s=re.sub("^ if\\(location.protocol.*insertAdjacentHTML.*",'',s,flags=re.M)
    s=s.replace('<script>','<script>window.TabbyImages='+data+';</script>\n<script>',1)
    s=s.replace('One board, one sensor, one ready-to-flash file.', 'Offline builder · Real firmware downloads · Dashboard readings are simulated.')
    s=s.replace('← Dashboard','← Demo dashboard')
    s=s.replace('</footer>','<details><summary>Third-party firmware notices</summary><pre style="white-space:pre-wrap;overflow-wrap:anywhere">'+notices+'</pre></details></footer>')
    s=s.replace('\npoll()\n</script>', '\npoll()\nshowBuilder()\n</script>')
    assert 'const demo=true' in s and 'showBuilder()\n</script>' in s
    return s

if __name__=='__main__':
    from pathlib import Path
    Path('The-Desert-Tabby-2.6.1-Firmware.html').write_text(build(),encoding='utf-8')
