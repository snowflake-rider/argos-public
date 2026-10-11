/* Native end-to-end tests: disposable JetStream, fake GPSD, real local OSRM. */
#define _POSIX_C_SOURCE 200809L
#include <nats.h>
#include "cJSON.h"
#include <sqlite3.h>
#include <assert.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/wait.h>
#include <arpa/inet.h>
#include <time.h>
#include <unistd.h>

static pid_t child=-1;
static void delay(void) { struct timespec d={0,100000000}; nanosleep(&d,NULL); }
static void stop_child(void) {
    if(child<=0)return;
    kill(child,SIGTERM);
    for(int i=0;i<100;i++) { if(waitpid(child,NULL,WNOHANG)==child) { child=-1; return; } delay(); }
    kill(child,SIGKILL); waitpid(child,NULL,0); child=-1;
}
static int64_t query(const char *file,const char *sql) {
    sqlite3 *db=NULL; sqlite3_stmt *q=NULL; int64_t value=-1;
    if(sqlite3_open_v2(file,&db,SQLITE_OPEN_READONLY,NULL)==SQLITE_OK &&
        sqlite3_prepare_v2(db,sql,-1,&q,NULL)==SQLITE_OK && sqlite3_step(q)==SQLITE_ROW) value=sqlite3_column_int64(q,0);
    sqlite3_finalize(q); sqlite3_close(db); return value;
}
static void await_value(const char *file,const char *sql,int64_t value) {
    for(int i=0;i<600;i++) { if(query(file,sql)==value)return; delay(); }
    stop_child(); assert(!"Timed out waiting for state");
}
static void run_matcher(const char *fixture,const char *state,int unavailable) {
    child=fork(); assert(child>=0);
    if(!child) {
        if(unavailable) execl("./build/argos-gps-matcher","argos-gps-matcher",fixture,state,"--replay","--offline","--osrm-port","9",(char *)NULL);
        else execl("./build/argos-gps-matcher","argos-gps-matcher",fixture,state,"--replay",(char *)NULL);
        _exit(127);
    }
}
static void await_exit(void) {
    int status;
    for(int i=0;i<600;i++) { if(waitpid(child,&status,WNOHANG)==child) { child=-1; assert(WIFEXITED(status) && !WEXITSTATUS(status)); return; } delay(); }
    stop_child(); assert(!"Child did not exit");
}
static void add_stream(jsCtx *js,const char *name,const char *subject) {
    jsStreamInfo *info=NULL; jsErrCode error=0;
    assert(js_GetStreamInfo(&info,js,name,NULL,&error)!=NATS_OK && error==JSStreamNotFoundErr);
    jsStreamConfig cfg; jsStreamConfig_Init(&cfg); cfg.Name=name; cfg.Subjects=&subject; cfg.SubjectsLen=1;
    cfg.Storage=js_FileStorage; cfg.MaxMsgs=100; cfg.Duplicates=120000000000LL;
    assert(js_AddStream(&info,js,&cfg,NULL,&error)==NATS_OK); jsStreamInfo_Destroy(info);
}
static void assert_messages(jsCtx *js,int expected) {
    jsStreamInfo *info=NULL; jsErrCode error=0;
    assert(js_GetStreamInfo(&info,js,"ARGOS_GPS_MATCH_TEST",NULL,&error)==NATS_OK);
    assert(info->State.Msgs==(uint64_t)expected); jsStreamInfo_Destroy(info);
}
static void send_line(int fd,const char *line) { assert(send(fd,line,strlen(line),0)==(ssize_t)strlen(line)); }
int main(void) {
    const char *url=getenv("NATS_TEST_URL"),*fixture=getenv("TEST_FIXTURE_PATH");
    assert(url && fixture && strstr(url,"127.0.0.1:") && !strstr(url,":14222") && !strstr(url,":4222"));
    atexit(stop_child); signal(SIGPIPE,SIG_IGN);
    assert(!setenv("NATS_URL",url,1)); assert(!setenv("NATS_USER","",1)); assert(!setenv("NATS_PASSWORD","",1));
    char folder[]="/tmp/argos-pipeline-XXXXXX"; assert(mkdtemp(folder));
    char state[256]; snprintf(state,sizeof state,"%s/matches.sqlite3",folder);
    run_matcher(fixture,state,1); await_value(state,"SELECT cursor FROM checkpoint",0);
    sleep(2); assert(query(state,"SELECT cursor FROM checkpoint")==0); stop_child();
    natsConnection *nc=NULL; jsCtx *js=NULL; jsErrCode error=0;
    assert(natsConnection_ConnectTo(&nc,url)==NATS_OK); assert(natsConnection_JetStream(&js,nc,NULL)==NATS_OK);
    run_matcher(fixture,state,0); await_value(state,"SELECT cursor FROM checkpoint",100); stop_child();
    int expected=(int)query(state,"SELECT count(*) FROM matches"); assert(expected>=3);
    int stored_points=(int)query(state,"SELECT count(*) FROM matched_points"); assert(stored_points>0);
    assert(query(state,"SELECT sum(coalesce(json_array_length(payload,'$.timed_points'),0)) FROM matches")==stored_points);
    assert(query(state,"SELECT count(*) FROM matches WHERE published=1")==0);
    add_stream(js,"ARGOS_GPS_MATCH_TEST","argos.rider1.gps.match.test");
    run_matcher(fixture,state,0); await_exit(); assert_messages(js,expected);
    assert(query(state,"SELECT count(*) FROM matches WHERE published=0")==0);
    for(int i=1;i<=expected;i++) {
        natsMsg *message=NULL; assert(js_GetMsg(&message,js,"ARGOS_GPS_MATCH_TEST",(uint64_t)i,NULL,&error)==NATS_OK);
        cJSON *data=cJSON_ParseWithLength(natsMsg_GetData(message),(size_t)natsMsg_GetDataLength(message));
        assert(data && cJSON_IsTrue(cJSON_GetObjectItem(data,"synthetic")) && cJSON_IsTrue(cJSON_GetObjectItem(data,"inferred")));
        assert(cJSON_GetObjectItem(data,"schema_version")->valueint==2);
        cJSON_Delete(data); natsMsg_Destroy(message);
    }
    run_matcher(fixture,state,0); await_exit(); assert_messages(js,expected);
    assert(query(state,"SELECT count(*) FROM matched_points")==stored_points);
    sqlite3 *db=NULL; assert(sqlite3_open(state,&db)==SQLITE_OK);
    assert(sqlite3_exec(db,"UPDATE matches SET published=0",NULL,NULL,NULL)==SQLITE_OK); sqlite3_close(db);
    run_matcher(fixture,state,0); await_exit(); assert_messages(js,expected);
    assert(query(fixture,"SELECT count(*) FROM fix")==100 && query(fixture,"SELECT sum(fix_valid) FROM fix")==90);
    puts("PASS: real OSRM, outage checkpoint retention, missing-stream outbox, PubAck, restart, lost-ACK dedup, read-only source");

    add_stream(js,"ARGOS_GPS_LIVE","argos.rider1.gps.live");
    int listener=socket(AF_INET,SOCK_STREAM,0); assert(listener>=0);
    struct sockaddr_in address={.sin_family=AF_INET,.sin_addr.s_addr=htonl(INADDR_LOOPBACK)};
    assert(!bind(listener,(struct sockaddr *)&address,sizeof address)); assert(!listen(listener,1));
    socklen_t length=sizeof address; assert(!getsockname(listener,(struct sockaddr *)&address,&length));
    char port[16]; snprintf(port,sizeof port,"%u",ntohs(address.sin_port));
    natsSubscription *subscription=NULL; assert(natsConnection_SubscribeSync(&subscription,nc,"argos.rider1.gps.live")==NATS_OK);
    assert(natsConnection_FlushTimeout(nc,2000)==NATS_OK);
    child=fork(); assert(child>=0);
    if(!child) { close(listener); execl("./build/argos-gps-live","argos-gps-live","--device","/dev/test","--gpsd-port",port,(char *)NULL); _exit(127); }
    struct timeval timeout={10,0}; assert(!setsockopt(listener,SOL_SOCKET,SO_RCVTIMEO,&timeout,sizeof timeout));
    int fd=accept(listener,NULL,NULL); assert(fd>=0); close(listener);
    assert(!setsockopt(fd,SOL_SOCKET,SO_RCVTIMEO,&timeout,sizeof timeout));
    send_line(fd,"{\"class\":\"VERSION\",\"release\":\"3.25\",\"proto_major\":3,\"proto_minor\":15}\n");
    char watch[1024]; assert(recv(fd,watch,sizeof watch,0)>0);
    struct timespec start,end; clock_gettime(CLOCK_MONOTONIC,&start);
    send_line(fd,"{\"class\":\"TPV\",\"device\":\"/dev/test\",\"mode\":2,\"time\":\"2026-10-11T06:00:00.000Z\",\"lat\":37.65,\"lon\":126.77}\n");
    natsMsg *message=NULL; assert(natsSubscription_NextMsg(&message,subscription,3000)==NATS_OK);
    clock_gettime(CLOCK_MONOTONIC,&end); double latency=(end.tv_sec-start.tv_sec)*1000.0+(end.tv_nsec-start.tv_nsec)/1e6;
    assert(latency<1000);
    cJSON *data=cJSON_ParseWithLength(natsMsg_GetData(message),(size_t)natsMsg_GetDataLength(message));
    assert(data && cJSON_IsTrue(cJSON_GetObjectItem(data,"fix_valid"))); cJSON_Delete(data); natsMsg_Destroy(message);
    send_line(fd,"{\"class\":\"TPV\",\"device\":\"/dev/other\",\"mode\":1}\n");
    assert(natsSubscription_NextMsg(&message,subscription,400)==NATS_TIMEOUT);
    send_line(fd,"{\"class\":\"TPV\",\"device\":\"/dev/test\",\"mode\":1}\n");
    assert(natsSubscription_NextMsg(&message,subscription,3000)==NATS_OK);
    data=cJSON_ParseWithLength(natsMsg_GetData(message),(size_t)natsMsg_GetDataLength(message));
    assert(data && cJSON_IsFalse(cJSON_GetObjectItem(data,"fix_valid")) && cJSON_IsNull(cJSON_GetObjectItem(data,"latitude")));
    cJSON_Delete(data); natsMsg_Destroy(message); close(fd); stop_child(); natsSubscription_Destroy(subscription);
    printf("PASS: GPSD-to-live JetStream %.1f ms, no minute batch, foreign-device filtering and honest no-fix state\n",latency);
    assert(js_DeleteStream(js,"ARGOS_GPS_MATCH_TEST",NULL,&error)==NATS_OK);
    assert(js_DeleteStream(js,"ARGOS_GPS_LIVE",NULL,&error)==NATS_OK);
    jsCtx_Destroy(js); natsConnection_Destroy(nc); nats_Close();
    const char *names[]={"matches.sqlite3","matches.sqlite3-wal","matches.sqlite3-shm","matches.sqlite3.lock"};
    for(size_t i=0;i<sizeof names/sizeof names[0];i++) { char p[256]; snprintf(p,sizeof p,"%s/%s",folder,names[i]); unlink(p); }
    assert(!rmdir(folder)); return 0;
}
