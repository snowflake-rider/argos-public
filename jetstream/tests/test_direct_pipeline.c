/* Native test harness: fake GPSD and PTY UWB, disposable JetStream, real Mac OSRM.
 * The test runtime is compiled for sim.direct.* and synthetic=true only. */
#define _GNU_SOURCE
#include <nats.h>
#include "cJSON.h"
#include <assert.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/wait.h>
#include <arpa/inet.h>
#include <time.h>

static pid_t child=-1;
static void delay(int ms) { struct timespec t={ms/1000,(ms%1000)*1000000}; nanosleep(&t,NULL); }
static void cleanup(void) {
    if (child>0) { kill(child,SIGTERM); waitpid(child,NULL,0); child=-1; }
}
#undef assert
#define assert(condition) do { if (!(condition)) { fprintf(stderr,"Failed line %d: %s\n",__LINE__,#condition); cleanup(); exit(1); } } while (0)
static void stream(jsCtx *js,const char *name,const char *subject) {
    jsStreamInfo *info=NULL; jsErrCode error=0;
    assert(js_GetStreamInfo(&info,js,name,NULL,&error)!=NATS_OK && error==JSStreamNotFoundErr);
    jsStreamConfig cfg; jsStreamConfig_Init(&cfg); cfg.Name=name; cfg.Subjects=&subject; cfg.SubjectsLen=1;
    cfg.Storage=js_MemoryStorage; cfg.MaxMsgs=1000; cfg.Duplicates=120000000000LL;
    assert(js_AddStream(&info,js,&cfg,NULL,&error)==NATS_OK); jsStreamInfo_Destroy(info);
}
static uint64_t messages(jsCtx *js,const char *name) {
    jsStreamInfo *info=NULL; jsErrCode error=0;
    assert(js_GetStreamInfo(&info,js,name,NULL,&error)==NATS_OK);
    uint64_t n=info->State.Msgs; jsStreamInfo_Destroy(info); return n;
}
static void send_line(int fd,const char *line) { assert(send(fd,line,strlen(line),0)==(ssize_t)strlen(line)); }
int main(void) {
    const char *url=getenv("NATS_TEST_URL"),*fixture=getenv("DIRECT_TEST_FIXTURE"),*status=getenv("ARGOS_STREAM_STATUS");
    assert(url && fixture && status && strstr(url,"127.0.0.1:") && !strstr(url,":14222") && !strstr(url,":4222"));
    atexit(cleanup); signal(SIGPIPE,SIG_IGN);
    setenv("NATS_URL",url,1); setenv("NATS_USER","",1); setenv("NATS_PASSWORD","",1); setenv("ARGOS_RIDER_ID","2",1);
    natsConnection *nc=NULL; jsCtx *js=NULL; jsErrCode error=0;
    assert(natsConnection_ConnectTo(&nc,url)==NATS_OK); assert(natsConnection_JetStream(&js,nc,NULL)==NATS_OK);
    /* Raw GPS stream deliberately absent initially: verify buffering before ACK. */
    stream(js,"SIM_DIRECT_EVENTS","sim.direct.rider2.telemetry.uwb");
    stream(js,"SIM_DIRECT_LIVE","sim.direct.rider2.gps.live");
    stream(js,"SIM_DIRECT_MATCHED","sim.direct.rider2.gps.matched");
    int listener=socket(AF_INET,SOCK_STREAM,0); assert(listener>=0);
    struct sockaddr_in addr={.sin_family=AF_INET,.sin_addr.s_addr=htonl(INADDR_LOOPBACK)};
    assert(!bind(listener,(struct sockaddr *)&addr,sizeof addr)); assert(!listen(listener,1));
    socklen_t len=sizeof addr; assert(!getsockname(listener,(struct sockaddr *)&addr,&len));
    char port[16]; snprintf(port,sizeof port,"%u",ntohs(addr.sin_port));
    setenv("GPSD_PORT",port,1); setenv("GPSD_DEVICE","/dev/test",1);
    int uart=posix_openpt(O_RDWR|O_NOCTTY); assert(uart>=0 && !grantpt(uart) && !unlockpt(uart));
    setenv("UWB_DEVICE",ptsname(uart),1);
    child=fork(); assert(child>=0);
    if (!child) { close(listener); close(uart); execl("./build/test-direct-runtime","test-direct-runtime",(char *)NULL); _exit(127); }
    struct timeval timeout={10,0}; setsockopt(listener,SOL_SOCKET,SO_RCVTIMEO,&timeout,sizeof timeout);
    int fd=accept(listener,NULL,NULL); assert(fd>=0); close(listener);
    setsockopt(fd,SOL_SOCKET,SO_RCVTIMEO,&timeout,sizeof timeout);
    send_line(fd,"{\"class\":\"VERSION\",\"release\":\"3.25\",\"proto_major\":3,\"proto_minor\":15}\n");
    char watch[1024]; assert(recv(fd,watch,sizeof watch,0)>0);
    FILE *input=fopen(fixture,"r"); assert(input); char line[8192]; int fixes=0, ranges=0;
    while (fgets(line,sizeof line,input)) {
        cJSON *event=cJSON_Parse(line); assert(event);
        cJSON *data=cJSON_GetObjectItem(event,"data"); assert(cJSON_IsTrue(cJSON_GetObjectItem(data,"synthetic")));
        const char *sensor=cJSON_GetObjectItem(event,"sensor")->valuestring;
        if (!strcmp(sensor,"gps")) {
            time_t sec=(time_t)(cJSON_GetObjectItem(data,"ts_ms")->valuedouble/1000); struct tm utc; gmtime_r(&sec,&utc);
            char stamp[64],tpv[512]; strftime(stamp,sizeof stamp,"%Y-%m-%dT%H:%M:%S.000Z",&utc);
            snprintf(tpv,sizeof tpv,"{\"class\":\"TPV\",\"device\":\"/dev/test\",\"mode\":3,\"time\":\"%s\",\"lat\":%.9f,\"lon\":%.9f}\n",stamp,
                cJSON_GetObjectItem(data,"latitude")->valuedouble,cJSON_GetObjectItem(data,"longitude")->valuedouble);
            send_line(fd,tpv); fixes++; delay(1100);
            if (fixes==3) stream(js,"SIM_DIRECT_RIDER2_GPS","sim.direct.rider2.gps.batch");
        } else if (!strcmp(sensor,"uwb")) {
            char range[128]; snprintf(range,sizeof range,"P,01AA,%.2fcm\r\n",cJSON_GetObjectItem(data,"distance_m")->valuedouble*100);
            assert(write(uart,range,strlen(range))==(ssize_t)strlen(range)); ranges++;
        }
        cJSON_Delete(event);
    }
    fclose(input); delay(3000);
    assert(messages(js,"SIM_DIRECT_RIDER2_GPS")>=(uint64_t)fixes);
    assert(ranges>0 && messages(js,"SIM_DIRECT_EVENTS")==0);
    assert(messages(js,"SIM_DIRECT_LIVE")>0);
    assert(messages(js,"SIM_DIRECT_MATCHED")>0);
    natsMsg *last=NULL;
    assert(js_GetLastMsg(&last,js,"SIM_DIRECT_MATCHED","sim.direct.rider2.gps.matched",NULL,&error)==NATS_OK);
    cJSON *event=cJSON_ParseWithLength(natsMsg_GetData(last),(size_t)natsMsg_GetDataLength(last));
    assert(cJSON_IsTrue(cJSON_GetObjectItem(event,"synthetic")));
    assert(cJSON_GetObjectItem(event,"schema_version")->valueint==2);
    printf("PASS direct pipeline: GPS=%llu UWB=%llu matches=%llu; retry survived missing raw stream; matched status=%s\n",
        (unsigned long long)messages(js,"SIM_DIRECT_RIDER2_GPS"),(unsigned long long)messages(js,"SIM_DIRECT_EVENTS"),
        (unsigned long long)messages(js,"SIM_DIRECT_MATCHED"),cJSON_GetObjectItem(event,"status")->valuestring);
    cJSON_Delete(event); natsMsg_Destroy(last);
    cleanup(); close(fd); close(uart);
    FILE *f=fopen(status,"r"); assert(f); size_t bytes=fread(line,1,sizeof line-1,f); fclose(f); line[bytes]=0;
    event=cJSON_Parse(line); assert(event);
    cJSON *publishing=cJSON_GetObjectItem(event,"publishing");
    assert(!strcmp(cJSON_GetObjectItem(publishing,"uwb_forwarding")->valuestring,"disabled"));
    cJSON *uwb=cJSON_GetObjectItem(event,"uwb");
    assert(cJSON_GetObjectItem(uwb,"sequence")->valueint==ranges);
    assert(!strcmp(cJSON_GetObjectItem(uwb,"peer_address")->valuestring,"AA01"));
    assert(cJSON_GetObjectItem(publishing,"dropped_messages")->valuedouble==0);
    assert(cJSON_GetObjectItem(publishing,"queued_messages")->valuedouble==0); cJSON_Delete(event);
    const char *names[]={"SIM_DIRECT_RIDER2_GPS","SIM_DIRECT_EVENTS","SIM_DIRECT_LIVE","SIM_DIRECT_MATCHED"};
    for (int i=0;i<4;i++) assert(js_DeleteStream(js,names[i],NULL,&error)==NATS_OK);
    jsCtx_Destroy(js); natsConnection_Destroy(nc); nats_Close(); unlink(status); return 0;
}
