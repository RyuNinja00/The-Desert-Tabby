"""Host-side test of the Arduino sketch with known SHT4x frames and a simulated Pico."""
import os, json, shutil, struct, subprocess, tempfile, zlib
from pathlib import Path

compiler=os.environ.get('CXX','g++')
cxx=[compiler]+(['c++'] if Path(compiler).stem=='zig' else [])
root=Path(__file__).resolve().parent
with tempfile.TemporaryDirectory() as tmp:
    d=Path(tmp)
    shutil.copy(root/'TurtleNode/TurtleNode.ino',d)
    shutil.copy(root/'TurtleNode/telemetry.h',d)
    (d/'settings.h').write_text('#define TABBY_BUILDER 1\n')
    (d/'Arduino.h').write_text(r"""
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <cstring>
#include <cstddef>
#include <cassert>
#include <algorithm>
#define ARDUINO_ARCH_RP2040 1
#define constrain std::clamp
uint8_t flash[512];
#define XIP_BASE ((uintptr_t)flash-0x1e0000)
uint32_t ticks;
uint32_t millis(){return ticks;}
void delay(unsigned t){ticks+=t;}
struct { void begin(int){} void println(const char*s){puts(s);} } Serial;
struct { unsigned hwrand32(){return 42;} const char*getChipID(){return "11223344ABCDEF00";} } rp2040;
""")
    (d/'Wire.h').write_text(r"""
struct FakeWire{
 uint8_t frame[6],response[6],command;
 int index=0,fault=0;
 void setSDA(int p){assert(p==4);}
 void setSCL(int p){assert(p==5);}
 void begin(){}
 void beginTransmission(int addr){assert(addr==0x44);}
 void write(int c){assert(c==0x89||c==0xfd);command=c;}
 int endTransmission(){return fault==4;}
 int requestFrom(int addr,int n){
    assert(addr==0x44 && n==6);
    index=0;
    const uint8_t serial[6]={0xBE,0xEF,0x92,0xBE,0xEF,0x92};
    memcpy(response,command==0x89?serial:frame,6);
    if(command==0xfd && (fault==1||fault==2))response[3*fault-1]^=1;
    return fault==3?5:6;
 }
 int read(){assert(index<6);return response[index++];}
} Wire;
""")
    (d/'probe.cpp').write_text(r"""
#include "TurtleNode.ino"
int main(){
 assert(fread(flash,1,512,stdin)==512);
 assert(loadProfile());
 flash[8]^=1; assert(!loadProfile()); flash[8]^=1;
 setup();
 while(fread(Wire.frame,1,6,stdin)==6){
    for(Wire.fault=0;Wire.fault<=4;Wire.fault++)loop();
 }
}
""")
    subprocess.run(cxx+['-std=c++17','-I.','probe.cpp','-o','probe.exe'],cwd=d,check=True)
    def word(n):
        b=n.to_bytes(2,'big')
        crc=255
        for v in b:
            crc^=v
            for _ in range(8):
                crc=((crc<<1)^(0x31 if crc&128 else 0))&255
        return b+bytes([crc])
    assert word(0xbeef).hex()=='beef92'
    pairs=[(25600,12000),(30000,0),(24000,65535),(32768,32768)]
    for model in ['SHT41','SHT45']:
        profile=bytearray(508)
        profile[:8]=b'TABBY22\0'
        profile[8:13]=b'Probe'
        profile[415:420]=model.encode()
        profile[423:426]=bytes([4,5,68])
        packet=profile+struct.pack('<I',zlib.crc32(profile))
        frames=b''.join(word(a)+word(b) for a,b in pairs)
        records=list(map(json.loads,subprocess.check_output([str(d/'probe.exe')],input=packet+frames).splitlines()))
        assert len(records)==len(pairs)*5
        for i,(a,b) in enumerate(pairs):
            good,*bad=records[5*i:5*i+5]
            assert good['id']=='Probe' and good['sensor']==model and good['serial']=='BEEFBEEF'
            assert good['ok'] and abs(good['t']-(-45+175*a/65535))<.001
            assert abs(good['h']-max(0,min(100,-6+125*b/65535)))<.001
            assert all(not r['ok'] and not {'h','t'}.intersection(r) for r in bad)
        print(model,'profile, serial, conversions, CRC errors, short reads and missing device passed')

# Exercise the same bounded queue compiled into both Wi-Fi stacks.
with tempfile.TemporaryDirectory() as tmp:
    d=Path(tmp)
    (d/'queue.cpp').write_text(r"""
#include "telemetry.h"
#include <cassert>
int main(){
 assert(period(0)==2 && period(1)==1 && period(10)==10 && period(3)==2);
 for(unsigned i=0;i<122;i++){
  encodeReading("Node","ABCDEF01","SHT41",-55,0xBEEFBEEF,1,25500,13000,0xffff0000u+2000*i,2);
  acknowledge(0);
 }
 assert(direct.pending==120 && direct.lost==2);
 for(unsigned i=0;i<20;i++){
  encodeReading("Node","ABCDEF01","SHT41",-55,0xBEEFBEEF,1,25500,13000,0xffff0000u+2000*(122+i),2);
  puts(packet);
  acknowledge(1);
 }
 assert(!direct.pending && direct.lost==2);
}
""")
    subprocess.run(cxx+['-std=c++17','-I'+str(root/'TurtleNode'),'queue.cpp','-o','queue.exe'],cwd=d,check=True)
    records=list(map(json.loads,subprocess.check_output([str(d/'queue.exe')]).splitlines()))
    assert [x[0] for r in records for x in r['history']]==list(range(3,123))
    assert records[0]['history'][0][1]==240000
    print('Queue overflow, clock rollover and replay order passed')
