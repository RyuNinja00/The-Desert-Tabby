"""Rebuild neutral templates. No network names or private settings are read."""
import argparse, base64, gzip, json, subprocess, shutil, struct, tempfile, zlib
from pathlib import Path
ROOT=Path(__file__).resolve().parent
ARDUINO={
    'esp8266':'esp8266:esp8266:d1_mini',
    **{n:'esp32:esp32:'+n for n in ['esp32','esp32c3','esp32c5','esp32c6']},
    **{n:'rp2040:rp2040:rpi'+n for n in ['pico','picow','pico2','pico2w']}}
MUX_TARGETS=('esp32','picow')
NATIVE=['esp32c2','esp32c2_26','esp32c61']
TARGETS=list(ARDUINO)+NATIVE

def compile_target(name,d):
    d.mkdir(parents=True,exist_ok=True)
    if name in ARDUINO:
        sketch=d/'TurtleNode'
        sketch.mkdir()
        shutil.copy(ROOT/'TurtleNode/TurtleNode.ino',sketch)
        shutil.copy(ROOT/'TurtleNode/telemetry.h',sketch)
        (sketch/'settings.h').write_text('#define TABBY_BUILDER 1\n')
        if name.startswith('esp32'):
            shutil.copy(ROOT/'partitions.csv',sketch)
            # The ESP32 Windows export hook copies partitions.csv here even with --output-dir.
            (sketch/'build'/ARDUINO[name].replace(':','.')).mkdir(parents=True)
        subprocess.run(['arduino-cli','compile','-j','3','--fqbn',ARDUINO[name],
                        '--output-dir',str(d/'out'),str(sketch)],check=True)
    else:
        target=name.split('_')[0]
        defaults='sdkconfig.defaults'+(';sdkconfig.26' if name.endswith('_26') else '')
        subprocess.run(['idf.py','-B',str(d),'-DIDF_TARGET='+target,
                        '-DSDKCONFIG='+str(d/'sdkconfig'),'-DSDKCONFIG_DEFAULTS='+defaults,
                        'build'],cwd=ROOT/'idf_node',check=True)

def template(name,d):
    if name in NATIVE:
        image=bytearray([255])*0x190000
        for line in (d/'flash_args').read_text().splitlines():
            if line.startswith('0x'):
                addr,part=line.split()
                raw=(d/part).read_bytes()
                off=int(addr,16)
                if off+len(raw)>len(image):raise ValueError('Partition overflow')
                image[off:off+len(raw)]=raw
        raw=bytes(image)
    else:
        ext='uf2' if name.startswith('pico') else 'bin' if name=='esp8266' else 'merged.bin'
        raw=(d/'out'/('TurtleNode.ino.'+ext)).read_bytes()
    if name.startswith('esp32'):
        boot={'esp32':0x1000,'esp32c5':0x2000}.get(name,0)
        if raw[boot]!=233 or raw[0x10000]!=233 or raw[0x8060:0x8071]!=bytes.fromhex('aa50014000001900001000007461626279'):
            raise ValueError('Wrong bootloader, app or tabby partition')
        if raw[0x190000:].strip(b'\xff'):raise ValueError('Flash layout exceeds config offset')
        raw=raw[:0x190000]
    elif name=='esp8266':
        if raw[0]!=233 or len(raw)>0xff000:raise ValueError('Unexpected ESP8266 size')
    else:
        for offset in range(0,len(raw),512):
            first,second,flags,addr,size,num,total,family=struct.unpack_from('<8I',raw,offset)
            if first!=0x0A324655 or second!=0x9E5D5157 or (family!=0xe48bff57 and addr+size>0x101e0000):
                raise ValueError('Unexpected UF2 layout')
    if b'TABBY22' not in raw and not name.startswith('pico'):
        raise ValueError('Missing profile reader')
    if name in MUX_TARGETS:
        payload=raw
        if name=='picow':
            payload=b''.join(raw[i+32:i+288] for i in range(0,len(raw),512))
        if b'TABBYA1' not in payload:raise ValueError('Missing TCA9548A profile reader')
    return {**({'mux':2} if name in MUX_TARGETS else {}),'version':'2.6','id':name,'length':len(raw),'crc':zlib.crc32(raw),'data':base64.b64encode(gzip.compress(raw,mtime=0)).decode()}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--from-builds',type=Path,help='Use existing per-target compiler output')
    parser.add_argument('--target',choices=TARGETS)
    args=parser.parse_args()
    folder=ROOT/'firmware'
    folder.mkdir(exist_ok=True)
    for name in [args.target] if args.target else TARGETS:
        with tempfile.TemporaryDirectory() as tmp:
            d=(args.from_builds if args.from_builds else Path(tmp))/name
            if not args.from_builds:compile_target(name,d)
            img=template(name,d)
            (folder/(name+'.json')).write_text(json.dumps(img,separators=(',',':'))+'\n',newline='\n')
            print(name,img['length'])

if __name__=='__main__':main()
