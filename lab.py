"""Operator actions, reproducible enclosure tests and portable exports."""
from contextlib import closing
from pathlib import Path
import csv, io, json, shutil, sqlite3, tempfile, zipfile
import fieldcheck
from storage import check,numeric,owner,enabled

class Conflict(Exception):
    pass

def text(value,length=80):
    check(isinstance(value,str) and value.isprintable() and len(value.strip())<=length)
    return value.strip()

def records(db,query,args=()):
    cur=db.execute(query,args)
    keys=[x[0] for x in cur.description]
    return [dict(zip(keys,row)) for row in cur]

def brief(db):
    open_runs={p:dict(json.loads(raw),rid=rid,started=start) for rid,p,start,raw in
               db.execute('select rid,project,started,details from runs where ended is null')}
    return dict(
        experiments=open_runs,
        unread=dict(db.execute('select project,count(*) from alerts where ack is null group by project')),
        alerts=records(db,'select * from alerts where ack is null order by aid desc limit 30'),
        profiles={r['sensor']:r for r in records(db,'''select * from profiles where pid in
                  (select max(pid) from profiles group by sensor)''')},
        running={p:r['rid'] for p,r in open_runs.items()})

def known(db,n):
    check(isinstance(n,str) and any(db.execute('select 1 from '+t+' where '+c+'=? limit 1',(n,)).fetchone()
        for t,c in [('owners','sensor'),('boards','name'),('samples','id')]))

def serial(db,n):
    r=db.execute('select serial from boards where name=? order by ts desc limit 1',(n,)).fetchone()
    return r[0] if r else None

def control(db,d,now):
    op=d['op']
    p=d.get('project',1)
    check(type(p) is int and db.execute('select 1 from projects where id=?',(p,)).fetchone())
    n=d.get('sensor')
    if op in ('rule','profile','start'):
        known(db,n)
        if owner(db,n,now)!=p or not enabled(db,n,p): raise Conflict()
    def event(note):
        db.execute('insert into events(ts,note,project) values(?,?,?)',(now,note,p))
    if op=='checkStart':
        if p in fieldcheck.active(db,now): raise Conflict()
        cid=fieldcheck.start(db,p,d['sensors'],d['duration'],now)
        return dict(saved=True,cid=cid)
    elif op=='checkStop':
        if not db.execute('''update checks set stopped=? where cid=? and project=? and
                             stopped is null and started<=? and deadline>?''',(now,d['cid'],p,now,now)).rowcount:
            raise Conflict()
    elif op=='ack':
        check(db.execute('update alerts set ack=? where aid=? and project=?',(now,d['aid'],p)).rowcount)
    elif op=='rule':
        rh=d['rh']
        if rh is not None: numeric(rh,0,100)
        check(d['timeout'] in (15,35,60,180))
        db.execute('insert or replace into rules values(?,?,?)',(n,rh,d['timeout']))
        db.execute("update alerts set closed=? where sensor=? and closed is null and kind='High RH'",(now,n))
    elif op=='archive':
        kind=d['kind']
        check(kind in ('project','sensor') and type(d['hide']) is bool)
        if kind=='sensor': known(db,n)
        else:
            check(p!=1)
            n=str(p)
        if d['hide']:
            for pr,data in fieldcheck.active(db,now).items():
                if (kind=='project' and pr==p) or (kind=='sensor' and n in data['sensors']): raise Conflict()
            for pr,details in db.execute('select project,details from runs where ended is null'):
                run=json.loads(details)
                if (kind=='project' and pr==p) or (kind=='sensor' and n in (run['inside'],run['room'])): raise Conflict()
            db.execute('insert into archived values(?,?)',(kind,n))
            field='project' if kind=='project' else 'sensor'
            db.execute('update alerts set closed=? where '+field+'=? and closed is null',(now,n))
        else:
            check(db.execute('delete from archived where kind=? and name=?',(kind,n)).rowcount)
        db.execute('update revision set version=version+1')
    elif op=='profile':
        sn=serial(db,n)
        if not sn or sn=='00000000' or sn!=d['serial']: raise Conflict()
        dt=numeric(d['dt'],-10,10)
        dh=numeric(d['dh'],-30,30)
        note=text(d['note'])
        check(note)
        db.execute('insert into profiles(sensor,serial,ts,dt,dh,note) values(?,?,?,?,?,?)',(n,sn,now,dt,dh,note))
        event(f'{n} · comparison profile {sn} · {dt:+} °C · {dh:+} RH points')
    elif op=='start':
        room=d.get('room') or ''
        if room:
            known(db,room)
            check(n!=room and owner(db,room,now)==p and enabled(db,room,p))
        info=dict(inside=n,room=room,name=text(d['name']),batch=text(d['batch']),
             goal=numeric(d['goal'],0,100),tare=numeric(d['tare'],0,100000),initial=d.get('initial'),
             setup=text(d['setup'],160),doors=[],devices={k:serial(db,k) for k in (n,room) if k})
        check(info['name'])
        if info['initial'] is not None:
            numeric(info['initial'],info['tare'],100000)
            check(info['batch'])
        rid=db.execute('insert into runs(project,started,details) values(?,?,?)',(p,now,json.dumps(info))).lastrowid
        event(f"Run #{rid} started · "+info['name'])
    elif op in ('door','finish'):
        rid=d['rid']
        row=db.execute('select details from runs where rid=? and project=? and ended is null',(rid,p)).fetchone()
        if not row: raise Conflict()
        info=json.loads(row[0])
        if op=='door':
            info['doors'].append(now)
            event(f'Run #{rid} · Door closed')
        else:
            final=d.get('final')
            if final is not None:
                check(info['initial'] is not None)
                numeric(final,info['tare'],100000)
            info['final']=final
            event(f'Run #{rid} finished · '+info['name'])
        db.execute('update runs set ended=?,details=? where rid=?',
                   (now if op=='finish' else None,json.dumps(info),rid))
    else: raise ValueError()
    return dict(saved=True)

