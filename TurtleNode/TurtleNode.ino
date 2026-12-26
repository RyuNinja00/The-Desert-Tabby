#include <Arduino.h>
#include <Wire.h>
#include "settings.h"
#include "telemetry.h"
#if defined(ESP8266)
extern "C" {
#include <user_interface.h>
}
#elif defined(ARDUINO_ARCH_ESP32)
#include <esp_random.h>
#endif
#if defined(ARDUINO_ARCH_RP2040)
  #if !defined(PICO_CYW43_SUPPORTED) || !PICO_CYW43_SUPPORTED
    #define TABBY_USB
  #endif
#elif defined(ARDUINO_ARCH_ESP32)
  #include <esp_partition.h>
#endif
#ifndef TABBY_USB
  #if defined(ESP8266)
    #include <ESP8266WiFi.h>
    #include <ESP8266HTTPClient.h>
  #else
    #include <WiFi.h>
    #include <HTTPClient.h>
  #endif
  #include <WiFiUdp.h>
  WiFiUDP listener;
  bool listening=false;
  uint32_t lastReply=0;
#endif

// Builder images store the profile and optional channel table outside executable code.
// The manual Arduino IDE path reads settings.h instead.
struct alignas(4) Profile {
  char magic[8], name[33], ssid[33], password[64], url[180], key[97], model[8];
  uint8_t sda, scl, address, reserved[82];
  uint32_t crc;
};
static_assert(sizeof(Profile)==512 && offsetof(Profile,crc)==508,"Invalid profile layout");
Profile cfg={};
bool good=false;
uint32_t serialNumber=0;
char board[9];

#ifdef TABBY_BUILDER
uint32_t profileCRC(const void *data,size_t length){
  uint32_t crc=0xffffffff;
  for(size_t j=0;j<length;j++){
    crc^=((const uint8_t*)data)[j];
    for(int k=0;k<8;k++)crc=(crc>>1)^((crc&1)?0xEDB88320u:0);
  }
  return ~crc;
}
#endif

#if defined(TABBY_BUILDER) && defined(CONFIG_IDF_TARGET_ESP32)
#define TABBY_MUX
struct Channel { uint8_t model; char name[33]; };
struct MuxProfile { Channel channels[8]; uint32_t crc; };
static_assert(offsetof(MuxProfile,crc)==272,"Invalid channel layout");
MuxProfile mux={};
uint8_t muxAddress=0;
Outbox queues[8]={};
char channelIds[8][11];
// One request per sweep, even when replaying all eight queues.
char sweep[8*(sizeof packet+1)+32];

bool loadChannels(){
  if(cfg.reserved[1]<0x70||cfg.reserved[1]>0x77||cfg.sda!=21||cfg.scl!=22||cfg.address!=0x44)return false;
  const esp_partition_t* p=esp_partition_find_first(ESP_PARTITION_TYPE_DATA,ESP_PARTITION_SUBTYPE_ANY,"tabby");
  if(!p||esp_partition_read(p,sizeof cfg,&mux,sizeof mux)!=ESP_OK||
     mux.crc!=profileCRC(&mux,offsetof(MuxProfile,crc)))return false;
  unsigned active=0;
  for(unsigned i=0;i<8;i++){
    const Channel &ch=mux.channels[i];
    if(!ch.model)continue;
    if(ch.model!=41&&ch.model!=45)return false;
    if(!ch.name[0]||ch.name[32]||ch.name[0]=='-'||ch.name[0]=='_'||
       strspn(ch.name,"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-")!=strlen(ch.name))return false;
    for(unsigned j=0;j<i;j++)
      if(mux.channels[j].model&&!strcmp(ch.name,mux.channels[j].name))return false;
    active++;
  }
  if(!active)return false;
  muxAddress=cfg.reserved[1];
  return true;
}

bool switchChannels(uint8_t mask){
  Wire.beginTransmission(muxAddress);
  Wire.write(mask);
  return Wire.endTransmission()==0;
}
#endif

