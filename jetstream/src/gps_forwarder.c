/* Follow committed GPS rows. A separate SQLite outbox retains exact bytes
 * until a JetStream PubAck; source GPS tables are always opened read-only.
 * First start begins at the current tail. No historical backfill is implicit. */
#define _POSIX_C_SOURCE 200809L
#include "gps_protobuf.h"
#include <nats.h>
#include <pb_encode.h>
#include <sqlite3.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <sys/file.h>
#include <fcntl.h>
#include <unistd.h>
#include <ctype.h>

typedef struct { int user_id; const char *prefix, *subject, *stream, *inbox, *name; } rider_profile;
static const rider_profile profiles[] = {
    {1,"r1-","argos.rider1.gps.batch","ARGOS_RIDER1_GPS","_INBOX.rider1","pi0805-gps-forwarder"},
    {2,"r2-","argos.rider2.gps.batch","ARGOS_RIDER2_GPS","_INBOX.rider2","pi2304-gps-forwarder"}
};
static const rider_profile *profile = &profiles[0];
static volatile sig_atomic_t stopping;
static void stop(int sig) { (void)sig; stopping = 1; }
static void pause_retry(void) { struct timespec t={1,0}; nanosleep(&t,NULL); }
static void pause_idle(void) { struct timespec t={0,100000000}; nanosleep(&t,NULL); }
static int exec_sql(sqlite3 *db,const char *sql) {
    int rc=sqlite3_exec(db,sql,NULL,NULL,NULL);
    if (rc!=SQLITE_OK) fprintf(stderr,"SQLite operation failed: %s\n",sqlite3_errmsg(db));
    return rc==SQLITE_OK ? 0 : -1;
}
static sqlite3_int64 max_row(sqlite3 *db) {
    sqlite3_stmt *q=NULL; sqlite3_int64 id=-1;
    if (sqlite3_prepare_v2(db,"SELECT coalesce(max(rowid),0) FROM fix",-1,&q,NULL)==SQLITE_OK &&
        sqlite3_step(q)==SQLITE_ROW) id=sqlite3_column_int64(q,0);
    sqlite3_finalize(q); return id;
}
static int session_identity(char identity[37], const char *session) {
    if (!session) return -1;
    size_t length=strlen(session);
    if (length==36) {
        /* Compact canonical UUIDs before prefixing; retain all 128 bits. */
        size_t out=3;
        memcpy(identity,profile->prefix,3);
        for (size_t i=0;i<length;++i) {
            if (i==8 || i==13 || i==18 || i==23) {
                if (session[i]!='-') return -1;
            } else {
                if (!isxdigit((unsigned char)session[i])) return -1;
                identity[out++]=session[i];
            }
        }
        identity[out]=0;
        return 0;
    }
    if (!length || length>33) return -1;
    snprintf(identity,37,"%s%s",profile->prefix,session);
    return 0;
}
static int enqueue(sqlite3 *source,sqlite3 *state,sqlite3_int64 cursor) {
    sqlite3_stmt *q=NULL,*save=NULL; int result=-1;
    const char *sql="SELECT rowid,session,ts_ms,fix_valid,latitude,longitude,altitude_m,"
        "speed_kmh,course_deg,satellites_used,hdop,fix_quality FROM fix WHERE rowid>? ORDER BY rowid LIMIT 1";
    if (sqlite3_prepare_v2(source,sql,-1,&q,NULL)!=SQLITE_OK) goto done;
    sqlite3_bind_int64(q,1,cursor);
    int step=sqlite3_step(q);
    if (step==SQLITE_DONE) { result=0; goto done; }
    if (step!=SQLITE_ROW) goto done;
    sqlite3_int64 row=sqlite3_column_int64(q,0);
    const char *session=(const char *)sqlite3_column_text(q,1);
    /* Prefix identifies the device while preserving the original recorder session. */
    char identity[37];
    if (session_identity(identity,session)) {
        fprintf(stderr,"Invalid session in GPS row %lld; checkpoint retained\n",(long long)row);
        goto done;
    }
    gps_data_point p={0};
    p.position_valid=sqlite3_column_int(q,3) && sqlite3_column_type(q,4)!=SQLITE_NULL && sqlite3_column_type(q,5)!=SQLITE_NULL;
    p.latitude_deg=sqlite3_column_double(q,4); p.longitude_deg=sqlite3_column_double(q,5);
    p.altitude_valid=sqlite3_column_type(q,6)!=SQLITE_NULL; p.altitude_m=sqlite3_column_double(q,6);
    p.speed_valid=sqlite3_column_type(q,7)!=SQLITE_NULL; p.speed_kmh=sqlite3_column_double(q,7);
    p.course_valid=sqlite3_column_type(q,8)!=SQLITE_NULL; p.course_deg=sqlite3_column_double(q,8);
    p.satellites_used=sqlite3_column_int(q,9); p.hdop=sqlite3_column_double(q,10);
    p.fix_quality=sqlite3_column_int(q,11);
    if (sqlite3_column_type(q,2)!=SQLITE_NULL) {
        sqlite3_int64 ms=sqlite3_column_int64(q,2); time_t sec=(time_t)(ms/1000); struct tm utc;
        if (!gmtime_r(&sec,&utc)) goto done;
        p.datetime_valid=true; p.year=utc.tm_year+1900; p.month=utc.tm_mon+1;
        p.day=utc.tm_mday; p.hour=utc.tm_hour; p.minute=utc.tm_min; p.second=utc.tm_sec+(ms%1000)/1000.0;
    }
    uint8_t bytes[GPS_PROTOBUF_MAX_SIZE+16]; size_t length=0;
    if (encode_gps_protobuf(identity,profile->user_id,&p,1,bytes,GPS_PROTOBUF_MAX_SIZE,&length)) {
        fprintf(stderr,"Invalid GPS row %lld; checkpoint retained\n",(long long)row); goto done;
    }
    /* GpsBatch field 5 is optional source_row_id. Append without changing the
     * shared recorder encoder; old protobuf readers safely ignore this field.
     * Repeated no-fix samples must not collapse into one identical payload. */
    pb_ostream_t extra=pb_ostream_from_buffer(bytes+length,sizeof(bytes)-length);
    if (!pb_encode_tag(&extra,PB_WT_VARINT,5) || !pb_encode_varint(&extra,(uint64_t)row)) goto done;
    length+=extra.bytes_written;
    if (sqlite3_prepare_v2(state,"UPDATE checkpoint SET pending_row=?,payload=? WHERE id=1",-1,&save,NULL)!=SQLITE_OK) goto done;
    sqlite3_bind_int64(save,1,row); sqlite3_bind_blob(save,2,bytes,(int)length,SQLITE_TRANSIENT);
    if (sqlite3_step(save)!=SQLITE_DONE) goto done;
    result=1;
done:
    sqlite3_finalize(q); sqlite3_finalize(save); return result;
}

