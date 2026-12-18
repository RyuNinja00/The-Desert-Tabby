#include <Wire.h>
#include <ESP8266WiFi.h>
#include <ESP8266HTTPClient.h>
#include <WiFiUdp.h>
#include "settings.h"

WiFiUDP listener;
bool listening=false, good=false;
uint32_t serialNumber=0, lastReply=0;
char board[9];

uint8_t checksum(const uint8_t *data) {
  uint8_t crc=255;
  for(int i=0;i<2;i++){
    crc ^= data[i];
    for(int j=0;j<8;j++) crc=(crc<<1)^((crc&128)?0x31:0);
  }
  return crc;
}

bool readWords(uint8_t cmd,uint16_t &a,uint16_t &b){
  Wire.beginTransmission(0x44);
  Wire.write(cmd);
  if(Wire.endTransmission()!=0) return false;
  delay(12);
  if(Wire.requestFrom(0x44,6)!=6) return false;
  uint8_t raw[6];
  for(auto &v:raw) v=Wire.read();
  if(checksum(raw)!=raw[2] || checksum(raw+3)!=raw[5]) return false;
  a=256*raw[0]+raw[1];
  b=256*raw[3]+raw[4];
  return true;
}

void discover(){
  if(WiFi.status()!=WL_CONNECTED){
    if(listening)listener.stop();
    listening=false;
    return;
  }
  if(!listening) listening=listener.begin(8788);
  if(!listening)return;
  int size=listener.parsePacket();
  if(size<=0)return;
  char query[64]={};
  int got=listener.read(query,sizeof(query)-1);
  const char prefix[]="TURTLELOG/2 ";
  const size_t len=sizeof(prefix)-1;
  if(size!=len+16||got!=size||strncmp(query,prefix,len)!=0)return;
  if(strspn(query+len,"abcdef0123456789")!=16)return;
  IPAddress peer=listener.remoteIP();
  uint16_t port=listener.remotePort();
  if(((uint32_t(peer)^uint32_t(WiFi.localIP()))&uint32_t(WiFi.subnetMask()))!=0)return;
  if(lastReply!=0&&millis()-lastReply<400)return;
  lastReply=millis();
  char reply[160];
  snprintf(reply,sizeof reply,"TURTLELOG/2 %s %s %s %08X %d %d",query+len,nodeName,board,
           (unsigned)serialNumber,good?1:0,(int)WiFi.RSSI());
  if(listener.beginPacket(peer,port)){
    listener.write((const uint8_t*)reply,strlen(reply));
    listener.endPacket();
  }
}

void setup(){
  Serial.begin(115200);
  Wire.begin(4,5);
  snprintf(board,sizeof board,"%08X",(unsigned)ESP.getChipId());
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(networkName,networkPassword);
}

void loop(){
  uint32_t start=millis();
  uint16_t a,b;
  serialNumber=0;
  if(readWords(0x89,a,b)) serialNumber=(uint32_t(a)<<16)|b;
  good=readWords(0xfd,a,b);
  if(!good)Serial.println("SHT41 error - check wiring, address and CRC");
  if(WiFi.status()!=WL_CONNECTED)Serial.println("Waiting for WiFi");
  else {
    WiFiClient client;
    HTTPClient http;
    if(http.begin(client,endpoint)){
      http.setTimeout(3000);
      http.addHeader("Content-Type","application/json");
      http.addHeader("X-Key",accessKey);
      char body[230];
      float t=good?(-45+175.0f*a/65535):0;
      float h=good?constrain(-6+125.0f*b/65535,0.0f,100.0f):0;
      snprintf(body,sizeof body,"{\"id\":\"%s\",\"t\":%.3f,\"h\":%.3f,\"signal\":%d,\"board\":\"%s\",\"serial\":\"%08X\",\"ok\":%s}",
               nodeName,t,h,(int)WiFi.RSSI(),board,(unsigned)serialNumber,good?"true":"false");
      // Never send a zero substitute as a measurement to a legacy server.
      if(!good){
        snprintf(body,sizeof body,"{\"id\":\"%s\",\"signal\":%d,\"board\":\"%s\",\"serial\":\"%08X\",\"ok\":false}",
                 nodeName,(int)WiFi.RSSI(),board,(unsigned)serialNumber);
      }
      int status=http.POST(String(body));
      Serial.printf("%s HTTP %d\n",body,status);
      http.end();
    } else Serial.println("Invalid endpoint");
  }
  while(millis()-start<10000){discover();delay(25);}
}
