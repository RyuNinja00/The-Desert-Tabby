"""Linux pseudo-terminal test of the packaged USB bridge. Requires pyserial."""
import json, os, pty, sqlite3, subprocess, sys, tempfile, threading, time
from contextlib import closing
from pathlib import Path
from urllib.request import urlopen
import termios

tmp=tempfile.TemporaryDirectory()
home=Path(tmp.name)
os.environ.update(SENSOR_KEY='z'*32,DB=str(home/'readings.db'))
import server

outage=True
accepted=[]
class TestAPI(server.API):
    def do_POST(self):
        if outage: return self.send_error(503)
        super().do_POST()
    def log_request(self,code='-',size='-'):
        if self.path=='/sample' and code==200:
            with closing(sqlite3.connect(server.DB)) as db:
                accepted.append(db.execute('select max(seq) from samples').fetchone()[0])

srv=server.ThreadingHTTPServer(('127.0.0.1',0),TestAPI)
threading.Thread(target=srv.serve_forever,daemon=True).start()
url='http://127.0.0.1:%d'%srv.server_port
master,slave=pty.openpty()
def wait(cond):
    until=time.monotonic()+12
    while time.monotonic()<until:
        if cond(): return
        time.sleep(.03)
    raise AssertionError('Timed out waiting for '+str(cond))
def run():
    return subprocess.Popen([sys.executable,'-u','pico_bridge.py',os.ttyname(slave),url],
                            env=dict(os.environ,HOME=str(home)))
def send(i):
    frame=dict(id='Pico',board='01234567',serial='FACE0000',sensor='SHT41',ok=i!=5,t=22,h=20+i,
               fw='2.6',interval=2,boot='A000000000000000',up=i*2,seq=i,queued=0,dropped=0)
    os.write(master,(json.dumps(frame)+'\n').encode())
    time.sleep(.02)
def count(path,table):
    with closing(sqlite3.connect(path)) as db:
        return db.execute('select count(*) from '+table).fetchone()[0]
proc=run()
try:
    wait(lambda:not termios.tcgetattr(slave)[3]&termios.ICANON)
    os.write(master,b'Waiting for profile\n')
    for i in range(1,16): send(i)
    queue=next((home/'.desert-tabby').glob('*.db'))
    wait(lambda:count(queue,'spool')==15)
    proc.terminate()
    proc.wait()
    assert count(server.DB,'samples')==0
    outage=False
    proc=run()
    wait(lambda:count(queue,'spool')==0)
    assert accepted[0]==15,accepted
    send(16)
    wait(lambda:count(server.DB,'samples')==15)
    assert count(server.DB,'faults')==1
    live=json.load(urlopen(url+'/live'))
    assert live['nodes']['Pico'][2]==36 and live['boards'][0]['ok']
    print('Virtual Pico serial → outage → process restart → newest first → all 16 frames recovered')
finally:
    proc.terminate()
    proc.wait()
    os.close(master)
    os.close(slave)
    srv.shutdown()