def analyze(db,p,rid,start,end,details,stamp):
    d=json.loads(details)
    stop=end or stamp
    def samples(node):
        return db.execute("""select ts,t,h,ah,serial from samples where project=? and id=?
                and ts between ? and ? order by ts,sid""",(p,node,start,stop))
    # Match each inside sample at most once with the nearest room reading within 5 s.
    room=iter(samples(d['room']))
    left,right=None,next(room,None)
    count=pairs=gaps=0
    delta_h=delta_a=0
    first=last=peak=low=None
    doors=d['doors']
    recovered=[None]*len(doors)
    index=-1
    swapped=False
    for row in samples(d['inside']):
        ts,t,h,a,sn=row
        if first is None: first=row
        if last and ts-last[0]>35: gaps+=1
        count+=1
        last=row
        peak=max(peak,h) if peak is not None else h
        low=min(low,h) if low is not None else h
        while index+1<len(doors) and ts>=doors[index+1]: index+=1
        if index>=0 and recovered[index] is None and h<=d['goal']:
            recovered[index]=round(ts-doors[index],2)
        while right and right[0]<ts:
            left,right=right,next(room,None)
        ref=min((v for v in (left,right) if v),key=lambda v:abs(ts-v[0]),default=None)
        if ref and abs(ts-ref[0])<=5:
            pairs+=1
            delta_h+=h-ref[2]
            delta_a+=a-ref[3]
            if d['devices'].get(d['room']) not in (None,ref[4]): swapped=True
        if d['devices'][d['inside']] not in (None,sn): swapped=True
    hours=(last[0]-first[0])/3600 if count else 0
    gain=None if d.get('final') is None else round(d['final']-d['initial'],3)
    return dict(**d,rid=rid,started=start,ended=end,count=count,pairs=pairs,gaps=gaps,swapped=swapped,
                first=first,last=last,high=peak,low=low,gain=gain,recovered=recovered,
                rate=round((last[3]-first[3])/hours,4) if hours>=1/6 else None,
                deltaH=round(delta_h/pairs,3) if pairs else None,deltaA=round(delta_a/pairs,3) if pairs else None)

def report(db,p,stamp,alerts_only=False):
    runs=[] if alerts_only else [analyze(db,p,*row,stamp) for row in db.execute(
        'select rid,started,ended,details from runs where project=? order by rid desc limit 12',(p,))]
    return dict(runs=runs,alerts=records(db,'select * from alerts where project=? order by ack is null desc,aid desc limit 100',(p,)),
                profiles=records(db,'select * from profiles order by pid desc limit 100'))

def sendfile(api,f,kind):
    f.seek(0)
    api.reply(b'',kind)
    shutil.copyfileobj(f,api.wfile)

def backup(api,db):
    with tempfile.TemporaryDirectory() as folder:
        path=Path(folder)/'tabby.db'
        with closing(sqlite3.connect(path)) as copy:
            db.backup(copy,pages=512)
            if copy.execute('pragma quick_check').fetchone()!=('ok',): raise sqlite3.DatabaseError()
        with path.open('rb') as stream:
            sendfile(api,stream,'application/octet-stream')

def bundle(api,db,p,start,end):
    with tempfile.TemporaryFile() as tmp:
        with zipfile.ZipFile(tmp,'w',compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr('window.json',json.dumps(dict(project=p,start=start,end=end,units='UTC epoch seconds, C, %RH, g/m3')))
            for table,field in [('samples','ts'),('events','ts'),('faults','ts'),('alerts','opened'),('runs','started')]:
                cond='ts between ? and ?' if field=='ts' else field+'<=? and coalesce('+('closed' if table=='alerts' else 'ended')+',?)>=?'
                args=(p,start,end) if field=='ts' else (p,end,end,start)
                cur=db.execute(f'select * from {table} where project=? and {cond} order by '+field,args)
                with z.open(table+'.csv','w',force_zip64=True) as raw,io.TextIOWrapper(raw,encoding='utf-8',newline='') as stream:
                    out=csv.writer(stream)
                    out.writerow([x[0] for x in cur.description])
                    for row in cur:
                        out.writerow(["'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v for v in row])
        sendfile(api,tmp,'application/zip')
