"""Forward one non-wireless Pico via USB. Run one copy for each serial port."""
import argparse
import getpass
import json
import os, sqlite3, threading, hashlib, secrets, http.client
from pathlib import Path
import re
import time
import urllib.error
import urllib.request

def parse(line):
    sample = json.loads(line)
    if not isinstance(sample, dict) or not isinstance(sample.get('id'),str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,31}',sample['id']):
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

def queued(raw):
    # A damaged row can be valid JSON. Check before merging it into a good batch.
    item=json.loads(raw)
    if not isinstance(item,dict) or not all(k in item for k in ('id','serial','boot','board','sensor','ok','seq')):
        raise ValueError('Incomplete queued frame')
    if type(item['seq']) is not int or type(item['ok']) is not bool:
        raise ValueError('Invalid queued frame')
    if item['ok'] and not all(k in item for k in ('t','h')):
        raise ValueError('Incomplete queued reading')
    json.dumps(item,allow_nan=False)
    return item

def deliver(db,endpoint,key,prioritize=True):
    # Give a new USB reading a path past the backlog, even after a long outage.
    # Alternate with oldest-first service to avoid starving a previous boot.
    now=time.time()
    first=db.execute('select id,ts,body from spool order by id limit 7').fetchall()
    if not first: return False
    latest=db.execute('select id,ts,body from spool order by id desc limit 1').fetchone()
    if not latest: return False
    index,at,raw=latest if prioritize and now-latest[1]<12 else first[0]
    try:
        item=queued(raw)
        item['age_ms']=max(0,round(1000*(now-at)))
    except (ValueError,TypeError,OverflowError,RecursionError):
        # Remove only the damaged entry. Left in place it would block every newer reading.
        print('Skipping an unreadable queued frame',flush=True)
        with db: db.execute('delete from spool where id=?',(index,))
        return True
    item['queued']=db.execute('select count(*)-1 from spool').fetchone()[0]
    ids=[index]
    history=[]
    for old_id,old_time,old_raw in first[:6]:
        if old_id>=index: break
        try:
            old=queued(old_raw)
            elapsed=round((at-old_time)*1000)
        except (ValueError,TypeError,OverflowError,RecursionError):
            break
        if any(old.get(k)!=item.get(k) for k in ('boot','board','id','sensor')): break
        if not (type(old['seq']) is int and type(item['seq']) is int and old['seq']<item['seq']): break
        if not 0<elapsed<=604800000 or now-old_time>604800: break
        history.append([old['seq'],elapsed,old.get('t',0),old.get('h',0),old['serial'],old['ok']])
        ids.append(old_id)
    if history: item['history']=history
    if item['age_ms']>604800000:
        print('Expired USB frame older than 7 days',flush=True)
        ids=[index]
    else:
        try: upload(item,endpoint,key)
        except urllib.error.HTTPError as exc:
            if exc.code!=400: raise
            # Isolate a bad record. Never discard an entire rejected batch.
            ids=[index]
            if history:
                del item['history']
                try: upload(item,endpoint,key)
                except urllib.error.HTTPError as single:
                    if single.code!=400: raise
                    print('Invalid USB frame rejected by collector',flush=True)
            else: print('Invalid USB frame rejected by collector',flush=True)
    with db: db.executemany('delete from spool where id=?',[(i,) for i in ids])
    return True

def relay(path,endpoint,key,ready):
    db=sqlite3.connect(path,timeout=10)
    prioritize=True
    while True:
        try:
            if deliver(db,endpoint,key,prioritize):
                prioritize=not prioritize
            else:
                prioritize=True
                ready.wait(1)
                ready.clear()
        except (OSError,sqlite3.Error,http.client.HTTPException) as exc:
            prioritize=True
            hint=' Check SENSOR_KEY, then restart this bridge.' if getattr(exc,'code',0)==403 else ''
            print('Retaining queued USB frames:',exc,hint,flush=True)
            time.sleep(2)
        except (ValueError,KeyError,TypeError) as exc:
            # This thread must survive. If it ended, readings would queue up unseen.
            prioritize=not prioritize
            print('Unexpected problem while forwarding:',repr(exc),flush=True)
            time.sleep(2)

def main():
    import serial
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('port',help='COM5 or /dev/ttyACM0')
    parser.add_argument('server',help='Example http://192.168.1.50:8787')
    args=parser.parse_args()
    if not re.fullmatch(r'https?://[A-Za-z0-9.-]+(:[0-9]+)?/?',args.server):
        parser.error('Provide only the server base URL, including http:// or https://')
    key=(os.environ.get('SENSOR_KEY') or getpass.getpass('Desert Tabby sensor key: ')).strip()
    if not re.fullmatch('[!-~]{16,96}',key):
        parser.error('The sensor key must be 16 to 96 printable characters. Copy SENSOR_KEY from sensor.env.')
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
                    except sqlite3.Error as exc:
                        print('Could not queue this frame. Check free disk space:',exc,flush=True)
        except serial.SerialException as exc:
            print('Waiting for USB:',exc,flush=True)
            time.sleep(3)

if __name__=='__main__':
    main()