bool loadProfile(){
#ifdef TABBY_BUILDER
  #if defined(ESP8266)
    if(!ESP.flashRead(0xFF000,(uint32_t*)&cfg,sizeof cfg))return false;
  #elif defined(ARDUINO_ARCH_ESP32)
    const esp_partition_t* p=esp_partition_find_first(ESP_PARTITION_TYPE_DATA,ESP_PARTITION_SUBTYPE_ANY,"tabby");
    if(!p||esp_partition_read(p,0,&cfg,sizeof cfg)!=ESP_OK)return false;
  #elif defined(ARDUINO_ARCH_RP2040)
    memcpy(&cfg,(const void*)(XIP_BASE+0x1E0000),sizeof cfg);
  #endif
  if(cfg.crc!=profileCRC(&cfg,offsetof(Profile,crc))||!cfg.name[0]||
     cfg.name[32]||cfg.ssid[32]||cfg.password[63]||cfg.url[179]||cfg.key[96]||cfg.model[7])return false;
#ifdef TABBY_MUX
  if(!memcmp(cfg.magic,"TABBYM1",8))return loadChannels();
#endif
  return !memcmp(cfg.magic,"TABBY22",8);
#else
  strlcpy(cfg.name,nodeName,sizeof cfg.name);
  strlcpy(cfg.ssid,networkName,sizeof cfg.ssid);
  strlcpy(cfg.password,networkPassword,sizeof cfg.password);
  strlcpy(cfg.key,accessKey,sizeof cfg.key);
  strlcpy(cfg.url,endpoint,sizeof cfg.url);
  strlcpy(cfg.model,"SHT4x",sizeof cfg.model);
  cfg.address=0x44;
#ifdef TABBY_SECONDS
  cfg.reserved[0]=TABBY_SECONDS;
#endif
  #if defined(ARDUINO_ARCH_ESP32) && defined(CONFIG_IDF_TARGET_ESP32)
    cfg.sda=21;cfg.scl=22;
  #else
    cfg.sda=4;cfg.scl=5;
  #endif
  return true;
#endif
}

uint8_t checksum(const uint8_t *data){
  uint8_t crc=255;
  for(int i=0;i<2;i++){
    crc ^= data[i];
    for(int j=0;j<8;j++)crc=(crc<<1)^((crc&128)?0x31:0);
  }
  return crc;
}

bool readWords(uint8_t cmd,uint16_t &a,uint16_t &b){
  Wire.beginTransmission(cfg.address);
  Wire.write(cmd);
  if(Wire.endTransmission()!=0)return false;
  delay(12);
  if(Wire.requestFrom(cfg.address,(uint8_t)6)!=6)return false;
  uint8_t raw[6];
  for(auto &v:raw)v=Wire.read();
  if(checksum(raw)!=raw[2] || checksum(raw+3)!=raw[5])return false;
  a=256*raw[0]+raw[1];
  b=256*raw[3]+raw[4];
  return true;
}

#ifdef TABBY_MUX
void sampleMux(uint32_t start,unsigned seconds,int signal){
  strcpy(sweep,"{\"channels\":[");
  size_t pos=strlen(sweep);
  bool first=true;
  for(unsigned i=0;i<8;i++){
    const Channel &ch=mux.channels[i];
    if(!ch.model)continue;
    uint16_t a=0,b=0;
    uint32_t sn=0;
    // A failed select must never attribute the previous probe to this channel.
    bool valid=switchChannels(1u<<i)&&readWords(0x89,a,b);
    if(valid){
      sn=(uint32_t(a)<<16)|b;
      valid=readWords(0xfd,a,b);
      // An out-of-range probe must not cause the logger to reject the entire sweep.
      float temperature=-45+175.0f*a/65535;
      valid=valid&&temperature>=-40&&temperature<=125;
    }
    if(!switchChannels(0))valid=false;
    encodeFor(&queues[i],"2.8",ch.name,channelIds[i],ch.model==41?"SHT41":"SHT45",
              signal,sn,valid,a,b,start,seconds);
    if(!first)sweep[pos++]=',';
    first=false;
    size_t length=strlen(packet);
    memcpy(sweep+pos,packet,length);
    pos+=length;
  }
  strcpy(sweep+pos,"]}");
}
#endif

#ifndef TABBY_USB
void sendDiscovery(IPAddress peer,uint16_t port,const char *token,const char *name,
                   const char *id,uint32_t sn,bool valid){
  char reply[160];
  snprintf(reply,sizeof reply,"TURTLELOG/2 %s %s %s %08X %d %d",token,name,id,
           (unsigned)sn,valid?1:0,(int)WiFi.RSSI());
  if(listener.beginPacket(peer,port)){
    listener.write((const uint8_t*)reply,strlen(reply));
    listener.endPacket();
  }
}

void discover(){
  if(WiFi.status()!=WL_CONNECTED){
    if(listening)listener.stop();
    listening=false;
    return;
  }
  if(!listening)listening=listener.begin(8788);
  if(!listening)return;
  int size=listener.parsePacket();
  if(size<=0)return;
  char query[64]={};
  int got=listener.read((uint8_t*)query,sizeof(query)-1);
  const char prefix[]="TURTLELOG/2 ";
  const size_t len=sizeof(prefix)-1;
  if(size!=int(len+16)||got!=size||strncmp(query,prefix,len)!=0)return;
  if(strspn(query+len,"abcdef0123456789")!=16)return;
  IPAddress peer=listener.remoteIP();
  uint16_t port=listener.remotePort();
  if(((uint32_t(peer)^uint32_t(WiFi.localIP()))&uint32_t(WiFi.subnetMask()))!=0)return;
  if(lastReply!=0&&millis()-lastReply<400)return;
  lastReply=millis();
#ifdef TABBY_MUX
  if(muxAddress){
    for(unsigned i=0;i<8;i++){
      if(!mux.channels[i].model)continue;
      const Reading &r=queues[i].current;
      sendDiscovery(peer,port,query+len,mux.channels[i].name,channelIds[i],r.serial,r.ok);
    }
    return;
  }
#endif
  sendDiscovery(peer,port,query+len,cfg.name,board,serialNumber,good);
}
#endif

