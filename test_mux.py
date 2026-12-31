"""Exercise the real WROOM and Pico W sketches with a fake I2C bus, then POST its output to the logger."""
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
def preset(pico):
    b=bytearray(512)
    b[:7]=b'TABBYA1'
    b[8:12]=b'Auto'
    b[423:428]=bytes([20,21,68,10,112] if pico else [21,22,68,10,112])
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
#if defined(TEST_PICO)
#define ARDUINO_ARCH_RP2040 1
#define ARDUINO_RASPBERRY_PI_PICO_W 1
#define PICO_CYW43_SUPPORTED 1
#define XIP_BASE (reinterpret_cast<uintptr_t>(flash)-0x1E0000)
struct {unsigned hwrand32(){return 123;} const char *getChipID(){return "11223344ABCDEF12";}} rp2040;
#else
#define ARDUINO_ARCH_ESP32 1
#define CONFIG_IDF_TARGET_ESP32 1
#endif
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
#ifdef TEST_PICO
 int gpSda=-1,gpScl=-1;
 void setSDA(int n){gpSda=n;}
 void setSCL(int n){gpScl=n;}
 void begin(){assert(gpSda==20&&gpScl==21);}
#else
 void begin(int sda,int scl){assert(sda==21&&scl==22);}
#endif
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
 flash[423]^=1;
 uint32_t crc=profileCRC(flash,508);memcpy(flash+508,&crc,4);
 assert(!loadProfile());
 flash[423]^=1;
 crc=profileCRC(flash,508);memcpy(flash+508,&crc,4);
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
 memset(Wire.probes,0,sizeof Wire.probes);loop();
 for(int i=0;i<8;i++)Wire.probes[1<<i]=i+1;
 loop();
}
""")
compiler=os.environ.get('CXX','g++')
def exercise(pico):
    target='picow' if pico else 'esp32'
    exe=target+('.exe' if os.name=='nt' else '')
    subprocess.run([compiler]+(['c++'] if Path(compiler).stem=='zig' else [])+
                   (['-DTEST_PICO'] if pico else [])+
                   ['-std=c++17','-I.','main.cpp','-o',exe],cwd=d,check=True)
    source=os.getenv('TEST_PICOW_PROFILE' if pico else 'TEST_MUX_PROFILE')
    cfg=Path(source).read_bytes() if source else preset(pico)
    reports=[json.loads(line) for line in subprocess.check_output([str(d/exe)],input=cfg,timeout=8).splitlines()]
    first=reports[0]['channels']
    assert all(c.get('controller','esp32')==target for c in first)
    assert reports[0]['errors']==4 and len(first)==8
    assert [r['ok'] for r in first]==[True,True,False,True,False,True,False,False]
    assert reports[2]['channels'][0]['history'][0][4]==first[0]['serial']==reports[2]['channels'][7]['serial']
    assert not reports[3]['channels'][5]['ok']
    assert not reports[5]['errors'] and not any(r['ok'] for r in reports[5]['channels'])
    assert all(r['ok'] for r in reports[6]['channels'])
    print(target,'profile, channel selection, faults, discovery, replay, empty and full scans passed')
    return reports

esp=exercise(False)
reports=exercise(True)
first=reports[0]['channels']
# Both controllers produce the same readings through the same fault sequence.
for report in esp:
    for channel in report['channels']:
        channel.update(controller='picow',fw='2.9.1')
assert esp==reports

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
assert live['muxes']['ABCDEF12']['controller']=='picow'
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
assert post(reports[5])==255
assert json.load(urlopen(url+'/live'))['muxes']['ABCDEF12']['ports']==[None]*8
assert post(reports[6])==255
assert len(json.load(urlopen(url+'/live'))['nodes'])==8
http.shutdown()
print('Real sketch to HTTP collector passed, including swapped probe history and disconnect')
