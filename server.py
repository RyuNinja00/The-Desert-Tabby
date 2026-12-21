"""The Desert Tabby LAN collector. Run in the folder containing index.html."""
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
from pathlib import Path
import socket, threading, shutil, collections
import storage, lab, fieldcheck
import json, math, os, re, secrets, sqlite3, time

KEY = os.environ['SENSOR_KEY'].encode()
if len(KEY) < 16:
    raise ValueError('Set SENSOR_KEY to at least 16 characters')
ADMIN = os.environ.get('ADMIN_KEY',os.environ['SENSOR_KEY']).encode()
if len(ADMIN)<16: raise ValueError('Set ADMIN_KEY to at least 16 characters')
DB = os.environ.get('DB', 'readings.db')
HTML = Path('index.html').read_bytes()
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
                rules={n:[l,t] for n,l,t in db.execute('select * from rules')},
                projects=dict(db.execute('select id,name from projects order by id')),
                owners=dict(db.execute('select sensor,project from owners')),
                revision=db.execute('select version from revision').fetchone()[0])


def change(db, data):
    state = config(db)
    if data.get('revision') != state['revision']:
        return 409
    project = data.get('project')
    action = data.get('action')
    if action not in ('create', 'rename', 'move'):
        return 400
    if action != 'create' and (type(project) is not int or project not in state['projects']):
        return 400
    if action in ('create','rename'):
        title = data.get('name')
        if not isinstance(title,str) or not 1 <= len(title.strip()) <= 36 or not title.isprintable():
            return 400
        title = title.strip()
        if any(n.casefold()==title.casefold() for k,n in state['projects'].items()
               if action=='create' or k!=project):
            return 422
    sensors = data.get('sensors', [])
    if not isinstance(sensors,list) or (action=='move' and not sensors) or (action=='rename' and sensors):
        return 400
    if any(not isinstance(n,str) or not re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]{0,31}',n) for n in sensors):
        return 400
    if action!='create' and ('project',str(project)) in state['archived']: return 409
    if sensors:
        for pr,trial in fieldcheck.active(db,now()).items():
            if pr!=project and set(sensors).intersection(trial['sensors']): return 409
        for pr,raw in db.execute('select project,details from runs where ended is null'):
            run=json.loads(raw)
            if pr!=project and {run['inside'],run['room']}.intersection(sensors): return 409
        if any(('sensor',n) in state['archived'] for n in sensors): return 409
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


def history(db, start, end, step, current, project=1):
    out = {}
    for name, last in current.items():
        params = (name, start, end, project)
        rows = storage.rows(db,name,project,start,end,step)
        edges = [db.execute('''select ts,t,h,ah from samples
            where id=? and ts between ? and ? and project=? order by ts '''+order+',sid '+order+' limit 1', params).fetchone()
            for order in ('asc', 'desc')]
        if rows:
            out[name] = dict(rows=rows, edges=edges)
    events = db.execute('select ts,note from events where ts between ? and ? and project=? order by ts,id',
                        (start, end, project)).fetchall()
    return dict(end=end, start=start, step=step, nodes=out, events=events)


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
            match = re.fullmatch(prefix+r' ([A-Za-z0-9][A-Za-z0-9_-]{0,31}) ([A-F0-9]{8}) ([A-F0-9]{8}) ([01]) (-?[0-9]{1,3})',payload.decode('ascii','replace'))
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
    keys={n:db.execute('select project,sid from samples where id=? order by ts desc,sid desc limit 1',
                       (n,)).fetchone() for n in current}
    return dict(now=stamp,checks=fieldcheck.active(db,stamp),nodes=current,boards=visible,**config(db),
        recorded={k:v[0] for k,v in keys.items()},sampleIds={k:v[1] for k,v in keys.items()},**lab.brief(db))


# On reconnect send a complete snapshot. Never block writers on a slow reader.
condition=threading.Condition()
generation=0
messages=collections.deque(maxlen=128)
writer=threading.Lock()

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
    with closing(sqlite3.connect(DB,timeout=10)) as db:
        while True:
            time.sleep(3)
            try:
                with writer:
                    before=db.total_changes
                    with db:
                        storage.watchdog(db,now(),latest(db))
                    if db.total_changes!=before: publish(db,'alerts')
            except sqlite3.Error as exc:
                print('Watchdog error',exc,flush=True)


