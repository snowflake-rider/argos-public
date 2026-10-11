/* GPSD, UWB, rear radar and LoRa -> JetStream. No disk state.
 * GPS is retried until acknowledged; other telemetry is best effort so that a
 * rejected event can never hold GPS back. Requests to the Mac OSRM engine run
 * separately from sensor reads. The same latest readings are also pushed to
 * the rider's phone as UDP datagrams; nothing is received on that socket. */
#define _GNU_SOURCE
#include "gps_bus.h"
#include "gpsd_reader.h"
#include "gps_protobuf.h"
#include "gps_session.h"
#include "uwb_sensor.h"
#include "match_event.h"
#include "osrm_client.h"
#include <pb_encode.h>
#include <pthread.h>
#include <stdatomic.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <math.h>
#include <arpa/inet.h>
#include <sys/socket.h>
#include <sys/time.h>

#ifdef ARGOS_STREAM_TEST
#define SYNTHETIC 1
#define SUBJECT_ROOT "sim.direct"
#define RAW_STREAM "SIM_DIRECT_RIDER%d_GPS"
#define MATCH_STREAM "SIM_DIRECT_MATCHED"
#define LIVE_STREAM "SIM_DIRECT_LIVE"
#define EVENT_STREAM "SIM_DIRECT_EVENTS"
#else
#define SYNTHETIC 0
#define SUBJECT_ROOT "argos"
#define RAW_STREAM "ARGOS_RIDER%d_GPS"
#define MATCH_STREAM "ARGOS_GPS_MATCHED"
#define LIVE_STREAM "ARGOS_GPS_LIVE"
#define EVENT_STREAM "ARGOS_EVENTS"
#endif
#define QUEUE_CAP 2048
#define QUEUE_BYTES (4 * 1024 * 1024)
#define FIX_CAP 512
enum { RAW=0, MATCHED=1, UWB=2, RADAR=3, LORA=4, PUBLISH_KINDS=5 };
static const char *const telemetry_names[PUBLISH_KINDS]={NULL,NULL,"uwb","radar","lora"};
typedef struct {
    char *bytes;
    size_t length;
    int kind;
    char id[192];
} message;
typedef struct {
    pthread_mutex_t mutex;
    message queue[QUEUE_CAP];
    size_t head, count, bytes;
    match_fix fixes[FIX_CAP];
    size_t fix_head, fix_count;
    uint64_t acknowledged[PUBLISH_KINDS], dropped, match_dropped, match_deferred, telemetry_dropped;
    int64_t last_ack_ms, refused_until[PUBLISH_KINDS];
    bool connected;
    cJSON *gps, *uwb;
    char *live;
    int rider;
    uint16_t peer;
    char session[33], identity[37];
    const char *device, *gpsd_port, *uwb_port, *status_path, *lora_status;
    int radar_port;
    cJSON *manifest;
    osrm_options osrm;
    int push_fd;
    struct sockaddr_in push_to;
    char host[64];
    atomic_uint_fast64_t push_seq, push_sent, push_failed;
} stream_state;
static atomic_bool stopping;
static void stop_stream(int sig) { (void)sig; atomic_store(&stopping,true); }
static int64_t milliseconds(void) {
    struct timespec now; clock_gettime(CLOCK_REALTIME,&now);
    return now.tv_sec*1000LL+now.tv_nsec/1000000;
}
static void pause_ms(long ms) {
    struct timespec t={ms/1000,(ms%1000)*1000000}; nanosleep(&t,NULL);
}
static int64_t point_time(const gps_data_point *p) {
    if (!p->datetime_valid) return 0;
    struct tm t={.tm_year=p->year-1900,.tm_mon=p->month-1,.tm_mday=p->day,
        .tm_hour=p->hour,.tm_min=p->minute,.tm_sec=(int)p->second};
    return (int64_t)timegm(&t)*1000+(int64_t)llround((p->second-floor(p->second))*1000);
}
/* On overflow retain the earlier unacknowledged messages and report new drops.
 * The publisher owns the head until ACK; producers never overwrite it. */
