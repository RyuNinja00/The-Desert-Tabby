"""Schema upgrade, exact log, and disposable time summaries. All times UTC epoch seconds."""
import json, math, re

def migrate(db):
    if db.execute('pragma user_version').fetchone()[0]>26:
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
    create table if not exists rules(sensor text primary key,limit_rh real,timeout integer);
    create table if not exists alerts(aid integer primary key,project integer,sensor text,kind text,
       opened real,peak real,closed real,ack real);
    create index if not exists unread on alerts(project,aid) where ack is null;
    create index if not exists project_alerts on alerts(project,aid);
    create index if not exists outstanding on alerts(sensor,kind,closed);
    create table if not exists archived(kind text,name text,primary key(kind,name));
    create table if not exists profiles(pid integer primary key,sensor text,serial text,ts real,dt real,dh real,note text);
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
    db.execute('pragma user_version=26')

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


def receive(db,d,ip,stamp,multiplexed=False):
    n,r=d['id'],d['signal']
    check(re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]{0,31}',n))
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
        fresh=i==len(frames)-1 and (not previous or previous[0]<=ts)
        if valid:
            numeric(t,-40,125)
            numeric(h,0,100)
            db.execute("""insert into samples(id,ts,t,h,ah,signal,project,board,serial,model,boot,seq,received)
                       values(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                       (n,ts,t,h,absolute(t,h),r if not ms or r==0 else None,p,board,serial,model,boot,number,stamp))
        else:
            db.execute('insert into faults values(?,?,?,?,?,?)',(board,boot,number,ts,n,p))
        if fresh and board:
            db.execute('insert or replace into boards values(?,?,?,?,?,?,?)',(board,n,serial,valid,ip,r,ts))
            db.execute('insert or replace into board_models values(?,?)',(board,model))
            db.execute('insert or replace into diagnostics values(?,?)',(board,json.dumps(diag)))
        if not enabled(db,n,p): continue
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