class API(BaseHTTPRequestHandler):
    def log_request(self,code='-',size='-'):
        # Preserve errors without writing millions of successful sample lines.
        if self.path=='/sample' and code==200: return
        super().log_request(code,size)

    def setup(self):
        super().setup()
        self.connection.settimeout(20)

    def reply(self, body, kind='application/json'):
        self.send_response(200)
        self.send_header('Content-Type', kind)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.end_headers()
        self.wfile.write(body)

    def stream(self):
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
                        condition.wait_for(lambda:generation!=seen,timeout=6)
                        if generation-seen>len(messages): break
                        batch=[x for x in messages if x[0]>seen]
                    if not batch:
                        self.wfile.write(b'event: tick\ndata: '+str(now()).encode()+b'\n\n')
                    for seen,body in batch:
                        self.wfile.write(b'data: '+body+b'\n\n')
        except (OSError,sqlite3.Error): return

    def do_POST(self):
        if self.path not in ('/sample', '/event', '/projects', '/discover','/control','/backup'):
            return self.send_error(404)
        if not secrets.compare_digest(self.headers.get('X-Key', '').encode(), KEY if self.path=='/sample' else ADMIN):
            return self.send_error(403)
        try:
            size = int(self.headers['Content-Length'])
            if not 1 <= size <= (32768 if self.path=="/projects" else 4096):
                raise ValueError()
            data = json.loads(self.rfile.read(size))
            if not isinstance(data,dict):
                raise ValueError()
            if self.path == '/discover':
                if not search_lock.acquire(False):
                    return self.send_error(429)
                try:
                    warning = ''
                    try:
                        found = discover()
                    except OSError:
                        found = {}
                        warning = 'LAN broadcast unavailable. Showing recent reports.'
                    with closing(sqlite3.connect(DB)) as db:
                        for board,device in recent(db).items():
                            if board in found:
                                device['via']='LAN + reporting'
                            found[board]=device
                    return self.reply(json.dumps(dict(devices=list(found.values()),warning=warning)).encode())
                finally:
                    search_lock.release()
            if self.path=='/backup':
                with closing(sqlite3.connect(DB)) as db:
                    return lab.backup(self,db)
            status,answer=200,{}
            with writer,closing(sqlite3.connect(DB,timeout=10)) as db:
                stamp=now()
                with db:
                    db.execute('begin immediate')
                    if self.path=='/projects':
                        result=change(db,data)
                        if type(result) is int: status=result
                        else: answer=dict(project=result[0],**result[1])
                    elif self.path=='/event':
                        note=data['note']
                        storage.check(isinstance(note,str) and 1<=len(note.strip())<=140)
                        project=data.get('project',1)
                        storage.check(type(project) is int and 1<=project<2**63)
                        if not db.execute('insert into events(ts,note,project) select ?,?,id from projects where id=?',
                            (stamp,note.strip(),project)).rowcount: status=409
                    elif self.path=='/control':
                        answer=lab.control(db,data,stamp)
                    else:
                        status=storage.receive(db,data,self.client_address[0],stamp)
                if status==200 or self.path=='/sample':
                    publish(db,'replay' if self.path=='/sample' and (data.get('history') or data.get('age_ms',0)>=1000) else self.path[1:])
            if status!=200: return self.send_error(status)
            self.reply(json.dumps(answer).encode())
        except (sqlite3.IntegrityError,lab.Conflict):
            self.send_error(409)
        except (sqlite3.Error,OSError):
            self.send_error(503)
        except (KeyError, TypeError, ValueError, RecursionError,OverflowError):
            self.send_error(400)

    def do_GET(self):
        url = urlsplit(self.path)
        if re.fullmatch(r'/firmware/(esp8266|esp32(?:c2(?:_26)?|c3|c5|c6|c61)?|pico2?w?)\.json', url.path):
            try:
                payload = Path(url.path[1:]).read_bytes()
            except OSError:
                return self.send_error(404)
            return self.reply(payload)
        if url.path == '/':
            return self.reply(HTML, 'text/html; charset=utf-8')
        if url.path=='/stream': return self.stream()
        if url.path=='/health':
            try:
                with closing(sqlite3.connect(DB)) as db:
                    db.execute('select version from revision').fetchone()
                    free=shutil.disk_usage(Path(DB).parent).free
                    return self.reply(json.dumps(dict(version='2.6.1',free=free,bytes=Path(DB).stat().st_size,
                        separateKeys=ADMIN!=KEY)).encode())
            except (sqlite3.Error,OSError): return self.send_error(503)
        if url.path not in ('/live','/data','/log.csv','/lab','/bundle.zip','/checks'):
            return self.send_error(404)
        query = parse_qs(url.query)
        span = query.get('seconds', ['3600'])[0]
        if span not in ('900','3600','21600','43200','86400','604800','2592000'):
            return self.send_error(400)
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
            return self.send_error(400)
        start = end-int(span)
        step = 1 if int(span) <= 3600 else int(span)//720
        try:
            with closing(sqlite3.connect(DB)) as db:
                db.execute('begin')
                if url.path == '/live':
                    return self.reply(json.dumps(snapshot(db)).encode())
                if url.path=='/checks':
                    result=fieldcheck.report(db,project,cid,stamp)
                    if result is None: return self.send_error(404)
                    return self.reply(json.dumps(result).encode())
                if url.path=='/lab':
                    return self.reply(json.dumps(lab.report(db,project,stamp,'alerts' in query)).encode())
                if url.path=='/bundle.zip':
                    return lab.bundle(self,db,project,start,end)
                current = latest(db)
                if url.path == '/log.csv':
                    return self.export(db, current, start, end, project)
                result = history(db, start, end, step, current, project)
            self.reply(json.dumps(result, separators=(',',':')).encode())
        except (ConnectionError, TimeoutError):
            return
        except sqlite3.Error:
            self.send_error(503)

    def export(self, db, current, start, end, project):
        self.reply(b'time_utc,node,temp_c,rh_percent,absolute_g_m3,rssi_dbm,sample_id,board,serial,sensor,boot,sequence,received_utc\r\n','text/csv')
        block = bytearray()
        for name in current:
            for row in db.execute("""select strftime('%Y-%m-%dT%H:%M:%fZ',ts,'unixepoch'),id,t,h,ah,signal,sid,board,serial,model,boot,seq,strftime('%Y-%m-%dT%H:%M:%fZ',received,'unixepoch')
                    from samples where id=? and ts between ? and ? and project=? order by ts,sid""",
                    (name,start,end,project)):
                block.extend((','.join('' if v is None else str(v) for v in row)+'\r\n').encode())
                if len(block) >= 65536:
                    self.wfile.write(block)
                    block.clear()
        self.wfile.write(block)


if __name__ == '__main__':
    threading.Thread(target=monitor,daemon=True).start()
    ThreadingHTTPServer((os.getenv('HOST','0.0.0.0'),int(os.getenv('PORT','8787'))), API).serve_forever()