void setup(){
  Serial.begin(115200);
  if(!loadProfile()){
    for(;;){Serial.println("Missing or invalid Desert Tabby profile. Rebuild and flash the full file.");delay(3000);}
  }
#if defined(ARDUINO_ARCH_RP2040)
  Wire.setSDA(cfg.sda); Wire.setSCL(cfg.scl); Wire.begin();
  snprintf(sessionId,sizeof sessionId,"%08X%08X",(unsigned)rp2040.hwrand32(),(unsigned)rp2040.hwrand32());
  const char *id=rp2040.getChipID();
  snprintf(board,sizeof board,"%08X",(unsigned)strtoul(id+strlen(id)-8,nullptr,16));
#elif defined(ESP8266)
  snprintf(sessionId,sizeof sessionId,"%08X%08X",(unsigned)os_random(),(unsigned)os_random());
  Wire.begin(cfg.sda,cfg.scl);
  snprintf(board,sizeof board,"%08X",(unsigned)ESP.getChipId());
#else
  snprintf(sessionId,sizeof sessionId,"%08X%08X",(unsigned)esp_random(),(unsigned)esp_random());
  Wire.begin(cfg.sda,cfg.scl);
  snprintf(board,sizeof board,"%08X",(unsigned)(ESP.getEfuseMac()>>16));
#endif
#ifndef TABBY_USB
  #if !defined(ARDUINO_ARCH_RP2040)
    WiFi.persistent(false);
    WiFi.mode(WIFI_STA);
    WiFi.setAutoReconnect(true);
  #endif
  WiFi.begin(cfg.ssid,cfg.password);
#ifdef TABBY_MUX
  if(muxAddress){
    Wire.setClock(100000);
    switchChannels(0);
    for(unsigned i=0;i<8;i++)snprintf(channelIds[i],sizeof channelIds[i],"%s-%u",board,i);
  }
#endif
#endif
}

void loop(){
  uint32_t start=millis();
  int signal=0;
#ifndef TABBY_USB
  if(WiFi.status()==WL_CONNECTED)signal=(int)WiFi.RSSI();
#endif
  unsigned seconds=period(cfg.reserved[0]);
  char *body=packet;
#ifdef TABBY_MUX
  if(muxAddress){
    sampleMux(start,seconds,signal);
    body=sweep;
  }else
#endif
  {
    uint16_t a=0,b=0;
    serialNumber=0;
    if(readWords(0x89,a,b))serialNumber=(uint32_t(a)<<16)|b;
    good=readWords(0xfd,a,b);
    encodeReading(cfg.name,board,cfg.model,signal,serialNumber,good,a,b,start,seconds);
  }
  Serial.println(body);
#ifndef TABBY_USB
  unsigned accepted=0;
  if(WiFi.status()!=WL_CONNECTED){
    Serial.println("Waiting for WiFi");
    static uint32_t retry=0;
    if(millis()-retry>=30000){ retry=millis();WiFi.begin(cfg.ssid,cfg.password); }
  }else{
    WiFiClient client;
    HTTPClient http;
    if(http.begin(client,String(cfg.url))){
      http.setTimeout(800);
#if defined(ARDUINO_ARCH_ESP32)
      http.setConnectTimeout(650);
#endif
      http.addHeader("Content-Type","application/json");
      http.addHeader("X-Key",cfg.key);
#ifdef TABBY_MUX
      int status=http.POST((uint8_t*)body,strlen(body));
#else
      int status=http.POST(String(body));
#endif
      if(status==200){
#ifdef TABBY_MUX
        if(muxAddress){
          unsigned mask=0;
          if(sscanf(http.getString().c_str(),"{\"accepted\":%u}",&mask)==1&&mask<=255)accepted=mask;
        }else
#endif
        accepted=1;
      }
      Serial.printf("HTTP %d\n",status);
      http.end();
    }else Serial.println("Invalid endpoint");
  }
#ifdef TABBY_MUX
  if(muxAddress){
    for(unsigned i=0;i<8;i++)
      if(mux.channels[i].model)acknowledgeFor(&queues[i],accepted&(1u<<i));
  }else
#endif
  acknowledge(accepted);
#endif
  while(millis()-start<seconds*1000){
#ifndef TABBY_USB
    discover();
#endif
    delay(5);
  }
}