static int enqueue(stream_state *s,int kind,const char *id,char *bytes,size_t length) {
    if (!bytes) return -1;
    pthread_mutex_lock(&s->mutex);
    /* A telemetry kind the broker just refused is skipped for a minute, so its
     * publish timeouts cannot delay GPS. */
    if (s->count==QUEUE_CAP || length>QUEUE_BYTES-s->bytes || milliseconds()<s->refused_until[kind]) {
        if (kind>MATCHED) s->telemetry_dropped++;
        if (kind==RAW) s->dropped++;
        if (kind==RAW && (s->dropped==1 || s->dropped%60==0))
            fprintf(stderr,"RAM publish queue full; dropped=%llu\n",(unsigned long long)s->dropped);
        pthread_mutex_unlock(&s->mutex); free(bytes); return -1;
    }
    message *m=&s->queue[(s->head+s->count)%QUEUE_CAP];
    *m=(message){.bytes=bytes,.length=length,.kind=kind};
    snprintf(m->id,sizeof m->id,"%s",id);
    s->count++; s->bytes+=length;
    pthread_mutex_unlock(&s->mutex); return 0;
}
/* The phone feed is unauthenticated plaintext, so it may only leave through
 * Tailscale (100.64.0.0/10), which encrypts it and restricts who receives it.
 * Loopback is accepted for tests. */
static int push_configure(stream_state *s,const char *target) {
    s->push_fd=-1;
    if (!target || !*target) return 0;
    char host[32]; unsigned port=0; int used=0;
    if (sscanf(target,"%31[0-9.]:%5u%n",host,&port,&used)!=2 || target[used] || !port || port>65535 ||
        inet_pton(AF_INET,host,&s->push_to.sin_addr)!=1) return -1;
    uint32_t address=ntohl(s->push_to.sin_addr.s_addr);
    if ((address>>22)!=(0x64400000u>>22) && (address>>24)!=127) return -1;
    s->push_to.sin_family=AF_INET; s->push_to.sin_port=htons((uint16_t)port);
    s->push_fd=socket(AF_INET,SOCK_DGRAM|SOCK_CLOEXEC,0);
    return s->push_fd<0 ? -1:0;
}
/* One datagram per sensor reading. A lost or late datagram is superseded by
 * the next one; the sequence and send time let the phone detect a silent feed. */
