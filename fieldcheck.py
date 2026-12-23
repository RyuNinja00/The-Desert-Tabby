"""Timed per-project checks of sample continuity. No polling jobs or duplicate sample store."""
import json
import math
from storage import check, enabled, owner


def active(db, stamp):
    return {p: dict(cid=cid, start=start, end=end, sensors=json.loads(spec))
            for cid,p,start,end,spec in db.execute(
                'select cid,project,started,deadline,spec from checks where stopped is null and deadline>?',
                (stamp,))}


def start(db, project, spec, duration, now):
    check(type(duration) is int and duration in (900,3600,21600,86400),'Choose one of the listed durations.')
    check(isinstance(spec,dict) and 1<=len(spec)<=32,'Select between 1 and 32 sensors.')
    for name,period in spec.items():
        check(type(period) is int and period in (1,2,5,10))
        check(owner(db,name,now)==project and enabled(db,name,project),f'{name} is not in this project any more.')
        check(any(db.execute('select 1 from '+table+' where '+col+'=? limit 1',(name,)).fetchone()
                  for table,col in [('owners','sensor'),('boards','name'),('samples','id')]))
    return db.execute('insert into checks(project,started,deadline,spec) values(?,?,?,?)',
                      (project,now,now+duration,json.dumps(spec))).lastrowid


def integrity(db, project, name, period, start, end):
    # Half-open windows let two adjacent checks account for a boundary exactly once.
    args=(project,name,start,end)
    source=' where project=? and id=? and ts>=? and ts<?'
    length=max(0,end-start)
    expected=math.floor(length/period+0.5)
    rows=db.execute('select ts,board,boot,seq,serial,received from samples'+source+' order by ts,sid',args)
    sequences={}
    chips=set()
    probes=set()
    good=bad=delayed=unknown=0
    prev=start
    longest=0
    delay=0
    first=None
    def account(board,boot,seq):
        nonlocal unknown
        if board: chips.add(board)
        if not (board and boot and seq):
            unknown+=1
            return
        # The ingestion transaction de-duplicates (board, boot, seq) across both tables.
        key=(board,boot)
        low,high,n=sequences.get(key,(seq,seq,0))
        sequences[key]=(min(low,seq),max(high,seq),n+1)

    for ts,board,boot,seq,sn,received in rows:
        account(board,boot,seq)
        if sn and sn!='00000000': probes.add(sn)
        if first is None: first=ts
        good+=1
        longest=max(longest,ts-prev)
        prev=ts
        if received and received-ts>=period:
            delayed+=1
            delay=max(delay,received-ts)
    longest=max(longest,end-prev)
    for board,boot,seq in db.execute('select board,boot,seq from faults'+source,args):
        account(board,boot,seq)
        bad+=1
    # The 2.2 USB bridge assigns a random replay identity to each unnumbered
    # frame. A series consisting only of independent sequence-1 frames cannot
    # distinguish that legacy stream from a repeatedly resetting controller.
    if len(sequences)>1 and all(hi==1 for _,hi,_ in sequences.values()):
        unknown+=len(sequences)
        sequences.clear()
    missing=sum(hi-lo+1-n for lo,hi,n in sequences.values())
    boots={}
    for chip,boot in sequences:
        boots[chip]=boots.get(chip,0)+1
    restarts=sum(n-1 for n in boots.values())
    issues=[]
    if not good: issues.append('No valid samples')
    if bad: issues.append('Probe faults')
    if missing: issues.append('Sequence gaps')
    if restarts: issues.append('Board restarted')
    if len(chips)>1: issues.append('Multiple boards')
    if len(probes)>1: issues.append('Probe changed')
    if longest>period*2.5: issues.append('Long gap')
    if abs(good+bad-expected)>max(1,expected*.01): issues.append('Check sampling interval')
    if unknown: issues.append('Incomplete sequence metadata')
    return dict(name=name,period=period,expected=expected,valid=good,faults=bad,
                missing=missing if sequences else None,restarts=restarts if sequences else None,
                delayed=delayed,maxDelay=round(delay,3),longest=round(longest,3),
                meanInterval=round((prev-first)/(good-1),3) if good>1 else None,
                boards=sorted(chips),serials=sorted(probes),issues=issues)


def report(db, project, cid, now):
    history=[dict(cid=k,start=a,deadline=b,stopped=c) for k,a,b,c in db.execute(
        'select cid,started,deadline,stopped from checks where project=? order by cid desc limit 50',
        (project,))]
    if not history: return None if cid else {'history':[]}
    if not cid: cid=history[0]['cid']
    row=db.execute('select started,deadline,stopped,spec from checks where cid=? and project=?',
                   (cid,project)).fetchone()
    if not row: return None
    start,deadline,stopped,spec=row
    end=max(start,min(now,deadline,stopped if stopped is not None else deadline))
    results=[integrity(db,project,n,p,start,end) for n,p in json.loads(spec).items()]
    status='Stopped early' if stopped is not None else 'Running' if now<deadline else 'Complete'
    return dict(history=history,cid=cid,project=project,start=start,end=end,deadline=deadline,
                status=status,sensors=results)
