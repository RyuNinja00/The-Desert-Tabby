"""Operator actions, reproducible enclosure tests and portable exports."""
from contextlib import closing
from pathlib import Path
from decimal import Decimal, ROUND_HALF_UP
from math import fsum
import csv, io, json, os, shutil, sqlite3, tempfile, zipfile
import fieldcheck, storage
from storage import check,numeric,owner,enabled

class Conflict(Exception):
    """The request is valid but does not fit the current state. The message is shown to the operator."""
    status=409
    def __init__(self,message='Something changed since this page loaded. Reopen it and try again.'):
        super().__init__(message)

class NameTaken(Conflict):
    status=422

def text(value,length=80):
    check(isinstance(value,str) and value.isprintable() and len(value.strip())<=length)
    return value.strip()

def records(db,query,args=()):
    cur=db.execute(query,args)
    keys=[x[0] for x in cur.description]
    return [dict(zip(keys,row,strict=True)) for row in cur]

def brief(db):
    open_runs={p:dict(json.loads(raw),rid=rid,started=start) for rid,p,start,raw in
               db.execute('select rid,project,started,details from runs where ended is null')}
    return dict(
        experiments=open_runs,
        unread=dict(db.execute('select project,count(*) from alerts where ack is null group by project')),
        alerts=records(db,'select * from alerts where ack is null order by aid desc limit 30'),
        profiles=current_profiles(db),
        running={p:r['rid'] for p,r in open_runs.items()})

def current_profiles(db):
    current={}
    for row in records(db,"""select * from profiles where pid in
            (select max(pid) from profiles group by sensor,serial) order by pid desc"""):
        n=row['sensor']
        if n not in current or row['serial']==serial(db,n):
            current[n]=row
    return current

def known(db,n):
    check(isinstance(n,str) and any(db.execute('select 1 from '+t+' where '+c+'=? limit 1',(n,)).fetchone()
        for t,c in [('owners','sensor'),('boards','name'),('samples','id')]))

def serial(db,n):
    r=db.execute('select serial from boards where name=? order by ts desc limit 1',(n,)).fetchone()
    return r[0] if r else None

def whole(value):
    check(type(value) is int and 0<value<2**63)
    return value

def note(value):
    check(isinstance(value,str) and 1<=len(value.strip())<=140,'Enter a note of 1 to 140 characters.')
    return value.strip()

def moment(value,now):
    # Notes can describe the past. A future time would sit outside every chart window.
    check(type(value) in (int,float) and 0<value<=now,'Choose a time that is not in the future.')
    return value

def busy(db,now,sensors=(),project=None,keep=None):
    """Refuse to move or hide probes that a running check or experiment depends on."""
    def used(p,names): return p==project or (p!=keep and set(sensors).intersection(names))
    for p,trial in fieldcheck.active(db,now).items():
        if used(p,trial['sensors']): raise Conflict('A sensor check is using this. Stop the check first.')
    for p,raw in db.execute('select project,details from runs where ended is null'):
        run=json.loads(raw)
        if used(p,(run['inside'],run['room'])):
            raise Conflict(f"The experiment \u201c{run['name']}\u201d is using this. Finish it first.")

WINDOWS=(900,3600,21600,43200,86400,604800,2592000)

