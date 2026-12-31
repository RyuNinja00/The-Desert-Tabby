"""Schema upgrade, exact log, and disposable time summaries. All times UTC epoch seconds."""
import json, math, re, threading
from collections import OrderedDict

def migrate(db):
    if db.execute('pragma user_version').fetchone()[0]>29:
        raise RuntimeError('Database is newer than this collector')
    legacy = 'sid' not in [r[1] for r in db.execute('pragma table_info(samples)')]
    if legacy:
        db.execute('alter table samples rename to legacy_samples')
    for sql in """
    create table if not exists samples(sid integer primary key,id text not null,ts real not null,
      t real,h real,ah real,signal integer,project integer not null default 1,
      board text,serial text,model text,boot text,seq integer,received real);
    create index if not exists timeline on samples(id,ts,sid);
    create index if not exists trace on samples(project,id,ts,sid);
    create unique index if not exists identity on samples(board,boot,seq) where boot is not null;
    create table if not exists faults(board text,boot text,seq integer,ts real,id text,project integer,unique(board,boot,seq));
    create index if not exists fault_trace on faults(project,id,ts);
    create table if not exists checks(cid integer primary key, project integer not null, started real not null,
      deadline real not null, stopped real, spec text not null);
    create index if not exists check_history on checks(project,cid);
    create index if not exists check_deadline on checks(deadline) where stopped is null;
    create table if not exists assignments(sensor text,ts real,project integer,primary key(sensor,ts));
    create table if not exists diagnostics(board text primary key,details text);
    create table if not exists muxes(chip text primary key,state text not null);
    create table if not exists identities(sensor text primary key,label text not null,model text);
    create table if not exists rules(sensor text primary key,limit_rh real,timeout integer);
    create table if not exists alerts(aid integer primary key,project integer,sensor text,kind text,
       opened real,peak real,closed real,ack real);
    create index if not exists unread on alerts(project,aid) where ack is null;
    create index if not exists project_alerts on alerts(project,aid);
    create index if not exists outstanding on alerts(sensor,kind,closed);
    create table if not exists archived(kind text,name text,primary key(kind,name));
    create table if not exists profiles(pid integer primary key,sensor text,serial text,ts real,dt real,dh real,note text);
    create index if not exists probe_profiles on profiles(sensor,serial,pid);
    create table if not exists calibrations(batch integer primary key,project integer,ts real,details text);
    create table if not exists runs(rid integer primary key,project integer,started real,ended real,details text);
    create unique index if not exists one_run on runs(project) where ended is null;
    create table if not exists bins(project integer,id text,width integer,b integer,
       first real,last real,n integer,st real,sh real,sa real,t0 real,t1 real,h0 real,h1 real,a0 real,a1 real,
       primary key(project,id,width,b)) without rowid;
    """.split(';'):
        if sql.strip(): db.execute(sql)
    for width in (30,600):
        db.execute(f"""create trigger if not exists roll{width} after insert on samples begin
            insert into bins values(new.project,new.id,{width},cast(new.ts/{width} as integer)*{width},
              new.ts,new.ts,1,new.t,new.h,new.ah,new.t,new.t,new.h,new.h,new.ah,new.ah)
            on conflict(project,id,width,b) do update set
              first=min(first,new.ts),last=max(last,new.ts),n=n+1,st=st+new.t,sh=sh+new.h,sa=sa+new.ah,
              t0=min(t0,new.t),t1=max(t1,new.t),h0=min(h0,new.h),h1=max(h1,new.h),
              a0=min(a0,new.ah),a1=max(a1,new.ah);
            end""")
    if legacy:
        db.execute('insert into samples(id,ts,t,h,ah,signal,project) select id,ts,t,h,ah,signal,project from legacy_samples')
        db.execute('drop table legacy_samples')
        db.execute('insert or ignore into assignments select sensor,0,project from owners')
    db.execute('pragma user_version=29')

