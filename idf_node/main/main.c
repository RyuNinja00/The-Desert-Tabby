#include "esp_random.h"
#include "esp_timer.h"
#include "../../TurtleNode/telemetry.h"
// Native ESP-IDF target for ESP32-C2 and C61, sharing the Arduino wire format.
#include <stdio.h>
#include <string.h>
#include <stddef.h>
#include <inttypes.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/event_groups.h"
#include "esp_event.h"
#include "esp_netif.h"
#include "esp_partition.h"
#include "esp_http_client.h"
#include "esp_wifi.h"
#include "nvs_flash.h"
#include "driver/i2c_master.h"
#include "lwip/sockets.h"

typedef struct {
    char magic[8],name[33],ssid[33],password[64],url[180],key[97],model[8];
    uint8_t sda,scl,address,reserved[82];
    uint32_t crc;
} profile_t;
_Static_assert(sizeof(profile_t)==512 && offsetof(profile_t,crc)==508,"Bad profile size");
static profile_t cfg;
static EventGroupHandle_t state;
static char chip[9];
static esp_netif_t *iface;
static i2c_master_dev_handle_t sensor;
static portMUX_TYPE lock=portMUX_INITIALIZER_UNLOCKED;
static uint32_t serial_id;
static int signal_db,healthy;