int main(int argc,char **argv) {
    if (argc!=3) { fprintf(stderr,"Usage: %s SOURCE_SQLITE OUTBOX_SQLITE\n",argv[0]); return 2; }
    const char *url=getenv("NATS_URL"),*user=getenv("NATS_USER"),*password=getenv("NATS_PASSWORD");
    if (!url || !user || !password) { fprintf(stderr,"NATS environment credentials required\n"); return 2; }
    const char *rider=getenv("ARGOS_RIDER_ID");
    if (rider && strcmp(rider,"1") && strcmp(rider,"2")) {
        fprintf(stderr,"ARGOS_RIDER_ID must be 1 or 2\n"); return 2;
    }
    profile=&profiles[rider && !strcmp(rider,"2") ? 1 : 0];
    char lockpath[4096];
    if (snprintf(lockpath,sizeof lockpath,"%s.lock",argv[2])>=(int)sizeof lockpath) return 2;
    int lock=open(lockpath,O_CREAT|O_RDWR,0600);
    if (lock<0 || flock(lock,LOCK_EX|LOCK_NB)) { fprintf(stderr,"Forwarder already running or state unavailable\n"); return 1; }
    sqlite3 *source=NULL,*state=NULL; natsConnection *nc=NULL; natsOptions *options=NULL; jsCtx *js=NULL;
    int result=1;
    if (sqlite3_open_v2(argv[1],&source,SQLITE_OPEN_READONLY,NULL)!=SQLITE_OK ||
        sqlite3_open(argv[2],&state)!=SQLITE_OK) goto done;
    sqlite3_busy_timeout(source,5000); sqlite3_busy_timeout(state,5000);
    if (exec_sql(state,"PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL; CREATE TABLE IF NOT EXISTS checkpoint"
        "(id INTEGER PRIMARY KEY CHECK(id=1),last_row INTEGER NOT NULL,pending_row INTEGER,payload BLOB);")) goto done;
    /* Bind each durable outbox to its rider; never replay one rider's bytes
     * under another rider's subject after an environment/configuration change. */
    if (exec_sql(state,"CREATE TABLE IF NOT EXISTS publisher(id INTEGER PRIMARY KEY CHECK(id=1),rider_id INTEGER NOT NULL);")) goto done;
    char owner_sql[256];
    snprintf(owner_sql,sizeof owner_sql,"INSERT OR IGNORE INTO publisher VALUES(1,CASE WHEN EXISTS(SELECT 1 FROM checkpoint) THEN 1 ELSE %d END)",profile->user_id);
    if (exec_sql(state,owner_sql)) goto done;
    sqlite3_stmt *owner=NULL;
    bool correct_owner=sqlite3_prepare_v2(state,"SELECT rider_id FROM publisher WHERE id=1",-1,&owner,NULL)==SQLITE_OK &&
        sqlite3_step(owner)==SQLITE_ROW && sqlite3_column_int(owner,0)==profile->user_id;
    sqlite3_finalize(owner);
    if (!correct_owner) { fprintf(stderr,"Outbox belongs to another rider; configuration review required\n"); goto done; }
    sqlite3_int64 highest=max_row(source);
    if (highest<0) goto done;
    char initial[200]; snprintf(initial,sizeof initial,"INSERT OR IGNORE INTO checkpoint(id,last_row) VALUES(1,%lld)",(long long)highest);
    if (exec_sql(state,initial)) goto done;
    if (natsOptions_Create(&options)!=NATS_OK || natsOptions_SetURL(options,url)!=NATS_OK ||
        natsOptions_SetUserInfo(options,user,password)!=NATS_OK ||
        natsOptions_SetCustomInboxPrefix(options,profile->inbox)!=NATS_OK ||
        natsOptions_SetName(options,profile->name)!=NATS_OK ||
        natsOptions_SetMaxReconnect(options,-1)!=NATS_OK ||
        natsConnection_Connect(&nc,options)!=NATS_OK || natsConnection_JetStream(&js,nc,NULL)!=NATS_OK) {
        fprintf(stderr,"JetStream connection failed; pending data retained\n"); goto done;
    }
    signal(SIGINT,stop); signal(SIGTERM,stop);
    while (!stopping) {
        sqlite3_stmt *q=NULL;
        if (sqlite3_prepare_v2(state,"SELECT last_row,pending_row,payload FROM checkpoint WHERE id=1",-1,&q,NULL)!=SQLITE_OK || sqlite3_step(q)!=SQLITE_ROW) {
            sqlite3_finalize(q); goto done;
        }
        sqlite3_int64 cursor=sqlite3_column_int64(q,0);
        if (sqlite3_column_type(q,2)==SQLITE_NULL) {
            sqlite3_finalize(q);
            highest=max_row(source);
            if (highest<cursor) { fprintf(stderr,"Source database was reset/unavailable; manual checkpoint review required\n"); goto done; }
            int queued=enqueue(source,state,cursor);
            if (queued<0) goto done;
            if (!queued) pause_idle();
            continue;
        }
        sqlite3_int64 row=sqlite3_column_int64(q,1);
        jsPubOptions pub; jsPubOptions_Init(&pub); pub.ExpectStream=profile->stream;
        /* DB deduplication also survives the broker's finite deduplication window. */
        jsPubAck *ack=NULL; jsErrCode error=0;
        natsStatus sent=js_Publish(&ack,js,profile->subject,sqlite3_column_blob(q,2),sqlite3_column_bytes(q,2),&pub,&error);
        sqlite3_finalize(q); jsPubAck_Destroy(ack);
        if (sent!=NATS_OK) {
            fprintf(stderr,"JetStream publish deferred (%s, %d)\n",natsStatus_GetText(sent),error);
            pause_retry(); continue;
        }
        char update[240]; snprintf(update,sizeof update,"UPDATE checkpoint SET last_row=%lld,pending_row=NULL,payload=NULL WHERE id=1",(long long)row);
        if (exec_sql(state,update)) goto done;
        printf("Acknowledged GPS source row %lld\n",(long long)row); fflush(stdout);
    }
    result=0;
done:
    jsCtx_Destroy(js); natsConnection_Destroy(nc); natsOptions_Destroy(options); nats_Close();
    sqlite3_close(source); sqlite3_close(state); close(lock);
    return result;
}
