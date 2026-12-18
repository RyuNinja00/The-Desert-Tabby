"""The Desert Tabby LAN collector. Run in the folder containing index.html."""
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
from pathlib import Path
import socket, threading
import json, math, os, re, secrets, sqlite3, time

KEY = os.environ['SENSOR_KEY'].encode()
if len(KEY) < 16:
    raise ValueError('Set SENSOR_KEY to at least 16 characters')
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


def config(db):
    return dict(projects=dict(db.execute('select id,name from projects order by id')),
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
    if action=='create':
        project = db.execute('insert into projects(name) values(?)',(title,)).lastrowid
    elif action=='rename':
        db.execute('update projects set name=? where id=?',(title,project))
    for n in set(sensors):
        old = state['owners'].get(n,1)
        if old!=project and (n in state['owners'] or db.execute('select 1 from samples where id=? limit 1',(n,)).fetchone()):
            db.execute('insert into events(ts,note,project) values(?,?,?)',(now(),n+' moved out',old))
        db.execute('insert or replace into owners values(?,?)',(n,project))
        db.execute('insert into events(ts,note,project) values(?,?,?)',(now(),n+' assigned',project))
    db.execute('update revision set version=version+1')
    return project, config(db)


def now():
    return int(time.time())


def latest(db):
    # Seek to the next ID using the primary key instead of scanning every reading.
    names = db.execute("""with recursive nodes(id) as (
        select min(id) from samples union all
        select (select min(id) from samples where id>nodes.id) from nodes where id is not null)
        select id from nodes where id is not null""")
    return {name: db.execute('''select ts,t,h,ah,signal from samples
        where id=? order by ts desc limit 1''', (name,)).fetchone() for name, in names}


def history(db, start, end, step, current, project=1):
    out = {}
    for name, last in current.items():
        params = (name, start, end, project)
        # Preserve raw extrema even in long views. Also keep first/last timestamps
        # of each bin so the viewer can break lines across outages.
        rows = db.execute("""select max(ts), round(avg(t),3), round(avg(h),3),
            round(avg(ah),3), min(ts),count(*), min(t),max(t),min(h),max(h),min(ah),max(ah)
            from samples where id=? and ts between ? and ? and project=? group by ts/? order by 1""",
            (*params, step)).fetchall()
        edges = [db.execute('''select ts,t,h,ah from samples
            where id=? and ts between ? and ? and project=? order by ts '''+order+' limit 1', params).fetchone()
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


def recent(db):
    return {board:dict(board=board,name=name,serial=serial,ok=bool(ok),ip=ip,
                       signal=r,ts=ts,via='Reporting',sensor=model or 'SHT4x')
            for board,name,serial,ok,ip,r,ts,model in db.execute('select b.*,m.model from boards b left join board_models m using(board) where ts>=?',(now()-45,))}


class API(BaseHTTPRequestHandler):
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

    def do_POST(self):
        if self.path not in ('/sample', '/event', '/projects', '/discover'):
            return self.send_error(404)
        if not secrets.compare_digest(self.headers.get('X-Key', '').encode(), KEY):
            return self.send_error(403)
        try:
            size = int(self.headers['Content-Length'])
            if not 1 <= size <= (32768 if self.path=="/projects" else 1024):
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
            metadata = None
            if self.path == '/projects':
                with closing(sqlite3.connect(DB,timeout=10)) as db,db:
                    db.execute('begin immediate')
                    result = change(db,data)
                if type(result) is int:
                    return self.send_error(result)
                project,state = result
                return self.reply(json.dumps(dict(project=project,**state)).encode())
            if self.path == '/event':
                note = data['note']
                if not isinstance(note, str) or not 1 <= len(note.strip()) <= 140:
                    raise ValueError()
                note.encode('utf-8')
                project = data.get('project',1)
                if type(project) is not int or not 1<=project<2**63:
                    raise ValueError()
                sql = 'insert into events(ts,note,project) select ?,?,id from projects where id=?'
                params = (now(), note.strip(),project)
            else:
                name,r = data['id'],data['signal']
                if type(r) is not int or not -150<=r<=0:
                    raise ValueError()
                ok=data.get('ok',True)
                if type(ok) is not bool:
                    raise ValueError()
                if 'board' in data or not ok:
                    board,serial=data['board'],data['serial']
                    if any(not re.fullmatch('[A-F0-9]{8}',x) for x in (board,serial)):
                        raise ValueError()
                    model=data.get('sensor','SHT4x')
                    if model not in ('SHT41','SHT45','SHT4x'):
                        raise ValueError()
                    metadata=(board,name,serial,ok,self.client_address[0],r,now())
                t,h=(data['t'],data['h']) if ok else (0,0)
                if not re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]{0,31}', name):
                    raise ValueError()
                if any(type(x) not in (float,int) for x in (t,h,r)):
                    raise ValueError()
                if not (-40 <= t <= 125 and 0 <= h <= 100 and -150 <= r <= 0):
                    raise ValueError()
                ah = 216.7*6.112*math.exp(17.62*t/(243.12+t))*h/100/(273.15+t)
                sql = '''insert into samples(id,ts,t,h,ah,signal,project)
                       values(?,?,?,?,?,?,coalesce((select project from owners where sensor=?),1))
                       on conflict(id,ts) do update set t=excluded.t,h=excluded.h,ah=excluded.ah,
                       signal=excluded.signal where project=excluded.project'''
                params = (name, now(), t, h, round(ah,3), r, name)
        except sqlite3.Error:
            return self.send_error(503)
        except (KeyError, TypeError, ValueError, RecursionError):
            return self.send_error(400)
        try:
            with closing(sqlite3.connect(DB, timeout=10)) as db, db:
                if metadata:
                    db.execute('insert or replace into boards values(?,?,?,?,?,?,?)',metadata)
                    db.execute('insert or replace into board_models values(?,?)',(board,model))
                    if not metadata[3]:
                        db.commit()
                        return self.reply(b'{}')
                    if db.execute('select 1 from boards where name=? and board!=? and ts>=?',(name,board,now()-45)).fetchone():
                        return self.send_error(409)
                if db.execute(sql, params).rowcount==0:
                    return self.send_error(409)
        except sqlite3.Error:
            return self.send_error(503)
        self.reply(b'{}')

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
        if url.path not in ('/live','/data','/log.csv'):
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
            end = int(query.get('end', [stamp])[0])
            if not 0 < end <= stamp:
                raise ValueError()
        except ValueError:
            return self.send_error(400)
        start = end-int(span)
        step = 1 if int(span) <= 3600 else int(span)//720
        try:
            with closing(sqlite3.connect(DB)) as db:
                db.execute('begin')
                current = latest(db)
                if url.path == '/live':
                    return self.reply(json.dumps(dict(now=stamp, nodes=current, boards=list(recent(db).values()), **config(db),
                        recorded={n:db.execute('select project from samples where id=? and ts=?',(n,row[0])).fetchone()[0]
                                  for n,row in current.items()})).encode())
                if url.path == '/log.csv':
                    return self.export(db, current, start, end, project)
                result = history(db, start, end, step, current, project)
            self.reply(json.dumps(result, separators=(',',':')).encode())
        except (ConnectionError, TimeoutError):
            return
        except sqlite3.Error:
            self.send_error(503)

    def export(self, db, current, start, end, project):
        self.reply(b'time_utc,node,temp_c,rh_percent,absolute_g_m3,rssi_dbm\r\n','text/csv')
        block = bytearray()
        for name in current:
            for row in db.execute("""select datetime(ts,'unixepoch'),id,t,h,ah,signal
                    from samples where id=? and ts between ? and ? and project=? order by ts""",
                    (name,start,end,project)):
                block.extend((','.join(map(str,row))+'\r\n').encode())
                if len(block) >= 65536:
                    self.wfile.write(block)
                    block.clear()
        self.wfile.write(block)


if __name__ == '__main__':
    ThreadingHTTPServer(('0.0.0.0',8787), API).serve_forever()