static bool load_profile(void){
    const esp_partition_t *part=esp_partition_find_first(ESP_PARTITION_TYPE_DATA,ESP_PARTITION_SUBTYPE_ANY,"tabby");
    if(!part || esp_partition_read(part,0,&cfg,sizeof(cfg))!=ESP_OK) return false;
    uint32_t crc=0xffffffff;
    for(unsigned j=0;j<offsetof(profile_t,crc);j++){
        crc^=((const uint8_t*)&cfg)[j];
        for(int k=0;k<8;k++) crc=(crc>>1)^((crc&1)?0xEDB88320u:0);
    }
    return cfg.crc==~crc && !memcmp(cfg.magic,"TABBY22",8) && cfg.name[0] && !cfg.name[32]
        && !cfg.ssid[32] && !cfg.password[63] && !cfg.url[179] && !cfg.key[96] && !cfg.model[7];
}
static uint8_t checksum(const uint8_t *p){
    uint8_t crc=255;
    for(int i=0;i<2;i++){
        crc^=p[i];
        for(int j=0;j<8;j++)crc=(crc<<1)^((crc&128)?0x31:0);
    }
    return crc;
}
static bool measure(uint8_t cmd,uint16_t *a,uint16_t *b){
    uint8_t raw[6];
    if(i2c_master_transmit(sensor,&cmd,1,100)!=ESP_OK)return false;
    vTaskDelay(pdMS_TO_TICKS(15)+1);
    if(i2c_master_receive(sensor,raw,6,100)!=ESP_OK || checksum(raw)!=raw[2] || checksum(raw+3)!=raw[5])return false;
    *a=raw[0]*256+raw[1]; *b=raw[3]*256+raw[4];
    return true;
}
static void changed(void *arg,esp_event_base_t base,int32_t event,void *data){
    if(base==IP_EVENT && event==IP_EVENT_STA_GOT_IP)xEventGroupSetBits(state,1);
    if(base==WIFI_EVENT && event==WIFI_EVENT_STA_DISCONNECTED)xEventGroupClearBits(state,1);
}
static void discovery(void *arg){
    const struct sockaddr_in local={.sin_family=AF_INET,.sin_port=htons(8788),.sin_addr.s_addr=INADDR_ANY};
    for(;;){
        xEventGroupWaitBits(state,1,pdFALSE,pdTRUE,portMAX_DELAY);
        int fd=socket(AF_INET,SOCK_DGRAM,IPPROTO_UDP);
        if(fd>=0 && bind(fd,(const struct sockaddr*)&local,sizeof(local))==0){
            for(;;){
                struct sockaddr_in peer;
                socklen_t len=sizeof(peer);
                char q[64]={0},out[150];
                int n=recvfrom(fd,q,sizeof(q)-1,0,(struct sockaddr*)&peer,&len);
                if(n<0)break;
                if(n!=28||memcmp(q,"TURTLELOG/2 ",12)||strspn(q+12,"0123456789abcdef")!=16)continue;
                esp_netif_ip_info_t info;
                if(esp_netif_get_ip_info(iface,&info)!=ESP_OK||!info.ip.addr||
                   ((peer.sin_addr.s_addr^info.ip.addr)&info.netmask.addr))continue;
                portENTER_CRITICAL(&lock);
                uint32_t sn=serial_id;int ok=healthy,r=signal_db;
                portEXIT_CRITICAL(&lock);
                snprintf(out,sizeof(out),"%s %s %s %08" PRIX32 " %d %d",q,cfg.name,chip,sn,ok,r);
                sendto(fd,out,strlen(out),0,(struct sockaddr*)&peer,len);
                vTaskDelay(pdMS_TO_TICKS(400));
            }
        }
        if(fd>=0)close(fd);
        vTaskDelay(pdMS_TO_TICKS(2000));
    }
}
static void reporter(void *arg){
    snprintf(sessionId,sizeof sessionId,"%08X%08X",(unsigned)esp_random(),(unsigned)esp_random());
    unsigned seconds=period(cfg.reserved[0]);
    for(;;){
        TickType_t began=xTaskGetTickCount();
        if(!(xEventGroupGetBits(state)&1))esp_wifi_connect();
        uint16_t a=0,b=0;
        uint32_t sn=measure(0x89,&a,&b)?(((uint32_t)a<<16)|b):0;
        int ok=measure(0xfd,&a,&b);
        wifi_ap_record_t ap;
        int r=esp_wifi_sta_get_ap_info(&ap)==ESP_OK?ap.rssi:0;
        portENTER_CRITICAL(&lock);
        serial_id=sn;healthy=ok;signal_db=r;
        portEXIT_CRITICAL(&lock);
        encodeReading(cfg.name,chip,cfg.model,r,sn,ok,a,b,esp_timer_get_time()/1000,seconds);
        puts(packet);
        int delivered=0;
        if(xEventGroupGetBits(state)&1){
            esp_http_client_config_t options={.url=cfg.url,.method=HTTP_METHOD_POST,.timeout_ms=800,.disable_auto_redirect=true};
            esp_http_client_handle_t http=esp_http_client_init(&options);
            if(http){
                esp_http_client_set_header(http,"Content-Type","application/json");
                esp_http_client_set_header(http,"X-Key",cfg.key);
                esp_http_client_set_post_field(http,packet,strlen(packet));
                int code=esp_http_client_perform(http)==ESP_OK?esp_http_client_get_status_code(http):-1;
                delivered=code==200;
                printf("HTTP %d\n",code);
                esp_http_client_cleanup(http);
            }
        }
        acknowledge(delivered);
        xTaskDelayUntil(&began,pdMS_TO_TICKS(seconds*1000));
    }
}
void app_main(void){
    if(!load_profile()){puts("Invalid Tabby profile");return;}
    i2c_master_bus_handle_t bus;
    i2c_master_bus_config_t bc={.i2c_port=0,.sda_io_num=cfg.sda,.scl_io_num=cfg.scl,.clk_source=I2C_CLK_SRC_DEFAULT,.glitch_ignore_cnt=7,.flags.enable_internal_pullup=1};
    i2c_device_config_t dc={.dev_addr_length=I2C_ADDR_BIT_LEN_7,.device_address=cfg.address,.scl_speed_hz=100000};
    ESP_ERROR_CHECK(i2c_new_master_bus(&bc,&bus));
    ESP_ERROR_CHECK(i2c_master_bus_add_device(bus,&dc,&sensor));
    ESP_ERROR_CHECK(nvs_flash_init());
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    state=xEventGroupCreate();
    iface=esp_netif_create_default_wifi_sta();
    wifi_init_config_t init=WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&init));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT,WIFI_EVENT_STA_DISCONNECTED,changed,NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT,IP_EVENT_STA_GOT_IP,changed,NULL));
    wifi_config_t station={0};
    memcpy(station.sta.ssid,cfg.ssid,32);
    memcpy(station.sta.password,cfg.password,64);
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA,&station));
    ESP_ERROR_CHECK(esp_wifi_start());
    uint8_t mac[6];
    ESP_ERROR_CHECK(esp_wifi_get_mac(WIFI_IF_STA,mac));
    snprintf(chip,sizeof(chip),"%02X%02X%02X%02X",mac[2],mac[3],mac[4],mac[5]);
    xTaskCreate(discovery,"discover",4096,NULL,4,NULL);
    xTaskCreate(reporter,"readings",8192,NULL,5,NULL);
}
