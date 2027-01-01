"""The Desert Tabby LAN collector. Serves the dashboard and firmware from its own folder."""
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
from pathlib import Path
import socket, threading, shutil, collections
import storage, lab, fieldcheck, notify, updates
import json, os, re, secrets, signal, sqlite3, sys, time

VERSION = '2.10.0'
ROOT = Path(__file__).resolve().parent
KEY = os.environ.get('SENSOR_KEY','').encode()
if len(KEY) < 16:
    raise ValueError('Set SENSOR_KEY to at least 16 characters')
ADMIN = os.environ['ADMIN_KEY'].encode() if 'ADMIN_KEY' in os.environ else KEY
if len(ADMIN)<16: raise ValueError('Set ADMIN_KEY to at least 16 characters')
DB = os.environ.get('DB', 'readings.db')
HTML = (ROOT/'index.html').read_bytes()
with closing(sqlite3.connect(DB)) as db:
    db.executescript("""
    pragma journal_mode=WAL;
    create table if not exists samples(id text,ts integer,t real,h real,ah real,signal integer,
      primary key(id,ts)) without rowid;
    create table if not exists events(id integer primary key,ts integer, note text);
    create index if not exists events_time on events(ts);
    create table if not exists boards(board text primary key, name text, serial text, ok integer, ip text, signal integer, ts integer);
    create table if not exists board_models(board text primary key, model text);
    create table if not exists projects(id integer primary key, name text unique collate nocase);
    insert or ignore into projects values(1,'BoxTurtle');
    create table if not exists owners(sensor text primary key, project integer not null);
    create table if not exists revision(id integer primary key, version integer);
    insert or ignore into revision values(1,1);
    """)
    with db:
        db.execute("begin immediate")
        for table in ("samples","events"):
            if "project" not in [r[1] for r in db.execute("pragma table_info("+table+")")]:
                db.execute("alter table "+table+" add column project integer not null default 1")
        storage.migrate(db)


def config(db):
    return dict(archived=list(db.execute('select kind,name from archived')),
                labels=dict(db.execute('select sensor,label from identities')),
                rules={n:[l,t] for n,l,t in db.execute('select * from rules')},
                projects=dict(db.execute('select id,name from projects order by id')),
                owners=dict(db.execute('select sensor,project from owners')),
                revision=db.execute('select version from revision').fetchone()[0])


def change(db, data):
    """Create or rename a project, or move sensors. Raises before writing anything."""
    check = storage.check
    state = config(db)
    if data.get('revision') != state['revision']:
        raise lab.Conflict('Projects were changed in another window. Close this and start again to see the current ones.')
    project = data.get('project')
    action = data.get('action')
    if action=='identify':
        n=data['sensor']
        lab.known(db,n)
        check(type(project) is int and project in state['projects'])
        label=lab.text(data['label'],48)
        check(label,'Enter a display name of 1 to 48 characters.')
        names=set(state['owners']) | {name for name, in db.execute('select name from boards')}
        names.update(state['labels'])
        if any(k!=n and state['labels'].get(k,k).casefold()==label.casefold() for k in names):
            raise lab.NameTaken('Another sensor already uses this display name.')
        model=data.get('model')
        if re.fullmatch('SHT-[A-F0-9]{8}',n):
            check(model in ('SHT4x','SHT41','SHT45'))
            db.execute('update board_models set model=? where board in (select board from boards where name=?)',(model,n))
        else:
            check(model is None)
        db.execute('insert or replace into identities values(?,?,?)',(n,label,model))
        if project==state['owners'].get(n,1):
            db.execute('update revision set version=version+1')
            return project, config(db)
        return change(db,dict(action='move',sensors=[n],project=project,revision=data['revision']))
    check(action in ('create', 'rename', 'move'))
    check(action == 'create' or (type(project) is int and project in state['projects']))
    if action in ('create','rename'):
        title = data.get('name')
        check(isinstance(title,str) and 1 <= len(title.strip()) <= 36 and title.isprintable(),
              'Use a project name of 1 to 36 characters.')
        title = title.strip()
        if any(n.casefold()==title.casefold() for k,n in state['projects'].items()
               if action=='create' or k!=project):
            raise lab.NameTaken('Another project already uses that name. Archived projects keep theirs.')
    sensors = data.get('sensors', [])
    check(isinstance(sensors,list) and (action!='move' or sensors) and (action!='rename' or not sensors))
    check(all(isinstance(n,str) and re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]{0,31}',n) for n in sensors),
          'Use letters, digits, dashes and underscores in sensor names.')
    for n in sensors:
        if re.fullmatch('SHT-[A-F0-9]{8}',n):
            lab.known(db,n)
    if action!='create' and ('project',str(project)) in state['archived']:
        raise lab.Conflict('That project is archived. Restore it first.')
    lab.busy(db,now(),sensors,keep=project)
    if any(('sensor',n) in state['archived'] for n in sensors):
        raise lab.Conflict('That sensor is archived. Restore it first.')
    if action=='create':
        project = db.execute('insert into projects(name) values(?)',(title,)).lastrowid
    elif action=='rename':
        db.execute('update projects set name=? where id=?',(title,project))
    for n in set(sensors):
        old = state['owners'].get(n,1)
        if old!=project and (n in state['owners'] or db.execute('select 1 from samples where id=? limit 1',(n,)).fetchone()):
            db.execute('insert into events(ts,note,project) values(?,?,?)',(now(),n+' moved out',old))
        stamp=now()
        if old!=project:
            db.execute("update alerts set closed=? where sensor=? and closed is null",(stamp,n))
        db.execute('insert or replace into assignments values(?,?,?)',(n,stamp,project))
        db.execute('insert or replace into owners values(?,?)',(n,project))
        db.execute('insert into events(ts,note,project) values(?,?,?)',(now(),n+' assigned',project))
    db.execute('update revision set version=version+1')
    return project, config(db)


