"""Exercise the real WROOM sketch with a fake I2C bus, then POST its output to the logger."""
import json, os, shutil, sqlite3, struct, subprocess, tempfile, threading, zlib
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError

root=Path(__file__).resolve().parent
tmp=tempfile.TemporaryDirectory()
d=Path(tmp.name)
os.environ.update(DB=str(d/'readings.db'),SENSOR_KEY='f'*48)
import server

# Supply TEST_MUX_PROFILE from test_firmware.py's TEST_EXPORT folder to check browser bytes.
def preset():
    b=bytearray(512)
    b[:7]=b'TABBYA1'
    b[8:12]=b'Auto'
    b[423:428]=bytes([21,22,68,10,112])
    struct.pack_into('<I',b,508,zlib.crc32(b[:508]))
    return b

for f in ['TurtleNode.ino','telemetry.h']:
    shutil.copy(root/'TurtleNode'/f,d)
for f in ['WiFi.h','WiFiUdp.h','HTTPClient.h','esp_partition.h','esp_random.h']:
    (d/f).touch()
(d/'settings.h').write_text('#define TABBY_BUILDER 1\n')
(d/'Arduino.h').write_text(r"""
#include <cstdio>
#include <cstdint>
#include <cstring>
#include <cstddef>
#include <cassert>
#include <string>
#define ARDUINO_ARCH_ESP32 1
#define CONFIG_IDF_TARGET_ESP32 1
using String=std::string;
using IPAddress=uint32_t;
using esp_partition_t=int;
enum { ESP_OK, ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_ANY, WIFI_STA, WL_CONNECTED };
unsigned char flash[512];
int partition;
int *esp_partition_find_first(int,int,const char*){return &partition;}
int esp_partition_read(const int*,int off,void *dest,size_t len){
 assert(off+len<=sizeof flash);memcpy(dest,flash+off,len);return ESP_OK;
}
uint32_t ticks=0;
uint32_t millis(){return ticks;}
void delay(unsigned ms){ticks+=ms;}
unsigned esp_random(){return 123;}
struct {uint64_t getEfuseMac(){return 0xABCDEF120000ULL;}} ESP;
struct {void begin(int){} void println(const char*){} void printf(const char*,int){}} Serial;
struct {
 void persistent(bool){} void mode(int){} void setAutoReconnect(bool){}
 void begin(const char*,const char*){} int status(){return WL_CONNECTED;}
 int RSSI(){return -52;} int localIP(){return 1;} int subnetMask(){return -1;}
} WiFi;
struct WiFiClient {};
int response=200,mask=255;
struct HTTPClient {
 bool begin(WiFiClient&,String){return true;}
 void setTimeout(int){} void setConnectTimeout(int){}
 void addHeader(const char*,const char*){}
 int POST(uint8_t* bytes,size_t len){assert(strlen((char*)bytes)==len);puts((char*)bytes);return response;}
 String getString(){return "{\"accepted\":"+std::to_string(mask)+"}";}
 void end(){}
};
struct WiFiUDP {
 bool query=true;
 const char *text="TURTLELOG/2 0123456789abcdef";
 void stop(){} bool begin(int){return true;} int parsePacket(){return query?strlen(text):0;}
 int read(uint8_t *data,int){query=false;strcpy((char*)data,text);return strlen(text);}
 int remoteIP(){return 1;} int remotePort(){return 999;}
 bool beginPacket(int,int){return true;}
 int replies=0;
 void write(const uint8_t *data,int){assert(strstr((char*)data,"SHT-"));replies++;}
 void endPacket(){}
};
""")
(d/'Wire.h').write_text(r"""
uint8_t checksum(const uint8_t*);
struct WireBus {
 int target,command,selected=0,idx,failedSelect=-1,missing=-1,outlier=-1;
 int probes[256]={};
 uint8_t frame[6];
 void begin(int sda,int scl){assert(sda==21&&scl==22);}
 void setClock(unsigned speed){assert(speed==100000);}
 void beginTransmission(int addr){target=addr;}
 void write(int val){command=val;}
 int endTransmission(){
  if(target==0x70){
   assert((command&(command-1))==0);
   if(command==failedSelect)return 1;
   if(command)assert(selected==0);
   selected=command;return 0;
  }
  assert(target==0x44&&selected&&(command==0x89||command==0xfd));
  return selected==missing || !probes[selected];
 }
 int requestFrom(int addr,int n){
  assert(addr==0x44&&n==6);idx=0;
  frame[0]=command==0x89?1:selected==outlier?255:90;frame[1]=probes[selected];frame[2]=checksum(frame);
  frame[3]=70;frame[4]=probes[selected];frame[5]=checksum(frame+3);return n;
 }
 int read(){return frame[idx++];}
} Wire;
""")
(d/'main.cpp').write_text(r"""
#include "TurtleNode.ino"
int main(){
 assert(fread(flash,1,sizeof flash,stdin)==sizeof flash);
 flash[427]^=1;assert(!loadProfile());flash[427]^=1;
 assert(loadProfile());setup();
 for(int i=0;i<6;i++)Wire.probes[1<<i]=i+1;
 Wire.failedSelect=4;Wire.missing=16;loop();
 assert(!Wire.selected&&listener.replies==4);
 Wire.failedSelect=Wire.missing=-1;
 response=503;loop();
 // During an outage move the first probe to CH 7 and put a new one on CH 0.
 Wire.probes[128]=1;Wire.probes[1]=7;
 response=200;loop();Wire.outlier=32;loop();
 Wire.outlier=-1;Wire.probes[128]=0;loop();
 for(int i=0;i<8;i++)assert(!queues[i].pending);
}
""")
compiler=os.environ.get('CXX','g++')
exe='probe.exe' if os.name=='nt' else 'probe'
subprocess.run([compiler]+(['c++'] if Path(compiler).stem=='zig' else [])+
               ['-std=c++17','-I.','main.cpp','-o',exe],cwd=d,check=True)
