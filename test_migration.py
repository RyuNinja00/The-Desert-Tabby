from pathlib import Path
import tempfile,os,sqlite3,sys,importlib
sys.path.insert(0,os.getcwd())
with tempfile.TemporaryDirectory() as d:
 os.environ.update(DB=d+'/old.db',SENSOR_KEY='z'*32)
 with sqlite3.connect(os.environ['DB']) as db:
  db.executescript("""
  create table samples(id text,ts integer,t real,h real,ah real,signal integer,primary key(id,ts)) without rowid;
  insert into samples values ('BT',100,21,21,4,-50);
  create table events(id integer primary key,ts integer,note text);
  insert into events(ts,note) values(100,'Door');
  """)
  import server
  for i in range(2):
   data=server.history(db,1,200,1,server.latest(db),1)
   assert data['events']==[(100,'Door')] and data['nodes']['BT']['rows'][0][2]==21
   assert not server.history(db,1,200,1,server.latest(db),2)['nodes']
   if i==0:
    assert server.change(db,dict(action='create',name='Cabinet',sensors=['BT'],revision=1))[0]==2
    db.commit()
    importlib.reload(server)
   assert server.config(db)['owners']['BT']==2
 print('v1.1 migration and restart passed')