def now():
    return time.time()


def latest(db):
    # Seek to the next ID using the primary key instead of scanning every reading.
    names = db.execute("""with recursive nodes(id) as (
        select min(id) from samples union all
        select (select min(id) from samples where id>nodes.id) from nodes where id is not null)
        select id from nodes where id is not null""")
    return {name: db.execute('''select ts,t,h,ah,signal from samples
        where id=? order by ts desc,sid desc limit 1''', (name,)).fetchone() for name, in names}


def history(db, start, end, step, current, project=1, raw=False):
    cal={} if raw else storage.active_profiles(storage.profiles(db))
    out = {}
    for name in current:
        params = (name, start, end, project)
        rows = storage.calibrated_rows(db,name,project,start,end,step,cal)
        if not rows: continue
        edges = [db.execute('''select ts,t,h,ah,serial from samples
            where id=? and ts between ? and ? and project=? order by ts '''+order+',sid '+order+' limit 1', params).fetchone()
            for order in ('asc', 'desc')]
        out[name] = dict(rows=rows, edges=[(ts,*storage.adjusted(t,h,a,cal.get((name,sn))))
                                           for ts,t,h,a,sn in edges])
    events = db.execute('select ts,note,id from events where ts between ? and ? and project=? order by ts,id',
                        (start, end, project)).fetchall()
    return dict(end=end, start=start, step=step, nodes=out, raw=raw,
                events=[row[:2] for row in events], eventIds=[row[2] for row in events])


# Discovery is deliberately limited to compatible devices on this LAN.
# UDP replies are untrusted hints. Only authenticated HTTP can write data.
search_lock = threading.Lock()


def discover():
    devices = {}
    token = secrets.token_hex(8)
    prefix = 'TURTLELOG/2 '+token
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(0.2)
        end = time.monotonic()+3.2
        retry = 0
        while time.monotonic() < end and len(devices)<128:
            if time.monotonic() >= retry:
                sock.sendto(prefix.encode(),('255.255.255.255',8788))
                retry = time.monotonic()+1
            try:
                payload, addr = sock.recvfrom(256)
            except socket.timeout:
                continue
            match = re.fullmatch(prefix+r' ([A-Za-z0-9][A-Za-z0-9_-]{0,31}) ([A-F0-9]{8}(?:-[0-7])?) ([A-F0-9]{8}) ([01]) (-?[0-9]{1,3})',payload.decode('ascii','replace'))
            if match:
                name,board,serial,ok,signal = match.groups()
                devices[board] = dict(name=name,board=board,serial=serial,ok=ok=='1',
                                      signal=int(signal),ip=addr[0],via='LAN')
    return devices