cfg=Path(os.environ['TEST_MUX_PROFILE']).read_bytes() if os.getenv('TEST_MUX_PROFILE') else preset()
reports=[json.loads(line) for line in subprocess.check_output([str(d/exe)],input=cfg,timeout=8).splitlines()]
first=reports[0]['channels']
assert reports[0]['errors']==4 and len(first)==8
assert [r['ok'] for r in first]==[True,True,False,True,False,True,False,False]
assert reports[2]['channels'][0]['history'][0][4]==first[0]['serial']==reports[2]['channels'][7]['serial']
assert not reports[3]['channels'][5]['ok']
print('Profile, one-hot selection, missing and failed channels, discovery and replay passed')

http=server.ThreadingHTTPServer(('127.0.0.1',0),server.API)
url='http://127.0.0.1:%d'%http.server_port
threading.Thread(target=http.serve_forever,daemon=True).start()
def post(body,status=200):
    try:
        res=urlopen(Request(url+'/sample',json.dumps(body).encode(),{'X-Key':'f'*48}),timeout=5)
    except HTTPError as err:
        res=err
    assert res.status==status,res.status
    return json.load(res).get('accepted')

assert post(reports[0])==255
live=json.load(urlopen(url+'/live'))
assert len(live['boards'])==len(live['nodes'])==4
assert post(reports[2])==post(reports[2])==255
assert post(reports[3])==255
live=json.load(urlopen(url+'/live'))
assert len(live['nodes'])==7 and len(live['boards'])==7
name=first[0]['id']
b=next(b for b in live['boards'] if b['name']==name)
assert b['diag']['port']==7 and not b['missing']
assert post(reports[4])==255
live=json.load(urlopen(url+'/live'))
assert next(b for b in live['boards'] if b['name']==name)['missing']
with sqlite3.connect(server.DB) as db:
    assert list(db.execute('select seq from samples where id=? order by seq',(name,)))==[(1,),(2,),(3,),(4,)]
    assert db.execute('select count(*) from faults').fetchone()[0]==1
    assert db.execute('select count(*) from samples where serial="00000000"').fetchone()[0]==0
db.close()
http.shutdown()
print('Real sketch to HTTP collector passed, including swapped probe history and disconnect')
