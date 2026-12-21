"""Forward one non-wireless Pico via USB. Run one copy for each serial port."""
import argparse
import getpass
import json
import os, sqlite3, threading, hashlib, secrets
from pathlib import Path
import re
import time
import urllib.error
import urllib.request

def parse(line):
    sample = json.loads(line)
    if not isinstance(sample, dict) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,31}', str(sample.get('id',''))):
        raise ValueError('Unexpected node name')
    # Do not allow a serial device to choose the URL, key or request type.
    payload = {k:sample[k] for k in ('id','board','serial','sensor','ok')}
    payload['signal'] = 0
    if payload['ok']:
        payload.update(t=sample['t'], h=sample['h'])
    if 'boot' in sample:
        for field in ('boot','seq','fw','interval','queued','dropped','up'):
            payload[field]=sample[field]
    return payload

def forward(line,endpoint,key):
    upload(parse(line),endpoint,key)

def upload(payload,endpoint,key):
    req = urllib.request.Request(endpoint,json.dumps(payload,allow_nan=False).encode(),
        {'Content-Type':'application/json','X-Key':key})
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args):
            return None
    with urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect).open(req,timeout=5) as reply:
        print(payload['id'],reply.status,'reading' if payload['ok'] else 'check wiring',flush=True)

def enqueue(db,line):
    sample=parse(line)
    if 'boot' not in sample:
        sample.update(boot=secrets.token_hex(8).upper(),seq=1,fw='2.2')
    with db:
        db.execute('insert into spool(ts,body) values(?,?)',(time.time(),json.dumps(sample,allow_nan=False)))
        dropped=db.execute('delete from spool where id<=(select max(id)-3600 from spool)').rowcount
    if dropped: print('Queue full. Dropped oldest frame.',flush=True)

def deliver(db,endpoint,key):
    row=db.execute('select id,ts,body from spool order by id limit 1').fetchone()
    if not row: return False
    index,at,raw=row
    item=json.loads(raw)
    item['age_ms']=max(0,round(1000*(time.time()-at)))
    item['queued']=db.execute('select count(*)-1 from spool').fetchone()[0]
    if item['age_ms']>604800000:
        print('Expired USB frame older than 7 days',flush=True)
    else:
        try: upload(item,endpoint,key)
        except urllib.error.HTTPError as exc:
            if exc.code!=400: raise
            print('Invalid frame rejected by collector',flush=True)
    with db: db.execute('delete from spool where id=?',(index,))
    return True

def relay(path,endpoint,key,ready):
    db=sqlite3.connect(path,timeout=10)
    while True:
        try:
            if not deliver(db,endpoint,key):
                ready.wait(1)
                ready.clear()
        except (OSError,sqlite3.Error) as exc:
            print('Retaining queued USB frames:',exc,flush=True)
            time.sleep(2)

def main():
    import serial
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('port',help='COM5 or /dev/ttyACM0')
    parser.add_argument('server',help='Example http://192.168.1.50:8787')
    args=parser.parse_args()
    if not re.fullmatch(r'https?://[A-Za-z0-9.-]+(:[0-9]+)?/?',args.server):
        parser.error('Provide only the server base URL, including http:// or https://')
    key=os.environ.get('SENSOR_KEY') or getpass.getpass('Desert Tabby sensor key: ')
    endpoint=args.server.rstrip('/')+'/sample'
    folder=Path.home()/'.desert-tabby'
    folder.mkdir(mode=0o700,exist_ok=True)
    path=folder/(hashlib.sha256((args.port+' '+endpoint).encode()).hexdigest()[:16]+'.db')
    db=sqlite3.connect(path,timeout=10)
    db.execute('pragma journal_mode=wal')
    db.execute('create table if not exists spool(id integer primary key,ts real,body text)')
    ready=threading.Event()
    threading.Thread(target=relay,args=(path,endpoint,key,ready),daemon=True).start()
    while True:
        try:
            with serial.Serial(args.port,115200,timeout=2) as port:
                while True:
                    line=port.read_until(size=512)
                    if not line.strip():
                        continue
                    try:
                        enqueue(db,line)
                        ready.set()
                    except (KeyError,ValueError,TypeError):
                        print('Ignored incomplete serial frame',flush=True)
                    except (urllib.error.URLError,TimeoutError,OSError) as exc:
                        print('Upload failed:',exc,flush=True)
        except serial.SerialException as exc:
            print('Waiting for USB:',exc,flush=True)
            time.sleep(3)

if __name__=='__main__':
    main()