def rows(db,name,project,start,end,step):
    # Whole bins use cached sums. Partial boundaries always come from the raw log.
    args=(project,name,start,end)
    if step==1:
        return db.execute("""select ts,t,h,ah,ts,1,t,t,h,h,ah,ah from samples
                   where project=? and id=? and ts between ? and ? order by ts,sid""",args).fetchall()
    width=600 if step%600==0 else 30
    lo=math.ceil(start/width)*width
    hi=math.floor(end/width)*width
    parts=[]
    if hi>lo:
        parts.append(f"""select first,last,n,st,sh,sa,t0,t1,h0,h1,a0,a1 from bins
                where project=? and id=? and width={width} and b>=? and b<?""")
        params=[project,name,lo,hi]
        spans=[('>=','<',start,lo),('>=','<=',hi,end)]
    else:
        params=[]
        spans=[('>=','<=',start,end)]
    for a,b,x,y in spans:
        parts.append(f"""select ts,ts,1,t,h,ah,t,t,h,h,ah,ah from samples
                    where project=? and id=? and ts{a}? and ts{b}?""")
        params.extend((project,name,x,y))
    return db.execute("""select max(last),round(sum(st)/sum(n),3),round(sum(sh)/sum(n),3),
        round(sum(sa)/sum(n),3),min(first),sum(n),min(t0),max(t1),min(h0),max(h1),min(a0),max(a1)
        from ("""+' union all '.join(parts)+""") group by cast(first/? as integer) order by 1""",
        (*params,step)).fetchall()

class Invalid(ValueError):
    """A rejected field. The message is safe to show to the operator."""

def check(value,message='Check the submitted fields.'):
    if not value: raise Invalid(message)

def numeric(x,lo,hi):
    check(type(x) in (int,float) and lo<=x<=hi,f'Enter a number from {lo:g} to {hi:g}.')
    return x

def absolute(t,h):
    return round(216.7*6.112*math.exp(17.62*t/(243.12+t))*h/100/(273.15+t),3)

def profiles(db):
    """Keep the newest correction for each physical probe, including replaced probes."""
    return {(n,sn):(pid,dt,dh) for n,sn,pid,dt,dh in db.execute("""
        select sensor,serial,pid,dt,dh from profiles
        where pid in (select max(pid) from profiles group by sensor,serial)""")
        if sn and sn!='00000000' and (dt or dh)}

def correct(profile,t,h,ah):
    if not profile: return t,h,ah
    _,dt,dh=profile
    t=round(t+dt,9)
    h=max(0.,min(100.,round(h+dh,9)))
    return t,h,absolute(t,h)

def readings(db,project,name,start,end,offsets):
    for ts,t,h,a,sn in db.execute("""select ts,t,h,ah,serial from samples where project=? and id=?
            and ts between ? and ? order by ts,sid""",(project,name,start,end)):
        yield ts,*correct(offsets.get((name,sn)),t,h,a),sn

# Values must be adjusted before averaging. Clipping RH, computing absolute humidity
# and replacing a probe are all nonlinear. Cache only complete, append-only buckets.
# A replay changes the raw count. A new calibration changes the profile keys.
_cache=OrderedDict()
_cache_lock=threading.Lock()

