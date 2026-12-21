#pragma once
#include <stdint.h>
#include <stdio.h>

// Shared by both firmware stacks. No flash writes during normal sampling.
typedef struct {
    uint32_t seq, tick, serial;
    float t,h;
    int ok;
} Reading;
enum { CAPACITY=120, BATCH=6 };
static Reading backlog[CAPACITY], current;
static unsigned head, pending, lost, sent;
static char sessionId[17], packet[1536];
static unsigned period(unsigned value) {
    return value==1 || value==5 || value==10 ? value : 2;
}
static void encodeReading(const char *name,const char *chip,const char *model,int signal,
                          uint32_t sn,int ok,uint16_t a,uint16_t b,uint32_t tick,unsigned interval) {
    current.seq++;
    current.tick=tick;
    current.serial=sn;
    current.ok=ok;
    current.t=ok ? -45+175.0f*a/65535 : 0;
    float h=ok ? -6+125.0f*b/65535 : 0;
    current.h=h<0?0:(h>100?100:h);
    char values[64]={0};
    if(ok) snprintf(values,sizeof values,",\"t\":%.3f,\"h\":%.3f",current.t,current.h);
    int pos=snprintf(packet,sizeof packet,
        "{\"id\":\"%s\",\"board\":\"%s\",\"serial\":\"%08X\",\"sensor\":\"%s\",\"signal\":%d,"
        "\"fw\":\"2.6\",\"boot\":\"%s\",\"seq\":%u,\"interval\":%u,\"up\":%u,"
        "\"queued\":%u,\"dropped\":%u,\"ok\":%s%s,\"history\":[",
        name,chip,(unsigned)sn,model,signal,sessionId,(unsigned)current.seq,interval,
        (unsigned)(tick/1000),pending,lost,ok?"true":"false",values);
    sent=pending<BATCH?pending:BATCH;
    for(unsigned i=0;i<sent;i++) {
        Reading *r=&backlog[(head+i)%CAPACITY];
        pos+=snprintf(packet+pos,sizeof packet-pos,"%s[%u,%u,%.3f,%.3f,\"%08X\",%s]",
                     i?",":"",(unsigned)r->seq,(unsigned)(tick-r->tick),r->t,r->h,
                     (unsigned)r->serial,r->ok?"true":"false");
    }
    snprintf(packet+pos,sizeof packet-pos,"]}");
}
static void acknowledge(int success) {
    if(success) {
        head=(head+sent)%CAPACITY;
        pending-=sent;
    } else {
        if(pending==CAPACITY) {
            head=(head+1)%CAPACITY;
            pending--;
            lost++;
        }
        backlog[(head+pending++)%CAPACITY]=current;
    }
}
