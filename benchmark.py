"""Optional workload. Builds a disposable test database, using ~3 GiB of disk at 30 days."""
import os,time,tempfile,sqlite3,threading,math,json,statistics,concurrent.futures
from urllib.request import Request,urlopen
from playwright.sync_api import sync_playwright
tmp=tempfile.TemporaryDirectory()
os.environ.update(DB=tmp.name+'/test.db',SENSOR_KEY='x'*32)
import server
class Quiet(server.API):
    def log_message(self,*args): pass
http=server.ThreadingHTTPServer(('127.0.0.1',0),Quiet)
threading.Thread(target=http.serve_forever,daemon=True).start()
url='http://127.0.0.1:%d'%http.server_port
days=int(os.getenv('DAYS',1))
end=int(time.time())-3600
with server.closing(sqlite3.connect(server.DB)) as db:
    for i in range(4):
        for day in range(days):
            with db:
                db.execute("""with recursive c(n) as (select 1 union all select n+1 from c where n<43200)
                  insert into samples(id,ts,t,h,ah,signal,project,board,serial,model,boot,seq,received)
                  select ?,?+2*n,22.13+(n%19)/100.,17.45+(n%13)/100.,3.42+(n%13)/1000.,-55,1,
                         ?,'11111111','SHT41','ABCDEF0000000000',?+n,?+2*n from c""",
                  ('Past'+str(i),end-(day+1)*86400,'%08X'%(50+i),day*43200,end-(day+1)*86400))
        print(i,'loaded',flush=True)
print(days*172800,'historical rows',round(os.stat(server.DB).st_size/1048576,2),'MiB')
def fetch(path):
    t=time.monotonic()
    with urlopen(url+path+'?seconds=2592000&end='+str(end),timeout=180) as r:
        if path=='/data':
            d=json.load(r)
            assert sum(row[5] for node in d['nodes'].values() for row in node['rows'])==days*172800
        else:
            total=0
            while part:=r.read(262144): total+=part.count(b'\n')
            assert total==days*172800+1
    return round(time.monotonic()-t,3)
print('Month fetch (s)',[fetch('/data') for _ in range(3)])
with sync_playwright() as pw,concurrent.futures.ThreadPoolExecutor(2) as pool:
    b=pw.chromium.launch(executable_path=os.getenv('CHROME'),args=['--no-sandbox'])
    pages=[b.new_page() for _ in range(2)]
    for page in pages:
        page.goto(url)
        page.wait_for_function('!!data&&streamUp')
        page.check('#range input[value="900"]')
        page.wait_for_function('data?.step===1')
        page.evaluate("""()=>{
          window.cardsSeen={};window.graphSeen={};
          new MutationObserver(()=>{for(const c of document.querySelectorAll('#cards article')){
            const k=c.querySelector('h3').innerText+'-'+Number(c.querySelector('strong').innerText)
            cardsSeen[k]??=Date.now()
          }}).observe(document.querySelector('#cards'),{childList:true});
          const orig=draw;draw=function(){orig();if(data)for(const [id,v] of Object.entries(data.nodes)){
              const k=id+'-'+v.rows.at(-1)[2]
              if(!graphSeen[k])requestAnimationFrame(()=>requestAnimationFrame(()=>{graphSeen[k]??=Date.now()}))
          }}
        }""")
    export=pool.submit(fetch,'/log.csv')
    start=time.monotonic()
    times={}
    for j in range(48):
        time.sleep(max(0,start+j*.5-time.monotonic()))
        if j==2: month=pool.submit(fetch,'/data')
        i=j%4
        d=dict(id='Node'+str(i),h=20+j,t=21,signal=-55,board='%08X'%(10+i),serial='ABCDEF00',boot='0000000000000001',seq=j+1)
        times[d['id']+'-'+str(d['h'])]=time.time()*1000
        with urlopen(Request(url+'/sample',json.dumps(d).encode(),{'X-Key':'x'*32})) as r: assert r.status==200
    pages[0].wait_for_timeout(1200)
    for pg in pages:
        for label,seen in zip(['Card','Chart (2 frames)'],pg.evaluate('[cardsSeen,graphSeen]'),strict=True):
            elapsed=sorted(seen[k]-t for k,t in times.items() if k in seen)
            print(label,len(elapsed),'ms median/p95/max',*[round(v,1) for v in (statistics.median(elapsed),elapsed[math.ceil(len(elapsed)*.95)-1],max(elapsed))],flush=True)
    b.close()
    print('Concurrent month and CSV (s)',month.result(),export.result())
http.shutdown()