def recent(db,all_boards=False):
    return {board:dict(board=board,name=name,serial=serial,ok=bool(ok),ip=ip,
                       signal=r,ts=ts,via='Reporting',sensor=model or 'SHT4x',diag=json.loads(diag or '{}'))
            for board,name,serial,ok,ip,r,ts,model,diag in db.execute('''select b.*,m.model,d.details from boards b
                  left join board_models m using(board) left join diagnostics d using(board)
                  where ts>=? order by ts desc''',(0 if all_boards else now()-45,))}


def snapshot(db):
    current=latest(db)
    boards=list(recent(db,True).values())
    stamp=now()
    keep=set()
    visible=[]
    for item in boards:
        name=item['name']
        if name not in keep or item['ts']>=stamp-45:
            visible.append(item)
        keep.add(name)
    keys={n:db.execute('select project,sid,serial from samples where id=? order by ts desc,sid desc limit 1',
                       (n,)).fetchone() for n in current}
    # Ten-minute mean from about an hour ago, looked up by primary key, for the trend on each card.
    slot=int((stamp-3600)//600)*600
    earlier={n:db.execute('''select round(st/n,3),round(sh/n,3),round(sa/n,3) from bins
        where project=? and id=? and width=600 and b=?''',(project,n,slot)).fetchone() for n,(project,_,_) in keys.items()}
    profiles=storage.profiles(db)
    cal=storage.active_profiles(profiles)
    calibrated_names={n for n,sn in cal}
    selected={}
    for board in visible:
        name=board['name']
        if name not in selected:
            selected[name]=profiles.get((name,board['serial']))
    raw_nodes,raw_earlier,applied={},{},{}
    for n,(project,_,sn) in keys.items():
        pr=cal.get((n,sn))
        if pr:
            raw_nodes[n]=current[n]
            ts,t,h,a,r=current[n]
            current[n]=(ts,*storage.adjusted(t,h,a,pr),r)
            applied[n]=pr['pid']
        if earlier[n] and n in calibrated_names:
            raw_earlier[n]=earlier[n]
            block=storage.calibrated_rows(db,n,project,slot,slot+600,600,cal)
            earlier[n]=block[0][1:4]
    muxes={chip:json.loads(state) for chip,state in db.execute('select * from muxes')}
    for b in visible:
        if 'port' in b['diag']:
            mux=muxes[b['board'][:8]]
            b['missing']=b['serial'] not in mux['ports']
    return dict(now=stamp,checks=fieldcheck.active(db,stamp),nodes=current,boards=visible,muxes=muxes,**config(db),
        profiles={n:pr for n,pr in selected.items() if pr},applied=applied,
        profileVersion=max((pr['pid'] for pr in profiles.values()),default=0),
        rawNodes=raw_nodes,rawHourAgo=raw_earlier,
        hourAgo={n:row for n,row in earlier.items() if row},
        recorded={k:v[0] for k,v in keys.items()},sampleIds={k:v[1] for k,v in keys.items()},**lab.brief(db))


# On reconnect send a complete snapshot. Never block writers on a slow reader.
condition=threading.Condition()
generation=0
messages=collections.deque(maxlen=128)
writer=threading.Lock()
updating=threading.Lock()
restarting=threading.Event()

def publish(db,reason):
    global generation
    with db:
        db.execute('begin')
        body=json.dumps(dict(snapshot(db),reason=reason),separators=(',',':')).encode()
    with condition:
        generation+=1
        messages.append((generation,body))
        condition.notify_all()


def monitor():
    started=now()
    with closing(sqlite3.connect(DB,timeout=10)) as db:
        watcher=notify.Watcher(db) if notify.URL else None
        while True:
            time.sleep(3)
            try:
                with writer:
                    before=db.total_changes
                    with db:
                        storage.watchdog(db,now(),latest(db),started)
                    if db.total_changes!=before: publish(db,'alerts')
                if watcher: notify.enqueue(watcher.scan(db,now()))
            except sqlite3.Error as exc:
                print('Watchdog error',exc,flush=True)


DEFAULTS={400:'Check the submitted fields.',404:'Not found.',
          409:'Something changed since this page loaded. Reopen it and try again.',
          429:'Another search is running. Try again in a few seconds.',
          503:'The database is busy or the disk is full. Check free space and the container log.'}


class API(BaseHTTPRequestHandler):
    server_version='DesertTabby/'+VERSION
    sent=False

    def log_request(self,code='-',size='-'):
        # Preserve errors without writing millions of successful sample lines.
        if self.path=='/sample' and code==200: return
        super().log_request(code,size)

    def setup(self):
        super().setup()
        self.connection.settimeout(20)

    def reply(self, body, kind='application/json', length=None, status=200):
        """Send a body. Pass length when more bytes follow, or None after an empty or partial body."""
        self.sent=True
        self.send_response(status)
        self.send_header('Content-Type', kind)
        # Without a length a browser saves a download that stopped halfway as if it were complete.
        if length is not None: self.send_header('Content-Length', str(length))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.end_headers()
        self.wfile.write(body)

    def answer(self, value, status=200):
        body=json.dumps(value,separators=(',',':')).encode()
        self.reply(body,length=len(body),status=status)

    def fail(self, status, message=''):
        """Explain a refusal as JSON, or just hang up if a download is already under way."""
        self.close_connection=True
        if self.sent:
            return self.log_error('Stopped a response midway (%s)', status)
        self.answer(dict(error=message or DEFAULTS.get(status,'Request refused.')), status)

    def stream(self):
        self.sent=True
        self.send_response(200)
        self.send_header('Content-Type','text/event-stream')
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Accel-Buffering','no')
        self.end_headers()
        try:
            while True:
                with condition:
                    seen=generation
                with closing(sqlite3.connect(DB)) as db,db:
                    db.execute('begin')
                    initial=json.dumps(dict(snapshot(db),reason='sync')).encode()
                self.wfile.write(b'retry: 1500\ndata: '+initial+b'\n\n')
                while True:
                    with condition:
                        condition.wait_for(lambda previous=seen:generation!=previous,timeout=6)
                        if generation-seen>len(messages): break
                        batch=[x for x in messages if x[0]>seen]
                    if not batch:
                        self.wfile.write(b'event: tick\ndata: '+str(now()).encode()+b'\n\n')
                    for number,body in batch:
                        seen=number
                        self.wfile.write(b'data: '+body+b'\n\n')
        except (OSError,sqlite3.Error): return

    def software(self,data):
        if ADMIN==KEY:
            return self.fail(403,'Set a separate operator key before using updates.')
        if not updating.acquire(False):
            return self.fail(409,'An update is already in progress.')
        try:
            if data=={'action':'check'}:
                return self.answer(updates.check(VERSION)[0])
            if data.get('action')!='install' or set(data)!={'action','commit'}:
                return self.fail(400)
            result=updates.prepare(VERSION,data['commit'],DB)
            with writer:
                updates.point('pending',result['commit'])
                restarting.set()
            try:
                self.answer(result)
                self.wfile.flush()
            finally:
                self.server.shutdown()
        except updates.UpdateError as exc:
            self.fail(503,str(exc))
        except Exception as exc:
            self.log_error('Update failed: %s',type(exc).__name__)
            self.fail(503,'Update failed. Check GitHub connectivity, release files, free space and container logs.')
        finally:
            updating.release()

    def do_POST(self):
        if restarting.is_set():
            return self.fail(503,'Logger restarting. Retry shortly.')
        if self.path not in ('/sample', '/event', '/projects', '/discover','/control','/backup','/notify','/update'):
            return self.fail(404)
        if not secrets.compare_digest(self.headers.get('X-Key', '').encode(), KEY if self.path=='/sample' else ADMIN):
            return self.fail(403,'Wrong key. Use '+('SENSOR_KEY' if self.path=='/sample' else 'ADMIN_KEY')+' from sensor.env.')
        try:
            size = int(self.headers['Content-Length'])
            limit={'/projects':32768,'/sample':16384}.get(self.path,4096)
            if not 1 <= size <= limit:
                raise ValueError()
            data = json.loads(self.rfile.read(size))
            if not isinstance(data,dict):
                raise ValueError()
            if self.path=='/update':
                return self.software(data)
            if self.path == '/discover':
                if not search_lock.acquire(False):
                    return self.fail(429)
                try:
                    warning = ''
                    try:
                        found = discover()
                    except OSError:
                        found = {}
                        warning = 'LAN broadcast unavailable. Showing recent reports.'
                    with closing(sqlite3.connect(DB)) as db:
                        for board,device in recent(db).items():
                            if 'port' in device['diag']:
                                row=db.execute('select state from muxes where chip=?',(board[:8],)).fetchone()
                                if not row or device['serial'] not in json.loads(row[0])['ports']: continue
                                board=board[:8]+'-'+str(device['diag']['port'])
                                device['board']=board
                            if board in found:
                                device['via']='LAN + reporting'
                            found[board]=device
                    return self.answer(dict(devices=list(found.values()),warning=warning))
                finally:
                    search_lock.release()
            if self.path=='/notify':
                if not notify.URL: raise lab.Conflict('Add NOTIFY_URL to sensor.env and recreate the container first.')
                try: notify.send('The Desert Tabby: test','Alerts from your dry boxes will arrive here.')
                except OSError: return self.fail(502,'The message could not be delivered. Check NOTIFY_URL and internet access.')
                return self.answer(dict(sent=True))
            if self.path=='/backup':
                with closing(sqlite3.connect(DB)) as db:
                    return lab.backup(self,db)
            status,result=200,{}
            replay=False
            with writer,closing(sqlite3.connect(DB,timeout=10)) as db:
                if restarting.is_set(): return self.fail(503,'Logger restarting.')
                stamp=now()
                with db:
                    db.execute('begin immediate')
                    if self.path=='/projects':
                        project,state=change(db,data)
                        result=dict(project=project,**state)
                    elif self.path=='/event':
                        note=lab.note(data['note'])
                        at=lab.moment(data.get('ts',stamp),stamp)
                        if not db.execute('insert into events(ts,note,project) select ?,?,id from projects where id=?',
                            (at,note,lab.whole(data.get('project',1)))).rowcount: status=409
                    elif self.path=='/control':
                        result=lab.control(db,data,stamp)
                    elif 'mux' in data:
                        result=storage.receive_scan(db,data,self.client_address[0],stamp)
                        replay=any(d['history'] for d in data['channels'])
                    elif 'channels' in data:
                        storage.check(set(data)=={'channels'})
                        result=storage.receive_channels(db,data['channels'],self.client_address[0],stamp)
                        replay=any(d.get('history') or d.get('age_ms',0)>=1000 for d in data['channels'])
                    else:
                        storage.check(size<=4096)
                        status=storage.receive(db,data,self.client_address[0],stamp)
                        replay=data.get('history') or data.get('age_ms',0)>=1000
                if status==200 or self.path=='/sample':
                    publish(db,'replay' if replay else self.path[1:])
            if status!=200: return self.fail(status)
            self.answer(result)
        except lab.Conflict as exc:
            self.fail(exc.status,str(exc))
        except storage.Invalid as exc:
            self.fail(400,str(exc))
        except sqlite3.IntegrityError:
            self.fail(409)
        except (ConnectionError,TimeoutError):
            return
        except (sqlite3.Error,OSError) as exc:
            self.log_error('Storage error: %s',exc)
            self.fail(503)
        except (KeyError, TypeError, ValueError, RecursionError,OverflowError):
            self.fail(400)

    def do_GET(self):
        url = urlsplit(self.path)
        if re.fullmatch(r'/firmware/(esp8266|esp32(?:c2(?:_26)?|c3|c5|c6|c61)?|pico2?w?)\.json', url.path):
            try:
                payload = (ROOT/url.path[1:]).read_bytes()
            except OSError:
                return self.fail(404)
            return self.reply(payload,length=len(payload))
        if url.path == '/':
            return self.reply(HTML, 'text/html; charset=utf-8', len(HTML))
        if url.path=='/stream': return self.stream()
        if url.path=='/health':
            try:
                with closing(sqlite3.connect(DB)) as db:
                    db.execute('select version from revision').fetchone()
                    free=shutil.disk_usage(Path(DB).parent).free
                    return self.answer(dict(version=VERSION,release=ROOT.name if re.fullmatch('[0-9a-f]{40}',ROOT.name) else None,
                        free=free,bytes=Path(DB).stat().st_size,
                        separateKeys=ADMIN!=KEY,notify=dict(notify.status,on=bool(notify.URL))))
            except (sqlite3.Error,OSError): return self.fail(503)
        if url.path not in ('/live','/data','/log.csv','/lab','/bundle.zip','/checks','/calibration'):
            return self.fail(404)
        query = parse_qs(url.query)
        span = query.get('seconds', ['3600'])[0]
        if span not in ('900','3600','21600','43200','86400','604800','2592000'):
            return self.fail(400)
        stamp = now()
        try:
            project = int(query.get('project',[1])[0])
            if not 1<=project<2**63:
                raise ValueError()
            cid=int(query.get('cid',[0])[0])
            if not 0<=cid<2**63: raise ValueError()
            end = float(query.get('end', [stamp])[0])
            if not 0 < end <= stamp:
                raise ValueError()
        except (ValueError,OverflowError):
            return self.fail(400)
        raw=query.get('raw',['0'])[0]=='1'
        start = end-int(span)
        step = 1 if int(span) <= 3600 else int(span)//720
        try:
            with closing(sqlite3.connect(DB)) as db:
                db.execute('begin')
                if url.path == '/live':
                    return self.answer(snapshot(db))
                if url.path=='/checks':
                    result=fieldcheck.report(db,project,cid,stamp)
                    if result is None: return self.fail(404)
                    return self.answer(result)
                if url.path=='/calibration':
                    sensor=query.get('sensor',[''])[0]
                    serial=query.get('serial',[''])[0]
                    return self.answer(lab.records(db,"""select * from profiles where sensor=? and serial=?
                                order by pid desc""",(sensor,serial)))
                if url.path=='/lab':
                    return self.answer(lab.report(db,project,stamp,'alerts' in query,raw))
                if url.path=='/bundle.zip':
                    return lab.bundle(self,db,project,start,end)
                current = latest(db)
                if url.path == '/log.csv':
                    return self.export(db, current, start, end, project)
                result = history(db, start, end, step, current, project, raw)
            self.answer(result)
        except (ConnectionError, TimeoutError):
            return
        except (sqlite3.Error,OSError) as exc:
            self.log_error('Read error: %s',exc)
            self.fail(503)

    def export(self, db, current, start, end, project):
        cal=storage.active_profiles(storage.profiles(db))
        header='time_utc,node,temp_c,rh_percent,absolute_g_m3,rssi_dbm,sample_id,board,serial,sensor,boot,sequence,received_utc'
        self.reply((header+','+','.join(storage.CAL_COLUMNS)+'\r\n').encode(),'text/csv')
        block = bytearray()
        for name in current:
            for row in db.execute("""select strftime('%Y-%m-%dT%H:%M:%fZ',ts,'unixepoch'),id,t,h,ah,signal,sid,board,serial,model,boot,seq,strftime('%Y-%m-%dT%H:%M:%fZ',received,'unixepoch')
                    from samples where id=? and ts between ? and ? and project=? order by ts,sid""",
                    (name,start,end,project)):
                row+=storage.export_values(*row[2:5],cal.get((name,row[8])))
                block.extend((','.join('' if v is None else str(v) for v in row)+'\r\n').encode())
                if len(block) >= 65536:
                    self.wfile.write(block)
                    block.clear()
        self.wfile.write(block)


def main():
    httpd=ThreadingHTTPServer((os.getenv('HOST','0.0.0.0'),int(os.getenv('PORT','8787'))), API)
    updates.ready()
    # As a container's first process Python ignores SIGTERM unless it is handled, so
    # `docker stop` used to wait ten seconds and then kill the collector.
    for name in (signal.SIGTERM,signal.SIGINT):
        signal.signal(name,lambda *_:threading.Thread(target=httpd.shutdown,daemon=True).start())
    threading.Thread(target=monitor,daemon=True).start()
    if notify.URL: threading.Thread(target=notify.worker,daemon=True).start()
    print('The Desert Tabby',VERSION,'listening on port',httpd.server_port,flush=True)
    httpd.serve_forever()
    httpd.server_close()
    # Let a write in progress finish before the process ends.
    with writer: print('Stopped cleanly',flush=True)
    if restarting.is_set():
        os.execv(sys.executable,[sys.executable,'-Bu',os.environ['TABBY_LAUNCHER'],'launch'])


if __name__ == '__main__':
    main()