static void push(stream_state *s,const char *kind,const cJSON *body) {
    if (s->push_fd<0 || !body) return;
    cJSON *j=cJSON_CreateObject();
    cJSON_AddNumberToObject(j,"v",1); cJSON_AddStringToObject(j,"kind",kind);
    cJSON_AddStringToObject(j,"device",s->host); cJSON_AddNumberToObject(j,"rider_id",s->rider);
    cJSON_AddStringToObject(j,"session",s->session);
    cJSON_AddNumberToObject(j,"seq",(double)(atomic_fetch_add(&s->push_seq,1)+1));
    cJSON_AddNumberToObject(j,"sent_at_ms",(double)milliseconds());
    cJSON_AddItemToObject(j,"body",cJSON_Duplicate(body,1));
    char *bytes=cJSON_PrintUnformatted(j); cJSON_Delete(j);
    size_t length=bytes ? strlen(bytes):0;
    if (length && sendto(s->push_fd,bytes,length,MSG_DONTWAIT|MSG_NOSIGNAL,
            (const struct sockaddr *)&s->push_to,sizeof s->push_to)==(ssize_t)length) atomic_fetch_add(&s->push_sent,1);
    else atomic_fetch_add(&s->push_failed,1);
    free(bytes);
}
static char *raw_payload(const stream_state *s,const gps_data_point *p,uint64_t seq,size_t *length) {
    uint8_t *bytes=malloc(GPS_PROTOBUF_MAX_SIZE+16);
    if (!bytes) return NULL;
    if (encode_gps_protobuf(s->identity,s->rider,p,1,bytes,GPS_PROTOBUF_MAX_SIZE,length)) {
        free(bytes); return NULL;
    }
    /* This optional legacy field now carries the session's source sequence. */
    pb_ostream_t extra=pb_ostream_from_buffer(bytes+*length,16);
    if (!pb_encode_tag(&extra,PB_WT_VARINT,5) || !pb_encode_varint(&extra,seq)) {
        free(bytes); return NULL;
    }
    *length+=extra.bytes_written; return (char *)bytes;
}
static cJSON *gps_payload(const stream_state *s,const gps_data_point *p,uint64_t seq,int64_t received) {
    cJSON *j=cJSON_CreateObject(); char id[128],row[32];
    snprintf(id,sizeof id,"r%d:%s:gps:%llu",s->rider,s->session,(unsigned long long)seq);
    snprintf(row,sizeof row,"%llu",(unsigned long long)seq);
    cJSON_AddNumberToObject(j,"schema_version",1); cJSON_AddStringToObject(j,"type","gps.live");
    cJSON_AddStringToObject(j,"event_id",id); cJSON_AddNumberToObject(j,"rider_id",s->rider);
    cJSON_AddStringToObject(j,"device",s->device); cJSON_AddStringToObject(j,"source","gpsd-direct");
    cJSON_AddStringToObject(j,"session",s->session); cJSON_AddStringToObject(j,"row_id",row);
    cJSON_AddNumberToObject(j,"sequence",(double)seq); cJSON_AddBoolToObject(j,"synthetic",SYNTHETIC);
    cJSON_AddBoolToObject(j,"inferred",false); cJSON_AddBoolToObject(j,"fix_valid",p->position_valid);
    cJSON_AddNumberToObject(j,"received_at_ms",(double)received);
    cJSON_AddNumberToObject(j,"recorded_at_ms",(double)received);
    int64_t ts=point_time(p);
    if (ts>0) cJSON_AddNumberToObject(j,"ts_ms",(double)ts); else cJSON_AddNullToObject(j,"ts_ms");
    if (p->position_valid) {
        cJSON_AddNumberToObject(j,"latitude",p->latitude_deg); cJSON_AddNumberToObject(j,"longitude",p->longitude_deg);
    } else { cJSON_AddNullToObject(j,"latitude"); cJSON_AddNullToObject(j,"longitude"); }
    if (p->speed_valid) cJSON_AddNumberToObject(j,"speed_kmh",p->speed_kmh);
    if (p->course_valid) cJSON_AddNumberToObject(j,"course_deg",p->course_deg);
    if (p->altitude_valid) cJSON_AddNumberToObject(j,"altitude_m",p->altitude_m);
    cJSON_AddNumberToObject(j,"satellites_used",p->satellites_used);
    cJSON_AddNumberToObject(j,"fix_quality",p->fix_quality);
    if (p->hdop>0) cJSON_AddNumberToObject(j,"hdop",p->hdop);
    return j;
}
static void *read_gps(void *arg) {
    stream_state *s=arg; uint64_t seq=0;
    if (prepare_gpsd_reader(s->gpsd_port,s->device)) { atomic_store(&stopping,true); return NULL; }
    while (!atomic_load(&stopping)) {
        gps_data_point p;
        if (read_gpsd(&p)) { pause_ms(1000); continue; }
        if (atomic_load(&stopping)) break;
        ++seq; cJSON *j=gps_payload(s,&p,seq,milliseconds());
        const char *id=cJSON_GetObjectItemCaseSensitive(j,"event_id")->valuestring;
        size_t length=0; char *bytes=raw_payload(s,&p,seq,&length);
        int queued=enqueue(s,RAW,id,bytes,length);
        char *live=cJSON_PrintUnformatted(j); push(s,"gps",j);
        cJSON_ReplaceItemInObjectCaseSensitive(j,"fix_valid",cJSON_CreateNumber(p.position_valid));
        pthread_mutex_lock(&s->mutex);
        cJSON_Delete(s->gps); s->gps=j; free(s->live); s->live=live;
        int64_t ts=point_time(&p);
        if (!queued && p.position_valid && ts>0 && p.hdop<=10) {
            if (s->fix_count<FIX_CAP) {
                match_fix *f=&s->fixes[(s->fix_head+s->fix_count)%FIX_CAP];
                *f=(match_fix){.row=(int64_t)seq,.ts_ms=ts,.latitude=p.latitude_deg,.longitude=p.longitude_deg};
                strcpy(f->session,s->session); s->fix_count++;
            } else s->match_dropped++;
        }
        pthread_mutex_unlock(&s->mutex);
    }
    close_gpsd_reader(); return NULL;
}
static cJSON *uwb_payload(const stream_state *s,const uwb_reading *r,uint64_t seq) {
    cJSON *j=cJSON_CreateObject(); char id[128],peer[8],wire[8];
    snprintf(id,sizeof id,"r%d:%s:uwb:%llu",s->rider,s->session,(unsigned long long)seq);
    snprintf(peer,sizeof peer,"%04X",r->peer_address); snprintf(wire,sizeof wire,"%04X",r->wire_address);
    cJSON_AddNumberToObject(j,"schema_version",1); cJSON_AddStringToObject(j,"type","uwb.range");
    cJSON_AddStringToObject(j,"event_id",id); cJSON_AddNumberToObject(j,"rider_id",s->rider);
    cJSON_AddStringToObject(j,"session",s->session); cJSON_AddNumberToObject(j,"sequence",(double)seq);
    cJSON_AddBoolToObject(j,"synthetic",SYNTHETIC); cJSON_AddBoolToObject(j,"inferred",false);
    cJSON_AddStringToObject(j,"port",s->uwb_port); cJSON_AddStringToObject(j,"peer_address",peer);
    cJSON_AddStringToObject(j,"wire_address",wire);
    cJSON_AddNumberToObject(j,"received_at_ms",(double)milliseconds());
    cJSON_AddNumberToObject(j,"distance_m",r->distance_cm/100.0);
    if (r->has_snr) cJSON_AddNumberToObject(j,"snr_db",r->snr_db); else cJSON_AddNullToObject(j,"snr_db");
    cJSON_AddBoolToObject(j,"sleep_mode",r->sleep_mode); cJSON_AddNumberToObject(j,"slot",r->slot);
    return j;
}
static void *read_uwb(void *arg) {
    stream_state *s=arg; uwb_sensor sensor={.fd=-1}; uint64_t seq=0;
    while (!atomic_load(&stopping)) {
        if (sensor.fd<0 && uwb_open(&sensor,s->uwb_port)) { pause_ms(1000); continue; }
        char line[1024]; int rc=uwb_read_line(&sensor,line,sizeof line,200);
        if (rc<0) { uwb_close(&sensor); pause_ms(1000); continue; }
        uwb_reading r;
        if (rc!=1 || !uwb_parse(line,&r) || r.peer_address!=s->peer) continue;
        cJSON *j=uwb_payload(s,&r,++seq); char *bytes=cJSON_PrintUnformatted(j);
        enqueue(s,UWB,cJSON_GetObjectItemCaseSensitive(j,"event_id")->valuestring,bytes,bytes ? strlen(bytes):0);
        push(s,"uwb",j);
        pthread_mutex_lock(&s->mutex); cJSON_Delete(s->uwb); s->uwb=j; pthread_mutex_unlock(&s->mutex);
    }
    uwb_close(&sensor); return NULL;
}
/* Wraps a snapshot from another local Argos process as one telemetry event. */
static char *telemetry_payload(const stream_state *s,int kind,uint64_t seq,cJSON *body,char *id,size_t id_size) {
    cJSON *j=cJSON_CreateObject(); char type[32];
    snprintf(id,id_size,"r%d:%s:%s:%llu",s->rider,s->session,telemetry_names[kind],(unsigned long long)seq);
    snprintf(type,sizeof type,"%s.status",telemetry_names[kind]);
    cJSON_AddNumberToObject(j,"schema_version",1); cJSON_AddStringToObject(j,"type",type);
    cJSON_AddStringToObject(j,"event_id",id); cJSON_AddNumberToObject(j,"rider_id",s->rider);
    cJSON_AddStringToObject(j,"session",s->session); cJSON_AddNumberToObject(j,"sequence",(double)seq);
    cJSON_AddBoolToObject(j,"synthetic",SYNTHETIC); cJSON_AddBoolToObject(j,"inferred",false);
    cJSON_AddNumberToObject(j,"observed_at_ms",(double)milliseconds());
    cJSON_AddItemToObject(j,telemetry_names[kind],body);
    char *bytes=cJSON_PrintUnformatted(j); cJSON_Delete(j); return bytes;
}
/* Minimal loopback HTTP/1.0 GET for the radar receiver's JSON API. */
static cJSON *local_json(int port,const char *path) {
    int fd=socket(AF_INET,SOCK_STREAM|SOCK_CLOEXEC,0); if (fd<0) return NULL;
    struct timeval limit={.tv_usec=500000};
    setsockopt(fd,SOL_SOCKET,SO_RCVTIMEO,&limit,sizeof limit); setsockopt(fd,SOL_SOCKET,SO_SNDTIMEO,&limit,sizeof limit);
    struct sockaddr_in address={.sin_family=AF_INET,.sin_port=htons((uint16_t)port),.sin_addr.s_addr=htonl(INADDR_LOOPBACK)};
    char request[128],response[65536]; size_t used=0; ssize_t n;
    int length=snprintf(request,sizeof request,"GET %s HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n",path);
    if (connect(fd,(struct sockaddr *)&address,sizeof address) || send(fd,request,(size_t)length,MSG_NOSIGNAL)!=length) { close(fd); return NULL; }
    while (used<sizeof response-1 && (n=recv(fd,response+used,sizeof response-1-used,0))>0) used+=(size_t)n;
    close(fd); response[used]=0;
    char *body=strstr(response,"\r\n\r\n");
    return body ? cJSON_Parse(body+4):NULL;
}
static cJSON *file_json(const char *path) {
    char bytes[16385]; FILE *file=fopen(path,"rb"); if (!file) return NULL;
    size_t length=fread(bytes,1,sizeof bytes-1,file); fclose(file); bytes[length]=0;
    return length<sizeof bytes-1 ? cJSON_Parse(bytes):NULL;
}
/* A snapshot is new when its receive time or state changed since the last one sent. */
static bool changed(const cJSON *body,const char *state_key,char *last,size_t size) {
    const cJSON *at=cJSON_GetObjectItemCaseSensitive(body,"received_at_ms");
    const cJSON *state=cJSON_GetObjectItemCaseSensitive(body,state_key);
    char now[96];
    snprintf(now,sizeof now,"%.0f/%s",cJSON_IsNumber(at) ? at->valuedouble:-1,
        cJSON_IsString(state) ? state->valuestring:cJSON_IsTrue(state) ? "true":"false");
    if (!strcmp(now,last)) return false;
    snprintf(last,size,"%s",now); return true;
}
/* Receiver diagnostics the phone does not use; dropping them keeps a typical
 * ten-target frame under Tailscale's 1252-byte datagram payload. */