def comparison(db,p,end,seconds,refs,names):
    """Compare raw probe means with equal weight per reference, then per shared time slot."""
    check(type(seconds) is int and seconds in WINDOWS)
    check(isinstance(names,list) and 1<=len(names)<=64 and all(isinstance(n,str) for n in names))
    check(isinstance(refs,list) and refs and all(isinstance(n,str) for n in refs))
    check(len(set(names))==len(names) and len(set(refs))==len(refs) and set(refs)<=set(names))
    width=max(60,seconds//720)
    bins={}
    start=end-seconds
    for n in names:
        known(db,n)
        bins[n]={int(row[0]//width):row[1:3] for row in storage.rows(db,n,p,start,end,width)}
    # Never substitute a smaller reference group when one probe drops out.
    shared=sorted(set.intersection(*(set(bins[n]) for n in refs)))
    base={i:tuple(fsum(bins[n][i][axis] for n in refs)/len(refs) for axis in (0,1)) for i in shared}
    rows={}
    for n,b in bins.items():
        pairs=[i for i in shared if i in b]
        sn=serial(db,n)
        prev=db.execute("""select pid,dt,dh from profiles where sensor=? and serial=?
                           order by pid desc limit 1""",(n,sn)).fetchone() or (0,0,0)
        def delta(axis):
            if len(pairs)<5: return None
            mean=fsum(base[i][axis]-b[i][axis] for i in pairs)/len(pairs)
            # Remove floating-point noise at half a hundredth so opposite offsets stay symmetric.
            return float(Decimal(str(round(mean,9))).quantize(Decimal('.01'),rounding=ROUND_HALF_UP))
        rows[n]=dict(serial=sn,pid=prev[0],oldT=prev[1],oldH=prev[2],pairs=len(pairs),dt=delta(0),dh=delta(1))
    return dict(project=p,seconds=seconds,end=end,width=width,refs=refs,rows=rows)

def save_profile(db,p,n,sn,dt,dh,source,now):
    numeric(dt,-10,10)
    numeric(dh,-30,30)
    pid=db.execute('insert into profiles(sensor,serial,ts,dt,dh,note) values(?,?,?,?,?,?)',
                   (n,sn,now,dt,dh,source)).lastrowid
    storage.check_limit(db,n,p,sn,now,(pid,dt,dh))
    return pid

def calibrate(db,p,d,now):
    # Re-read the pinned raw window inside the writer transaction. Never take client offsets on trust.
    view=d['preview']
    check(isinstance(view,dict) and isinstance(view['rows'],dict))
    names=list(view['rows'])
    targets=d['targets']
    check(isinstance(targets,list) and targets and all(isinstance(n,str) and n in names for n in targets))
    check(len(set(targets))==len(targets))
    axes=d['axes']
    check(axes in ('t','h','th'))
    checked=comparison(db,p,moment(view['end'],now),view['seconds'],view['refs'],names)
    if view!=checked:
        raise Conflict('The comparison changed. Refresh the comparison and review the offsets again.')
    refs=checked['refs']
    involved=set(refs+targets)
    seen=set()
    for n in involved:
        row=checked['rows'][n]
        sn=row['serial']
        if owner(db,n,now)!=p or not enabled(db,n,p):
            raise Conflict('A selected sensor was moved or archived. Refresh the comparison.')
        if not sn or sn=='00000000' or sn in seen:
            raise Conflict('Choose distinct probes with known serial numbers.')
        seen.add(sn)
        check(row['pairs']>=5,'Each selected sensor needs at least five intervals with every reference.')
        if db.execute("""select 1 from samples where project=? and id=? and ts between ? and ?
                         and serial is not ? limit 1""",(p,n,view['end']-view['seconds'],view['end'],sn)).fetchone():
            raise Conflict('A probe changed during this window. Choose a shorter interval with the same serial.')
    note=text(d.get('note',''))
    source=note or f"Reference mean · {len(refs)} selected · {checked['seconds']//60} min"
    applied={}
    for n in targets:
        row=checked['rows'][n]
        dt=row['dt'] if 't' in axes else row['oldT']
        dh=row['dh'] if 'h' in axes else row['oldH']
        applied[n]=save_profile(db,p,n,row['serial'],dt,dh,source,now)
    record=dict(preview=checked,axes=axes,applied=applied,note=source)
    batch=db.execute('insert into calibrations(project,ts,details) values(?,?,?)',
                     (p,now,json.dumps(record,separators=(',',':')))).lastrowid
    message=f"Calibration #{batch} · {len(applied)} probes · {len(refs)} references · {source}"
    db.execute('insert into events(ts,note,project) values(?,?,?)',(now,message[:140],p))
    return dict(saved=True,batch=batch,applied=applied)

def control(db,d,now):
    op=d['op']
    p=d.get('project',1)
    check(type(p) is int and db.execute('select 1 from projects where id=?',(p,)).fetchone())
    n=d.get('sensor')
    if op in ('rule','profile','start'):
        known(db,n)
        if owner(db,n,now)!=p or not enabled(db,n,p): raise Conflict(f'{n} was moved or archived. Reopen this page.')
    def event(note):
        db.execute('insert into events(ts,note,project) values(?,?,?)',(now,note,p))
    if op=='calibrate': return calibrate(db,p,d,now)
    if op=='checkStart':
        if p in fieldcheck.active(db,now): raise Conflict('A sensor check is already running in this project.')
        cid=fieldcheck.start(db,p,d['sensors'],d['duration'],now)
        return dict(saved=True,cid=cid)
    elif op=='checkStop':
        if not db.execute('''update checks set stopped=? where cid=? and project=? and
                             stopped is null and started<=? and deadline>?''',(now,whole(d['cid']),p,now,now)).rowcount:
            raise Conflict('That check has already ended.')
    elif op=='ack':
        check(db.execute('update alerts set ack=? where aid=? and project=?',(now,whole(d['aid']),p)).rowcount,
              'That alert no longer exists.')
    elif op=='ackAll':
        # Stop at the newest alert the operator could see, so a later one is never marked read unseen.
        db.execute('update alerts set ack=? where project=? and ack is null and aid<=?',(now,p,whole(d['upto'])))
    elif op=='noteEdit':
        if not db.execute('update events set note=?,ts=? where id=? and project=?',
                          (note(d['note']),moment(d['ts'],now),whole(d['id']),p)).rowcount:
            raise Conflict('That note no longer exists.')
    elif op=='noteDelete':
        if not db.execute('delete from events where id=? and project=?',(whole(d['id']),p)).rowcount:
            raise Conflict('That note no longer exists.')
    elif op=='rule':
        rh=d['rh']
        if rh is not None: numeric(rh,0,100)
        check(d['timeout'] in (15,35,60,180),'Choose one of the listed offline times.')
        db.execute('insert or replace into rules values(?,?,?)',(n,rh,d['timeout']))
        db.execute("update alerts set closed=? where sensor=? and closed is null and kind='High RH'",(now,n))
    elif op=='archive':
        kind=d['kind']
        check(kind in ('project','sensor') and type(d['hide']) is bool)
        if kind=='sensor': known(db,n)
        else:
            check(p!=1,'The first project receives new boards and cannot be archived.')
            n=str(p)
        if d['hide']:
            busy(db,now,project=p) if kind=='project' else busy(db,now,[n])
            db.execute('insert into archived values(?,?)',(kind,n))
            field='project' if kind=='project' else 'sensor'
            db.execute('update alerts set closed=? where '+field+'=? and closed is null',(now,n))
        else:
            check(db.execute('delete from archived where kind=? and name=?',(kind,n)).rowcount)
        db.execute('update revision set version=version+1')
    elif op=='profile':
        sn=serial(db,n)
        if not sn or sn=='00000000' or sn!=d['serial']:
            raise Conflict('The probe on this board changed. Reopen this page and check its serial.')
        dt=numeric(d['dt'],-10,10)
        dh=numeric(d['dh'],-30,30)
        source=text(d['note'])
        check(source,'Describe the reference and conditions.')
        save_profile(db,p,n,sn,dt,dh,source,now)
        event(f'{n} · calibration {sn} · {dt:+} °C · {dh:+} RH points')
    elif op=='start':
        room=d.get('room') or ''
        if room:
            known(db,room)
            check(n!=room and owner(db,room,now)==p and enabled(db,room,p),'Choose a different room sensor from this project.')
        info=dict(inside=n,room=room,name=text(d['name']),batch=text(d['batch']),
             goal=numeric(d['goal'],0,100),tare=numeric(d['tare'],0,100000),initial=d.get('initial'),
             setup=text(d['setup'],160),doors=[],devices={k:serial(db,k) for k in (n,room) if k})
        check(info['name'],'Name this experiment.')
        if info['initial'] is not None:
            numeric(info['initial'],info['tare'],100000)
            check(info['batch'],'Enter a batch or basket ID for the weighing.')
        if db.execute('select 1 from runs where project=? and ended is null',(p,)).fetchone():
            raise Conflict('An experiment is already running in this project. Finish it first.')
        rid=db.execute('insert into runs(project,started,details) values(?,?,?)',(p,now,json.dumps(info))).lastrowid
        event(f"Run #{rid} started · "+info['name'])
    elif op in ('door','finish'):
        rid=whole(d['rid'])
        row=db.execute('select details from runs where rid=? and project=? and ended is null',(rid,p)).fetchone()
        if not row: raise Conflict('That experiment has already finished.')
        info=json.loads(row[0])
        if op=='door':
            info['doors'].append(now)
            event(f'Run #{rid} · Door closed')
        else:
            final=d.get('final')
            if final is not None:
                check(info['initial'] is not None,'This run has no starting weight to compare with.')
                numeric(final,info['tare'],100000)
            info['final']=final
            event(f'Run #{rid} finished · '+info['name'])
        db.execute('update runs set ended=?,details=? where rid=?',
                   (now if op=='finish' else None,json.dumps(info),rid))
    else: raise ValueError('Unknown operation')
    return dict(saved=True)

def analyze(db,p,rid,start,end,details,stamp):
    d=json.loads(details)
    stop=end or stamp
    offsets=storage.profiles(db)
    def samples(node):
        return storage.readings(db,p,node,start,stop,offsets)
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
    size=f.seek(0,os.SEEK_END)
    f.seek(0)
    api.reply(b'',kind,size)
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
            offsets=storage.profiles(db)
            history=records(db,"""select * from profiles where sensor in
                (select distinct id from samples where project=? and ts between ? and ?) order by pid""",(p,start,end))
            batches=[dict(batch=b,ts=t,**json.loads(detail)) for b,t,detail in
                     db.execute('select batch,ts,details from calibrations where project=? order by batch',(p,))]
            z.writestr('window.json',json.dumps(dict(project=p,start=start,end=end,units='UTC epoch seconds, C, %RH, g/m3',
                samples='raw',profiles=history,calibrations=batches)))
            with z.open('calibrated.csv','w',force_zip64=True) as raw,io.TextIOWrapper(raw,encoding='utf-8',newline='') as stream:
                out=csv.writer(stream)
                out.writerow(['sid','id','ts','t','h','ah','serial','profile_id'])
                for sid,n,ts,t,h,a,sn in db.execute("""select sid,id,ts,t,h,ah,serial from samples
                        where project=? and ts between ? and ? order by ts,sid""",(p,start,end)):
                    profile=offsets.get((n,sn))
                    out.writerow([sid,n,ts,*storage.correct(profile,t,h,a),sn,profile[0] if profile else None])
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
