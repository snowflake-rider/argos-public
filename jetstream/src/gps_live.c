/* GPSD fan-out: no recorder/database dependency and no history replay. */
#define _POSIX_C_SOURCE 200809L
#include "gps_bus.h"
#include "gpsd_reader.h"
#include "cJSON.h"
#include <gps.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>

static int64_t milliseconds(clockid_t clock) {
    struct timespec now; clock_gettime(clock,&now); return now.tv_sec*1000LL+now.tv_nsec/1000000;
}
static char *live_payload(const struct gps_data_t *report,const char *device,int rider,
                          uint64_t sequence,const char *run) {
    if (!(report->set & PACKET_SET) || !(report->set & MODE_SET) || strcmp(report->dev.path,device)) return NULL;
    gps_data_point point; gpsd_point_from_report(report,&point);
    cJSON *json=cJSON_CreateObject(); char id[128];
    snprintf(id,sizeof id,"r%d:%s:%llu",rider,run,(unsigned long long)sequence);
    cJSON_AddNumberToObject(json,"schema_version",1); cJSON_AddStringToObject(json,"type","gps.live");
    cJSON_AddStringToObject(json,"event_id",id); cJSON_AddNumberToObject(json,"rider_id",rider);
    cJSON_AddStringToObject(json,"device",device); cJSON_AddBoolToObject(json,"inferred",0);
    cJSON_AddBoolToObject(json,"synthetic",0); cJSON_AddNumberToObject(json,"sequence",(double)sequence);
    cJSON_AddNumberToObject(json,"received_at_ms",(double)milliseconds(CLOCK_REALTIME));
    cJSON_AddBoolToObject(json,"fix_valid",point.position_valid);
    if ((report->set & TIME_SET) && report->fix.time.tv_sec>0 && report->fix.time.tv_nsec>=0 && report->fix.time.tv_nsec<1000000000)
        cJSON_AddNumberToObject(json,"ts_ms",report->fix.time.tv_sec*1000.0+report->fix.time.tv_nsec/1000000);
    else cJSON_AddNullToObject(json,"ts_ms");
    if (point.position_valid) {
        cJSON_AddNumberToObject(json,"latitude",point.latitude_deg); cJSON_AddNumberToObject(json,"longitude",point.longitude_deg);
    } else { cJSON_AddNullToObject(json,"latitude"); cJSON_AddNullToObject(json,"longitude"); }
    if (point.speed_valid) cJSON_AddNumberToObject(json,"speed_kmh",point.speed_kmh);
    if (point.course_valid) cJSON_AddNumberToObject(json,"course_deg",point.course_deg);
    if (point.altitude_valid) cJSON_AddNumberToObject(json,"altitude_m",point.altitude_m);
    char *payload=cJSON_PrintUnformatted(json); cJSON_Delete(json); return payload;
}
static volatile sig_atomic_t stopping;
static void stop_live(int signal_number) { (void)signal_number; stopping=1; }
int main(int argc,char **argv) {
    const char *device=getenv("GPSD_DEVICE"),*port="2947";
    for (int i=1;i<argc;i++) {
        if (!strcmp(argv[i],"--device") && i+1<argc) device=argv[++i];
        else if (!strcmp(argv[i],"--gpsd-port") && i+1<argc) port=argv[++i];
        else return 2;
    }
    char *end; long port_number=strtol(port,&end,10);
    if (!device || !*device || strlen(device)>=GPS_PATH_MAX || *end || port_number<1 || port_number>65535) {
        fprintf(stderr,"Set GPSD_DEVICE or --device PATH; optional --gpsd-port PORT\n"); return 2;
    }
    gps_bus bus={0}; if(gps_bus_configure(&bus))return 2;
    struct gps_data_t report={0}; int connected=0; int64_t retry_gps=0,retry_bus=0;
    char subject[64],run[64]; uint64_t sequence=0,published=0,dropped=0;
    snprintf(subject,sizeof subject,"argos.rider%d.gps.live",bus.rider);
    snprintf(run,sizeof run,"%lld-%ld",(long long)milliseconds(CLOCK_REALTIME),(long)getpid());
    signal(SIGINT,stop_live); signal(SIGTERM,stop_live); signal(SIGPIPE,SIG_IGN);
    while (!stopping) {
        int64_t now=milliseconds(CLOCK_MONOTONIC);
        if (!bus.connection && now>=retry_bus) { (void)gps_bus_connect(&bus,1); retry_bus=now+10000; }
        if (!connected && now>=retry_gps) {
            retry_gps=now+2000;
            if (!gps_open("127.0.0.1",port,&report)) {
                int flags=fcntl(report.gps_fd,F_GETFL);
                if (flags>=0 && !gps_stream(&report,WATCH_ENABLE|WATCH_JSON|WATCH_DEVICE,(void *)device) &&
                    !fcntl(report.gps_fd,F_SETFL,flags|O_NONBLOCK)) connected=1;
                else gps_close(&report);
            }
        }
        if (!connected) { struct timespec delay={0,100000000}; nanosleep(&delay,NULL); continue; }
        if (!gps_waiting(&report,100000)) continue;
        report.set=0; gps_clear_fix(&report.fix); memset(&report.dev,0,sizeof report.dev);
        if (gps_read(&report,NULL,0)<0) {
            if (errno==EAGAIN || errno==EWOULDBLOCK || errno==EINTR) continue;
            gps_close(&report); connected=0; continue;
        }
        char *payload=live_payload(&report,device,bus.rider,++sequence,run);
        if (!payload) continue;
        jsPubOptions options; jsPubOptions_Init(&options); options.ExpectStream="ARGOS_GPS_LIVE"; options.MaxWait=2000;
        /* No reconnect buffer or stale resend: history has its own durable outbox. */
        if (!bus.connection || natsConnection_Status(bus.connection)!=NATS_CONN_STATUS_CONNECTED ||
            js_PublishAsync(bus.js,subject,payload,(int)strlen(payload),&options)!=NATS_OK) dropped++;
        else published++;
        free(payload);
        if ((published+dropped)%60==1) {
            printf("Live readings submitted=%llu dropped=%llu\n",(unsigned long long)published,(unsigned long long)dropped); fflush(stdout);
        }
    }
    if (connected) gps_close(&report);
    gps_bus_close(&bus); nats_Close(); return 0;
}