static void push_radar(stream_state *s,const cJSON *radar) {
    if (s->push_fd<0 || !cJSON_IsObject(radar)) return;
    cJSON *body=cJSON_Duplicate(radar,1);
    const char *unused[]={"sensor","device_address","alarm","frames_received","invalid_frames","connections","last_error"};
    for (size_t i=0;i<sizeof unused/sizeof *unused;i++) cJSON_DeleteItemFromObjectCaseSensitive(body,unused[i]);
    push(s,"radar",body); cJSON_Delete(body);
}
/* Radar and LoRa run as their own services. The phone gets the radar twice a
 * second and LoRa once a second; JetStream gets each at most once a second,
 * and only when it changed. */
static void *read_local(void *arg) {
    stream_state *s=arg; uint64_t radar_seq=0,lora_seq=0; char radar_last[96]="",lora_last[96]="",id[192];
    for (unsigned tick=0;!atomic_load(&stopping);tick++) {
        cJSON *radar=s->radar_port ? local_json(s->radar_port,"/latest"):NULL;
        push_radar(s,radar);
        if (tick%2==0 && cJSON_IsObject(radar) && changed(radar,"state",radar_last,sizeof radar_last)) {
            char *bytes=telemetry_payload(s,RADAR,++radar_seq,radar,id,sizeof id); radar=NULL;
            enqueue(s,RADAR,id,bytes,bytes ? strlen(bytes):0);
        }
        cJSON_Delete(radar);
        if (tick%2==0) {
            cJSON *lora=s->lora_status ? file_json(s->lora_status):NULL;
            if (cJSON_IsObject(lora)) push(s,"lora",lora);
            if (cJSON_IsObject(lora) && changed(lora,"connected",lora_last,sizeof lora_last)) {
                char *bytes=telemetry_payload(s,LORA,++lora_seq,lora,id,sizeof id); lora=NULL;
                enqueue(s,LORA,id,bytes,bytes ? strlen(bytes):0);
            }
            cJSON_Delete(lora);
        }
        pause_ms(500);
    }
    return NULL;
}
static void *match_gps(void *arg) {
    stream_state *s=arg; match_window w={0}; char *pending=NULL; char id[192];
    while (!atomic_load(&stopping)) {
        if (pending) {
            /* Match outputs retry in this worker if the shared publish queue is full. */
            char *copy=strdup(pending);
            if (enqueue(s,MATCHED,id,copy,copy ? strlen(copy):0)) { pause_ms(1000); continue; }
            free(pending); pending=NULL; w.points[0]=w.points[w.count-1]; w.count=1;
        }
        if (w.count<2) {
            pthread_mutex_lock(&s->mutex);
            if (s->fix_count) {
                w.points[w.count++]=s->fixes[s->fix_head];
                s->fix_head=(s->fix_head+1)%FIX_CAP; s->fix_count--;
            }
            pthread_mutex_unlock(&s->mutex);
            if (w.count<2) { pause_ms(100); continue; }
        }
        const char *status=match_boundary(&w.points[0],&w.points[1]);
        w.reason=status; cJSON *response=NULL;
        if (!status) {
            osrm_trace_point trace[2];
            for (size_t i=0;i<2;i++) trace[i]=(osrm_trace_point){w.points[i].latitude,w.points[i].longitude,w.points[i].ts_ms/1000};
            char *json=malloc(512*1024); size_t size=0;
            if (!json) { pause_ms(1000); continue; }
            osrm_status result=osrm_request_match(trace,2,&s->osrm,json,512*1024,&size);
            if (result==OSRM_OK || result==OSRM_HTTP_ERROR) response=cJSON_ParseWithLength(json,size);
            free(json); status=match_validate(response,w.points,2);
            if ((result!=OSRM_OK && strcmp(status,"no_match")) || !strcmp(status,"invalid_response")) {
                pthread_mutex_lock(&s->mutex); s->match_deferred++; pthread_mutex_unlock(&s->mutex);
                cJSON_Delete(response); pause_ms(1000); continue;
            }
        }
        pending=match_event_payload(&w,status,response,s->manifest,s->rider,SYNTHETIC,1000,id);
        cJSON_Delete(response);
        if (pending && strlen(pending)>512*1024) {
            free(pending); pending=match_event_payload(&w,"geometry_too_large",NULL,s->manifest,s->rider,SYNTHETIC,1000,id);
        }
        if (!pending) pause_ms(1000);
    }
    free(pending); return NULL;
}
/* This is a single overwritten status snapshot on /run (tmpfs), not history. */
static void write_status(stream_state *s) {
    cJSON *j=cJSON_CreateObject();
    cJSON_AddNumberToObject(j,"schema_version",1); cJSON_AddStringToObject(j,"mode","direct-jetstream");
    cJSON_AddStringToObject(j,"session",s->session); cJSON_AddNumberToObject(j,"observed_at_ms",(double)milliseconds());
    pthread_mutex_lock(&s->mutex);
    cJSON_AddItemToObject(j,"gps",s->gps ? cJSON_Duplicate(s->gps,1):cJSON_CreateNull());
    cJSON_AddItemToObject(j,"uwb",s->uwb ? cJSON_Duplicate(s->uwb,1):cJSON_CreateNull());
    cJSON *p=cJSON_AddObjectToObject(j,"publishing");
    cJSON_AddStringToObject(p,"state",s->connected ? "available":"disconnected");
    cJSON_AddStringToObject(p,"mode","direct-jetstream");
    cJSON_AddStringToObject(p,"buffer","memory");
    cJSON_AddNumberToObject(p,"queued_messages",s->count); cJSON_AddNumberToObject(p,"queued_bytes",s->bytes);
    cJSON_AddNumberToObject(p,"dropped_messages",(double)s->dropped);
    cJSON_AddNumberToObject(p,"gps_acked",(double)s->acknowledged[RAW]);
    cJSON_AddStringToObject(p,"uwb_forwarding","enabled");
    cJSON_AddNumberToObject(p,"uwb_acked",(double)s->acknowledged[UWB]);
    cJSON_AddNumberToObject(p,"radar_acked",(double)s->acknowledged[RADAR]);
    cJSON_AddNumberToObject(p,"lora_acked",(double)s->acknowledged[LORA]);
    cJSON_AddNumberToObject(p,"telemetry_dropped",(double)s->telemetry_dropped);
    cJSON_AddNumberToObject(p,"matched_acked",(double)s->acknowledged[MATCHED]);
    cJSON_AddNumberToObject(p,"last_ack_ms",(double)s->last_ack_ms);
    cJSON_AddNumberToObject(p,"match_pending",s->fix_count);
    cJSON_AddNumberToObject(p,"match_dropped",(double)s->match_dropped);
    cJSON_AddNumberToObject(p,"match_deferred",(double)s->match_deferred);
    cJSON_AddStringToObject(p,"downstream_commit","not_checked"); cJSON_AddBoolToObject(p,"delivery_verified",false);
    cJSON_AddStringToObject(p,"phone_push",s->push_fd<0 ? "disabled":"enabled");
    cJSON_AddNumberToObject(p,"phone_push_sent",(double)atomic_load(&s->push_sent));
    cJSON_AddNumberToObject(p,"phone_push_failed",(double)atomic_load(&s->push_failed));
    pthread_mutex_unlock(&s->mutex);
    char *bytes=cJSON_PrintUnformatted(j); cJSON_Delete(j);
    if (!bytes) return;
    char tmp[4096]; snprintf(tmp,sizeof tmp,"%s.tmp",s->status_path);
    FILE *f=fopen(tmp,"w");
    if (f) {
        bool ok=fputs(bytes,f)>=0;
        if (fclose(f)) ok=false;
        if (ok) rename(tmp,s->status_path);
    }
    free(bytes);
}
int main(void) {
#ifdef ARGOS_STREAM_TEST
    const char *test_url=getenv("NATS_URL");
    if (!test_url || !strstr(test_url,"127.0.0.1:") || strstr(test_url,":14222") || strstr(test_url,":4222")) return 2;
#endif
    gps_bus bus={0};
    if (gps_bus_configure(&bus)) return 2;
    static stream_state s={.mutex=PTHREAD_MUTEX_INITIALIZER};
    if (push_configure(&s,getenv("ARGOS_PHONE_UDP"))) {
        fprintf(stderr,"ARGOS_PHONE_UDP must be a Tailscale IPv4 address and port, e.g. 100.64.0.1:8770\n"); return 2;
    }
    if (gethostname(s.host,sizeof s.host-1)) strcpy(s.host,"unknown");
    s.host[strcspn(s.host,".")]=0;
    s.rider=bus.rider; s.peer=s.rider==1 ? 0xAA02:0xAA01;
    s.device=getenv("GPSD_DEVICE"); s.uwb_port=getenv("UWB_DEVICE");
    s.gpsd_port=getenv("GPSD_PORT"); if (!s.gpsd_port) s.gpsd_port="2947";
    s.status_path=getenv("ARGOS_STREAM_STATUS");
    s.lora_status=getenv("LORA_STATUS");
    const char *radar=getenv("RADAR_PORT"); if (radar) s.radar_port=atoi(radar);
    if (s.radar_port<0 || s.radar_port>65535) return 2;
    const char *manifest=getenv("OSRM_MANIFEST"),*port=getenv("OSRM_PORT");
    s.osrm=(osrm_options){15000,10,15};
    if (port) {
        char *end; long value=strtol(port,&end,10);
        if (*end || value<1 || value>65535) return 2;
        s.osrm.port=(unsigned)value;
    }
    if (!s.device || !s.uwb_port || !s.status_path || !manifest) {
        fprintf(stderr,"GPSD_DEVICE, UWB_DEVICE, ARGOS_STREAM_STATUS and OSRM_MANIFEST required\n"); return 2;
    }
    FILE *file=fopen(manifest,"rb"); if (!file) return 2;
    char content[16384]; size_t length=fread(content,1,sizeof content,file); fclose(file);
    s.manifest=length<sizeof content ? cJSON_ParseWithLength(content,length):NULL;
    const cJSON *profile=cJSON_GetObjectItemCaseSensitive(s.manifest,"profile");
    if (!cJSON_IsString(profile) || strcmp(profile->valuestring,"bicycle-no-transit")) return 2;
    char uuid[37]; if (create_gps_session_id(uuid)) return 1;
    for (size_t i=0,j=0;i<36;i++) if (uuid[i]!='-') s.session[j++]=uuid[i];
#ifdef ARGOS_STREAM_TEST
    memcpy(s.session,"sim-",4);
#endif
    snprintf(s.identity,sizeof s.identity,"r%d-%s",s.rider,s.session);
    signal(SIGTERM,stop_stream); signal(SIGINT,stop_stream); signal(SIGPIPE,SIG_IGN);
    pthread_t gps,uwb,matcher,local;
    if (pthread_create(&gps,NULL,read_gps,&s)) return 1;
    if (pthread_create(&uwb,NULL,read_uwb,&s)) { atomic_store(&stopping,true); pthread_join(gps,NULL); return 1; }
    if (pthread_create(&matcher,NULL,match_gps,&s)) {
        atomic_store(&stopping,true); pthread_join(gps,NULL); pthread_join(uwb,NULL); return 1;
    }
    if (pthread_create(&local,NULL,read_local,&s)) {
        atomic_store(&stopping,true); pthread_join(gps,NULL); pthread_join(uwb,NULL); pthread_join(matcher,NULL); return 1;
    }
    printf("Direct JetStream started rider=%d session=%s; RAM only; phone push %s\n",s.rider,s.session,
        s.push_fd<0 ? "disabled":"enabled"); fflush(stdout);
    int64_t retry=0,status_at=0,live_at=0;
    char subjects[PUBLISH_KINDS][64],streams[PUBLISH_KINDS][64],live_subject[64];
    snprintf(subjects[RAW],64,SUBJECT_ROOT ".rider%d.gps.batch",s.rider);
    snprintf(subjects[MATCHED],64,SUBJECT_ROOT ".rider%d.gps.matched",s.rider);
    snprintf(streams[RAW],64,RAW_STREAM,s.rider);
    strcpy(streams[MATCHED],MATCH_STREAM);
    for (int kind=UWB;kind<PUBLISH_KINDS;kind++) {
        snprintf(subjects[kind],64,SUBJECT_ROOT ".rider%d.telemetry.%s",s.rider,telemetry_names[kind]);
        strcpy(streams[kind],EVENT_STREAM);
    }
    snprintf(live_subject,sizeof live_subject,SUBJECT_ROOT ".rider%d.gps.live",s.rider);
    while (!atomic_load(&stopping)) {
        int64_t now=milliseconds();
        if (!bus.connection && now>=retry) { gps_bus_connect(&bus,0); retry=now+2000; }
        pthread_mutex_lock(&s.mutex);
        s.connected=bus.connection && natsConnection_Status(bus.connection)==NATS_CONN_STATUS_CONNECTED;
        bool connected=s.connected; message m={0}; if (s.count) m=s.queue[s.head];
        bool refused=m.bytes && now<s.refused_until[m.kind];
        char *live=connected && now>=live_at && s.live ? strdup(s.live):NULL;
        pthread_mutex_unlock(&s.mutex);
        if (live) {
            jsPubOptions options; jsPubOptions_Init(&options); options.ExpectStream=LIVE_STREAM; options.MaxWait=2000;
            js_PublishAsync(bus.js,live_subject,live,(int)strlen(live),&options); free(live); live_at=now+1000;
        }
        if (connected && m.bytes) {
            jsPubOptions options; jsPubOptions_Init(&options);
            options.ExpectStream=streams[m.kind]; options.MsgId=m.id; options.MaxWait=2000;
            jsPubAck *ack=NULL; jsErrCode error=0;
            natsStatus result=refused ? NATS_ERR:js_Publish(&ack,bus.js,subjects[m.kind],m.bytes,(int)m.length,&options,&error);
            jsPubAck_Destroy(ack);
            if (result==NATS_OK || m.kind>MATCHED) {
                pthread_mutex_lock(&s.mutex);
                s.head=(s.head+1)%QUEUE_CAP; s.count--; s.bytes-=m.length;
                if (result==NATS_OK) { s.acknowledged[m.kind]++; s.last_ack_ms=milliseconds(); }
                else {
                    s.telemetry_dropped++;
                    if (!refused) {
                        s.refused_until[m.kind]=milliseconds()+60000;
                        fprintf(stderr,"Telemetry %s not accepted: status=%s code=%d; skipping it for 60s, dropped=%llu\n",
                            telemetry_names[m.kind],natsStatus_GetText(result),error,(unsigned long long)s.telemetry_dropped);
                    }
                }
                pthread_mutex_unlock(&s.mutex); free(m.bytes);
            } else {
                fprintf(stderr,"JetStream retry kind=%d status=%s code=%d; retained in RAM\n",m.kind,natsStatus_GetText(result),error);
                pause_ms(1000);
            }
        } else pause_ms(20);
        if (now>=status_at) { write_status(&s); status_at=now+1000; }
    }
    pthread_join(gps,NULL); pthread_join(uwb,NULL); pthread_join(matcher,NULL); pthread_join(local,NULL);
    write_status(&s);
    fprintf(stderr,"Stopped; unpublished RAM messages=%zu pending GPS matches=%zu\n",s.count,s.fix_count);
    for (size_t i=0;i<s.count;i++) free(s.queue[(s.head+i)%QUEUE_CAP].bytes);
    cJSON_Delete(s.gps); cJSON_Delete(s.uwb); cJSON_Delete(s.manifest); free(s.live);
    if (s.push_fd>=0) close(s.push_fd);
    gps_bus_close(&bus); nats_Close(); return 0;
}
