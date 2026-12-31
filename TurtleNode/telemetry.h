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
typedef struct {
    Reading backlog[CAPACITY], current;
    unsigned head, pending, lost, sent;
} Outbox;
static Outbox direct;
static char sessionId[17], packet[1536];
static unsigned period(unsigned value) {
    return value==1 || value==5 || value==10 ? value : 2;
}
static void encodeFor(Outbox *queue,const char *version,const char *name,const char *chip,const char *model,int signal,
                          uint32_t sn,int ok,uint16_t a,uint16_t b,uint32_t tick,unsigned interval) {
    queue->current.seq++;
    queue->current.tick=tick;
    queue->current.serial=sn;
    queue->current.ok=ok;
    queue->current.t=ok ? -45+175.0f*a/65535 : 0;
    float h=ok ? -6+125.0f*b/65535 : 0;
    queue->current.h=h<0?0:(h>100?100:h);
    char values[64]={0};
    if(ok) snprintf(values,sizeof values,",\"t\":%.3f,\"h\":%.3f",queue->current.t,queue->current.h);
    int pos=snprintf(packet,sizeof packet,
        "{\"id\":\"%s\",\"board\":\"%s\",\"serial\":\"%08X\",\"sensor\":\"%s\",\"signal\":%d,"
#if defined(ARDUINO_RASPBERRY_PI_PICO_W)
        "\"controller\":\"picow\","
#endif
        "\"fw\":\"%s\",\"boot\":\"%s\",\"seq\":%u,\"interval\":%u,\"up\":%u,"
        "\"queued\":%u,\"dropped\":%u,\"ok\":%s%s,\"history\":[",
        name,chip,(unsigned)sn,model,signal,version,sessionId,(unsigned)queue->current.seq,interval,
        (unsigned)(tick/1000),queue->pending,queue->lost,ok?"true":"false",values);
    queue->sent=queue->pending<BATCH?queue->pending:BATCH;
    for(unsigned i=0;i<queue->sent;i++) {
        Reading *r=&queue->backlog[(queue->head+i)%CAPACITY];
        pos+=snprintf(packet+pos,sizeof packet-pos,"%s[%u,%u,%.3f,%.3f,\"%08X\",%s]",
                     i?",":"",(unsigned)r->seq,(unsigned)(tick-r->tick),r->t,r->h,
                     (unsigned)r->serial,r->ok?"true":"false");
    }
    snprintf(packet+pos,sizeof packet-pos,"]}");
}
static void acknowledgeFor(Outbox *queue,int success) {
    if(success) {
        queue->head=(queue->head+queue->sent)%CAPACITY;
        queue->pending-=queue->sent;
    } else {
        if(queue->pending==CAPACITY) {
            queue->head=(queue->head+1)%CAPACITY;
            queue->pending--;
            queue->lost++;
        }
        queue->backlog[(queue->head+queue->pending++)%CAPACITY]=queue->current;
    }
}

static void encodeReading(const char *name,const char *chip,const char *model,int signal,
                          uint32_t sn,int ok,uint16_t a,uint16_t b,uint32_t tick,unsigned interval) {
    encodeFor(&direct,"2.6",name,chip,model,signal,sn,ok,a,b,tick,interval);
}
static void acknowledge(int success) { acknowledgeFor(&direct,success); }
