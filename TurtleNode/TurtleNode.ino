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

// Builder images store two pages of data separately from executable code.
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
  uint32_t crc=0xffffffff;
  for(size_t j=0;j<offsetof(Profile,crc);j++){
    crc^=((const uint8_t*)&cfg)[j];
    for(int k=0;k<8;k++)crc=(crc>>1)^((crc&1)?0xEDB88320u:0);
  }
  return cfg.crc==~crc&&!memcmp(cfg.magic,"TABBY22",8)&&cfg.name[0]&&
    !cfg.name[32]&&!cfg.ssid[32]&&!cfg.password[63]&&!cfg.url[179]&&!cfg.key[96]&&!cfg.model[7];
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

#ifndef TABBY_USB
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
  char reply[160];
  snprintf(reply,sizeof reply,"TURTLELOG/2 %s %s %s %08X %d %d",query+len,cfg.name,board,
           (unsigned)serialNumber,good?1:0,(int)WiFi.RSSI());
  if(listener.beginPacket(peer,port)){
    listener.write((const uint8_t*)reply,strlen(reply));
    listener.endPacket();
  }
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
#endif
}

void loop(){
  uint32_t start=millis();
  uint16_t a=0,b=0;
  serialNumber=0;
  if(readWords(0x89,a,b))serialNumber=(uint32_t(a)<<16)|b;
  good=readWords(0xfd,a,b);
  int signal=0;
#ifndef TABBY_USB
  if(WiFi.status()==WL_CONNECTED)signal=(int)WiFi.RSSI();
#endif
  unsigned seconds=period(cfg.reserved[0]);
  encodeReading(cfg.name,board,cfg.model,signal,serialNumber,good,a,b,start,seconds);
  Serial.println(packet);
#ifndef TABBY_USB
  bool delivered=false;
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
      int status=http.POST(String(packet));
      delivered=status==200;
      Serial.printf("HTTP %d\n",status);
      http.end();
    }else Serial.println("Invalid endpoint");
  }
  acknowledge(delivered);
#endif
  while(millis()-start<seconds*1000){
#ifndef TABBY_USB
    discover();
#endif
    delay(5);
  }
}