def adjusted_rows(db,name,project,start,end,step,offsets):
    relevant=tuple((sn,v) for (n,sn),v in offsets.items() if n==name)
    if not relevant: return rows(db,name,project,start,end,step)
    if step==1:
        return [(ts,t,h,a,ts,1,t,t,h,h,a,a) for ts,t,h,a,_ in readings(db,project,name,start,end,offsets)]
    path=db.execute('pragma database_list').fetchone()[2]
    result=[]
    for raw in rows(db,name,project,start,end,step):
        last,first,count=raw[0],raw[4],raw[5]
        slot=int(first//step)*step
        key=(path,project,name,relevant,step,first,last,count)
        cacheable=path and start<=slot and slot+step<=end
        if cacheable:
            with _cache_lock:
                if key in _cache:
                    result.append(_cache[key])
                    _cache.move_to_end(key)
                    continue
        # first and last are the actual in-window sample timestamps, even at partial edges.
        values=[v[1:4] for v in readings(db,project,name,first,last,offsets)]
        metrics=list(zip(*values))
        row=(last,*(round(sum(m)/count,3) for m in metrics),first,count,
             *(v for m in metrics for v in (min(m),max(m))))
        if cacheable:
            with _cache_lock:
                _cache[key]=row
                if len(_cache)>40000: _cache.popitem(last=False)
        result.append(row)
    return result

def check_limit(db,n,p,sn,stamp,profile):
    """Re-evaluate a live limit on a profile change. Leave closed episodes alone."""
    rule=db.execute('select limit_rh,timeout from rules where sensor=?',(n,)).fetchone()
    if not rule or rule[0] is None: return
    row=db.execute("""select ts,t,h,ah,serial from samples where id=? and project=?
        order by ts desc,sid desc limit 1""",(n,p)).fetchone()
    if not row or row[4]!=sn or stamp-row[0]>rule[1]: return
    h=correct(profile,*row[1:4])[1]
    episode(db,p,n,'High RH',stamp,humid(db,n,h,rule[0]),h)

def episode(db,p,n,kind,stamp,active,peak=None):
    row=db.execute('select aid,project from alerts where sensor=? and kind=? and closed is null',(n,kind)).fetchone()
    if row and (not active or p!=row[1]):
        db.execute('update alerts set closed=? where aid=?',(stamp,row[0]))
        row=None
    if active:
        if not row:
            db.execute('insert into alerts(project,sensor,kind,opened,peak) values(?,?,?,?,?)',(p,n,kind,stamp,peak))
        elif peak is not None:
            db.execute('update alerts set peak=max(peak,?) where aid=?',(peak,row[0]))

def owner(db,n,ts):
    r=db.execute('select project from assignments where sensor=? and ts<=? order by ts desc limit 1',(n,ts)).fetchone()
    return r[0] if r else 1

def enabled(db,n,p):
    return not db.execute("""select 1 from archived where (kind='sensor' and name=?) or
                        (kind='project' and name=?)""",(n,str(p))).fetchone()

def humid(db,n,h,limit):
    # Open above the limit, but close only once humidity is clearly below it. Without this
    # margin a reading that hovers at the limit opens a new alert every few seconds.
    if h>limit: return True
    margin=min(.5,limit*.1)
    return h>limit-margin and bool(db.execute(
        "select 1 from alerts where sensor=? and kind='High RH' and closed is null",(n,)).fetchone())

def watchdog(db,stamp,nodes,since=0):
    # since is when this collector started. Silence while it was not listening is not an outage.
    last_seen={n:v[0] for n,v in nodes.items()}
    for n,t in db.execute('select name,max(ts) from boards group by name'):
        last_seen[n]=max(t,last_seen.get(n,0))
    rules=dict(db.execute('select sensor,timeout from rules'))
    for n,last in last_seen.items():
        timeout=rules.get(n,35)
        p=owner(db,n,stamp)
        heard=max(last,since)
        if stamp-heard>timeout and enabled(db,n,p):
            episode(db,p,n,'Offline',heard+timeout,True)

def receive_channels(db,channels,ip,stamp):
    """Store a single sweep in the caller's transaction. Acknowledge by physical port."""
    check(isinstance(channels,list) and 1<=len(channels)<=8)
    names=set()
    ports=set()
    accepted=0
    for item in channels:
        check(isinstance(item,dict))
        board=item['board']
        check(re.fullmatch('[A-F0-9]{8}-[0-7]',board))
        check(board[:8]==channels[0]['board'][:8] and board not in ports)
        check(item['boot'] is not None and item['boot']==channels[0]['boot'])
        check(item['id'] not in names and item['sensor'] in ('SHT41','SHT45'))
        names.add(item['id'])
        ports.add(board)
        if receive(db,item,ip,stamp,multiplexed=True)==200:
            accepted |= 1 << int(board[-1])
    return {'accepted':accepted}


def receive_scan(db,data,ip,stamp):
    """Route each frame by its own serial, including queued frames from a previous occupant."""
    check(set(data)=={'mux','errors','channels'})
    address,errors,items=data['mux'],data['errors'],data['channels']
    check(type(address) is int and 0x70<=address<=0x77)
    check(type(errors) is int and 0<=errors<=255)
    check(isinstance(items,list) and len(items)==8 and all(isinstance(x,dict) for x in items))
    first=items[0]
    chip=first['board'][:8]
    controller=first.get('controller','esp32')
    check(controller in ('esp32','picow'))
    check(re.fullmatch('[A-F0-9]{8}',chip) and re.fullmatch('[A-F0-9]{16}',first['boot']))
    check(type(first['seq']) is int and 1<=first['seq']<=4294967295)
    ports=[]
    for port,d in enumerate(items):
        check(d.get('controller','esp32')==controller)
        check(d['board']==f'{chip}-{port}' and d['boot']==first['boot'] and d['seq']==first['seq'])
        check(d['sensor']=='SHT4x' and d['id']=='SHT-'+d['serial'])
        check(isinstance(d['history'],list) and len(d['history'])<=6)
        check(type(d['interval']) is int and d['interval'] in (1,2,5,10) and d['interval']==first['interval'])
        check(type(d['signal']) is int and -150<=d['signal']<=0)
        check(not errors & (1<<port) or not d['ok'])
        sn=d['serial']
        if sn!='00000000':
            check(sn not in ports,'A probe was seen twice. Check the multiplexer wiring.')
        ports.append(None if sn=='00000000' else sn)

    row=db.execute('select state from muxes where chip=?',(chip,)).fetchone()
    old=json.loads(row[0]) if row else {}
    same_boot=old.get('boot')==first['boot']
    newer=not same_boot or first['seq']>old['seq']
    last=old.get('last',[None]*8)
    replaced=old.get('replaced',[None]*8)
    models=dict(db.execute('select sensor,model from identities where model is not null'))
    for port,d in enumerate(items):
        # Every port advances its sequence on every sweep. A channel change therefore
        # preserves (controller + serial, boot, sequence) for deduplication and checks.
        frames=d['history']+[[d['seq'],0,d.get('t'),d.get('h'),d['serial'],d['ok']]]
        for i,(seq,ms,t,h,sn,valid) in enumerate(frames):
            queued=i<len(frames)-1
            check(type(seq) is int and 1<=seq<=d['seq'] and (not queued or seq<d['seq']))
            numeric(ms,1 if queued else 0,604800000)
            check(type(valid) is bool and re.fullmatch('[A-F0-9]{8}',sn))
            if sn=='00000000':
                check(not valid)
                continue
            name='SHT-'+sn
            item=dict(d,id=name,board=chip+'-'+sn,serial=sn,seq=seq,t=t,h=h,ok=valid,
                      age_ms=ms,history=[],sensor=models.get(name,'SHT4x'))
            status=receive(db,item,ip,stamp,multiplexed=True,port=port,recovered=queued or not newer)
            check(status==200,'This probe is already reporting through another controller.')
        if ports[port] and last[port]!=ports[port]:
            replaced[port]=last[port]
            last[port]=ports[port]
    if newer:
        # A moved probe's previous port becomes empty, even if it is later unplugged.
        last=[sn if not ports[i] and sn not in ports else ports[i] for i,sn in enumerate(last)]
        state=dict(chip=chip,controller=controller,address=address,ts=stamp,ip=ip,ports=ports,last=last,replaced=replaced,
                   errors=errors,boot=first['boot'],seq=first['seq'],interval=first['interval'])
        db.execute('insert or replace into muxes values(?,?)',(chip,json.dumps(state)))
    return {'accepted':255}


def receive(db,d,ip,stamp,multiplexed=False,port=None,recovered=False):
    n,r=d['id'],d['signal']
    check(re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]{0,31}',n))
    check(port is not None or not re.fullmatch('SHT-[A-F0-9]{8}',n),'This ID is reserved for automatic probes.')
    check(type(r) is int and -150<=r<=0)
    board,boot,seq=d.get('board'),d.get('boot'),d.get('seq')
    ok=d.get('ok',True)
    model=d.get('sensor','SHT4x')
    check(model in ('SHT41','SHT45','SHT4x'))
    sn=d.get('serial')
    check(type(ok) is bool)
    if board is not None or not ok or boot is not None:
        check((multiplexed or re.fullmatch('[A-F0-9]{8}',board)) and re.fullmatch('[A-F0-9]{8}',sn))
    else:
        check(sn is None)
    diag={}
    if boot is not None:
        check(re.fullmatch('[A-F0-9]{16}',boot))
        check(type(seq) is int and 1<=seq<=4294967295)
        for field in ('interval','queued','dropped','up'):
            v=d.get(field,0)
            check(type(v) is int and 0<=v<=4294967295)
            diag[field]=v
        check(re.fullmatch('[0-9.]{1,10}',d.get('fw','2.6')))
        diag.update(fw=d.get('fw','2.6'),boot=boot,seq=seq)
        if port is not None: diag['port']=port
    else:
        check(seq is None and not d.get('history'))
    age=numeric(d.get('age_ms',0),0,604800000)
    frames=d.get('history',[])
    check(isinstance(frames,list) and len(frames)<=6)
    frames=frames+[[seq,0,d.get('t'),d.get('h'),sn,ok]]
    other=db.execute('select 1 from boards where name=? and board is not ? and ts>=?',(n,board,stamp-45)).fetchone()
    if other:
        if not board: return 409
        db.execute('insert or replace into boards values(?,?,?,?,?,?,?)',(board,n,sn,False,ip,r,stamp))
        episode(db,owner(db,n,stamp),n,'Duplicate name',stamp,True)
        return 409
    previous=db.execute('select ts from boards where board=?',(board,)).fetchone()
    rule=db.execute('select limit_rh,timeout from rules where sensor=?',(n,)).fetchone() or (None,35)
    for i,(number,ms,t,h,serial,valid) in enumerate(frames):
        check(type(valid) is bool)
        numeric(ms,0,604800000)
        if board: check(re.fullmatch('[A-F0-9]{8}',serial))
        if boot:
            check(type(number) is int and 1<=number<=seq and (i==len(frames)-1 or number<seq and ms>0))
            if any(db.execute('select 1 from '+table+' where board=? and boot=? and seq=?',
                    (board,boot,number)).fetchone() for table in ('samples','faults')):
                continue
        ts=stamp-(ms+age)/1000
        p=owner(db,n,ts)
        fresh=not recovered and i==len(frames)-1 and (not previous or previous[0]<=ts)
        if valid:
            numeric(t,-40,125)
            numeric(h,0,100)
            db.execute("""insert into samples(id,ts,t,h,ah,signal,project,board,serial,model,boot,seq,received)
                       values(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                       (n,ts,t,h,absolute(t,h),r if (not ms and not recovered) or r==0 else None,p,board,serial,model,boot,number,stamp))
        else:
            db.execute('insert into faults values(?,?,?,?,?,?)',(board,boot,number,ts,n,p))
        if board and (fresh or (recovered and (not previous or previous[0]<ts))):
            db.execute('insert or replace into boards values(?,?,?,?,?,?,?)',(board,n,serial,valid,ip,r,ts))
            db.execute('insert or replace into board_models values(?,?)',(board,model))
            db.execute('insert or replace into diagnostics values(?,?)',(board,json.dumps(diag)))
        if not enabled(db,n,p): continue
        # Only the original sensor values go into samples and bins.
        if valid and rule[0] is not None and serial and serial!='00000000':
            profile=db.execute("""select pid,dt,dh from profiles where sensor=? and serial=?
                                    order by pid desc limit 1""",(n,serial)).fetchone()
            h=correct(profile,t,h,None)[1]
        high=valid and rule[0] is not None and h>rule[0]
        if fresh and age<=rule[1]*1000 and p==owner(db,n,stamp):
            for kind in ('Offline','Duplicate name'):
                episode(db,p,n,kind,stamp,False)
            episode(db,p,n,'Probe fault',stamp,not valid)
            if valid: episode(db,p,n,'High RH',stamp,rule[0] is not None and humid(db,n,h,rule[0]),h)
        elif high or not valid:
            db.execute('insert into alerts(project,sensor,kind,opened,peak,closed) values(?,?,?,?,?,?)',
                      (p,n,'Recovered high RH' if high else 'Recovered fault',ts,h if high else None,stamp))
    return 200
