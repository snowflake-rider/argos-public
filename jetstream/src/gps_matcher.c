/* Independent, read-only history follower. Inferences never update fix rows. */
#define _GNU_SOURCE
#include "gps_match.h"
#include "osrm_client.h"
#include "gps_bus.h"
#include <sqlite3.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <signal.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <time.h>
#include <unistd.h>

#define MATCH_SCHEMA "PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL; PRAGMA foreign_keys=ON;" \
    "CREATE TABLE IF NOT EXISTS checkpoint(id INTEGER PRIMARY KEY CHECK(id=1),cursor INTEGER NOT NULL,anchor_row INTEGER NOT NULL);" \
    "CREATE TABLE IF NOT EXISTS matches(event_id TEXT PRIMARY KEY,payload TEXT NOT NULL,published INTEGER NOT NULL DEFAULT 0);" \
    "CREATE INDEX IF NOT EXISTS matches_pending ON matches(published) WHERE published=0;" \
    "CREATE TABLE IF NOT EXISTS matched_points(" \
    "event_id TEXT NOT NULL REFERENCES matches(event_id),point_index INTEGER NOT NULL CHECK(point_index>=0)," \
    "rider_id INTEGER NOT NULL,source_session TEXT NOT NULL,after_row INTEGER NOT NULL,before_row INTEGER NOT NULL CHECK(before_row>after_row)," \
    "ts_ms INTEGER NOT NULL CHECK(ts_ms>0),latitude REAL NOT NULL CHECK(latitude BETWEEN -90 AND 90)," \
    "longitude REAL NOT NULL CHECK(longitude BETWEEN -180 AND 180)," \
    "inferred INTEGER NOT NULL DEFAULT 1 CHECK(inferred=1),timestamps_inferred INTEGER NOT NULL DEFAULT 1 CHECK(timestamps_inferred=1)," \
    "timestamp_method TEXT NOT NULL DEFAULT 'uniform_index_v1' CHECK(timestamp_method='uniform_index_v1')," \
    "synthetic INTEGER NOT NULL CHECK(synthetic IN (0,1)),PRIMARY KEY(event_id,point_index));" \
    "CREATE INDEX IF NOT EXISTS matched_points_session_time ON matched_points(rider_id,source_session,ts_ms);"

typedef struct { match_fix points[MATCH_POINTS]; size_t count; int64_t cursor; const char *reason; } match_window;
enum { MATCH_DEFERRED = 2 };
static int sql(sqlite3 *db,const char *query) {
    if (sqlite3_exec(db,query,NULL,NULL,NULL)==SQLITE_OK) return 0;
    fprintf(stderr,"Matcher SQLite: %s\n",sqlite3_errmsg(db)); return -1;
}
static int64_t scalar(sqlite3 *db,const char *query) {
    sqlite3_stmt *q=NULL; int64_t value=-1;
    if (sqlite3_prepare_v2(db,query,-1,&q,NULL)==SQLITE_OK && sqlite3_step(q)==SQLITE_ROW) value=sqlite3_column_int64(q,0);
    sqlite3_finalize(q); return value;
}
static int read_fix(sqlite3_stmt *q,match_fix *p) {
    memset(p,0,sizeof *p); p->row=sqlite3_column_int64(q,0);
    const char *session=(const char *)sqlite3_column_text(q,1);
    if (!session || !*session || strlen(session)>=sizeof p->session) return -1;
    strcpy(p->session,session); p->ts_ms=sqlite3_column_int64(q,2);
    p->latitude=sqlite3_column_double(q,4); p->longitude=sqlite3_column_double(q,5);
    return sqlite3_column_int(q,3) && p->ts_ms>0 && sqlite3_column_type(q,4)!=SQLITE_NULL &&
        sqlite3_column_type(q,5)!=SQLITE_NULL && isfinite(p->latitude) && fabs(p->latitude)<=90 &&
        isfinite(p->longitude) && fabs(p->longitude)<=180 && sqlite3_column_double(q,6)<=10 &&
        sqlite3_column_int(q,7) && sqlite3_column_int(q,8);
}
static int read_window(sqlite3 *source,int64_t cursor,int64_t anchor,match_window *window) {
    memset(window,0,sizeof *window); window->cursor=cursor;
    sqlite3_stmt *q=NULL;
    const char *query="SELECT rowid,session,ts_ms,fix_valid,latitude,longitude,hdop,"
        "coalesce(connected,1),coalesce(nmea_fresh,1) FROM fix WHERE rowid=? OR rowid>? ORDER BY rowid LIMIT 512";
    if (sqlite3_prepare_v2(source,query,-1,&q,NULL)!=SQLITE_OK) return -1;
    sqlite3_bind_int64(q,1,anchor); sqlite3_bind_int64(q,2,cursor);
    int step,result=0;
    while ((step=sqlite3_step(q))==SQLITE_ROW) {
        match_fix point; int valid=read_fix(q,&point);
        if (valid<0) { result=-1; break; }
        match_fix *previous=window->count ? &window->points[window->count-1]:NULL;
        if (previous && strcmp(previous->session,point.session)) {
            if (window->count>=2) break;
            window->count=0; previous=NULL;
        }
        if (!valid) { window->cursor=point.row; continue; }
        const char *reason=previous ? match_boundary(previous,&point):NULL;
        if (reason && window->count>=2) break;
        window->points[window->count++]=point;
        if (point.row>window->cursor) window->cursor=point.row;
        if (reason) { window->reason=reason; break; }
        if (window->count==MATCH_POINTS) break;
    }
    if (step!=SQLITE_ROW && step!=SQLITE_DONE) result=-1;
    sqlite3_finalize(q); return result;
}
static int store_window(sqlite3 *state,const match_window *w,const char *id,const char *payload) {
    sqlite3_stmt *q=NULL; int result=-1; cJSON *event=NULL;
    if (sql(state,"BEGIN IMMEDIATE")) return -1;
    if (payload) {
        if (sqlite3_prepare_v2(state,"INSERT OR IGNORE INTO matches(event_id,payload) VALUES(?,?)",-1,&q,NULL)!=SQLITE_OK) goto done;
        sqlite3_bind_text(q,1,id,-1,SQLITE_TRANSIENT); sqlite3_bind_text(q,2,payload,-1,SQLITE_TRANSIENT);
        if (sqlite3_step(q)!=SQLITE_DONE) goto done;
        sqlite3_finalize(q); q=NULL;
        event=cJSON_Parse(payload);
        if (!event) goto done;
        const cJSON *points=cJSON_GetObjectItemCaseSensitive(event,"timed_points"),*point;
        if (cJSON_GetArraySize(points)>0) {
            const char *insert="INSERT INTO matched_points(event_id,point_index,rider_id,source_session,"
                "after_row,before_row,ts_ms,latitude,longitude,synthetic) VALUES(?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(event_id,point_index) DO NOTHING";
            if (sqlite3_prepare_v2(state,insert,-1,&q,NULL)!=SQLITE_OK) goto done;
            cJSON_ArrayForEach(point,points) {
                sqlite3_bind_text(q,1,id,-1,SQLITE_TRANSIENT);
                sqlite3_bind_int(q,2,cJSON_GetObjectItemCaseSensitive(point,"point_index")->valueint);
                sqlite3_bind_int(q,3,cJSON_GetObjectItemCaseSensitive(event,"rider_id")->valueint);
                sqlite3_bind_text(q,4,cJSON_GetObjectItemCaseSensitive(event,"source_session")->valuestring,-1,SQLITE_TRANSIENT);
                sqlite3_bind_int64(q,5,(int64_t)cJSON_GetObjectItemCaseSensitive(point,"after_row")->valuedouble);
                sqlite3_bind_int64(q,6,(int64_t)cJSON_GetObjectItemCaseSensitive(point,"before_row")->valuedouble);
                sqlite3_bind_int64(q,7,(int64_t)cJSON_GetObjectItemCaseSensitive(point,"ts_ms")->valuedouble);
                sqlite3_bind_double(q,8,cJSON_GetObjectItemCaseSensitive(point,"latitude")->valuedouble);
                sqlite3_bind_double(q,9,cJSON_GetObjectItemCaseSensitive(point,"longitude")->valuedouble);
                sqlite3_bind_int(q,10,cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(event,"synthetic")));
                if (sqlite3_step(q)!=SQLITE_DONE) goto done;
                sqlite3_reset(q); sqlite3_clear_bindings(q);
            }
            sqlite3_finalize(q); q=NULL;
        }
    }
    if (sqlite3_prepare_v2(state,"UPDATE checkpoint SET cursor=?,anchor_row=? WHERE id=1",-1,&q,NULL)!=SQLITE_OK) goto done;
    sqlite3_bind_int64(q,1,w->cursor);
    sqlite3_bind_int64(q,2,w->count ? w->points[w->count-1].row:0);
    if (sqlite3_step(q)!=SQLITE_DONE) goto done;
    result=0;
done:
    cJSON_Delete(event); sqlite3_finalize(q);
    if (result) sql(state,"ROLLBACK"); else result=sql(state,"COMMIT");
    return result;
}

static char *make_payload(const match_window *w,const char *status,const cJSON *response,
                          const cJSON *manifest,int rider,int synthetic,int interval,char id[192]) {
    snprintf(id,192,"r%d:%s:%lld:%lld:bike-v2",rider,w->points[0].session,
        (long long)w->points[0].row,(long long)w->points[w->count-1].row);
    cJSON *root=cJSON_CreateObject(),*observations=cJSON_AddArrayToObject(root,"observations");
    cJSON_AddNumberToObject(root,"schema_version",2); cJSON_AddStringToObject(root,"type","gps.bicycle_match");
    cJSON_AddStringToObject(root,"event_id",id); cJSON_AddNumberToObject(root,"rider_id",rider);
    cJSON_AddStringToObject(root,"source_session",w->points[0].session);
    cJSON_AddStringToObject(root,"status",status); cJSON_AddBoolToObject(root,"synthetic",synthetic);
    int accepted=!strcmp(status,"matched");
    cJSON_AddBoolToObject(root,"inferred",1); cJSON_AddBoolToObject(root,"timestamps_inferred",accepted);
    cJSON_AddStringToObject(root,"timestamp_method",accepted ? "uniform_index_v1":"none");
    cJSON_AddItemToObject(root,"map",cJSON_Duplicate(manifest,1));
    cJSON_AddNumberToObject(root,"sample_interval_ms",interval);
    for (size_t i=0;i<w->count;i++) {
        const match_fix *p=&w->points[i]; cJSON *point=cJSON_CreateObject();
        cJSON_AddNumberToObject(point,"source_row",(double)p->row);
        cJSON_AddNumberToObject(point,"ts_ms",(double)p->ts_ms);
        cJSON_AddNumberToObject(point,"latitude",p->latitude); cJSON_AddNumberToObject(point,"longitude",p->longitude);
        cJSON_AddItemToArray(observations,point);
    }
    const cJSON *route=cJSON_GetArrayItem(cJSON_GetObjectItemCaseSensitive(response,"matchings"),0);
    const cJSON *confidence=cJSON_GetObjectItemCaseSensitive(route,"confidence");
    if (cJSON_IsNumber(confidence)) cJSON_AddNumberToObject(root,"confidence",confidence->valuedouble);
    if (accepted) {
        cJSON *timed=match_timed_points(response,w->points,w->count);
        if (!timed || !cJSON_AddItemToObject(root,"timed_points",timed)) { cJSON_Delete(timed); cJSON_Delete(root); return NULL; }
        cJSON_AddItemToObject(root,"geometry",cJSON_Duplicate(cJSON_GetObjectItemCaseSensitive(route,"geometry"),1));
    }
    cJSON *gaps=cJSON_AddArrayToObject(root,"gaps");
    for (size_t i=1;i<w->count;i++) {
        const match_fix *a=&w->points[i-1],*b=&w->points[i];
        int64_t elapsed=b->ts_ms-a->ts_ms;
        if (elapsed<=interval*1.5 && b->row==a->row+1 && !w->reason) continue;
        cJSON *gap=cJSON_CreateObject();
        cJSON_AddNumberToObject(gap,"after_row",(double)a->row); cJSON_AddNumberToObject(gap,"before_row",(double)b->row);
        cJSON_AddNumberToObject(gap,"elapsed_ms",(double)elapsed);
        cJSON_AddNumberToObject(gap,"skipped_source_rows",(double)(b->row-a->row-1));
        cJSON_AddBoolToObject(gap,"inferred",1);
        if (accepted) {
            const cJSON *leg=cJSON_GetArrayItem(cJSON_GetObjectItemCaseSensitive(route,"legs"),(int)i-1),*step;
            cJSON *line=cJSON_AddObjectToObject(gap,"geometry"),*coordinates=cJSON_AddArrayToObject(line,"coordinates");
            cJSON_AddStringToObject(line,"type","LineString");
            cJSON_ArrayForEach(step,cJSON_GetObjectItemCaseSensitive(leg,"steps")) {
                const cJSON *position;
                cJSON_ArrayForEach(position,cJSON_GetObjectItemCaseSensitive(cJSON_GetObjectItemCaseSensitive(step,"geometry"),"coordinates"))
                    cJSON_AddItemToArray(coordinates,cJSON_Duplicate(position,1));
            }
        }
        cJSON_AddItemToArray(gaps,gap);
    }
    char *payload=cJSON_PrintUnformatted(root); cJSON_Delete(root); return payload;
}

static int process_window(sqlite3 *source,sqlite3 *state,const osrm_options *options,
                           const cJSON *manifest,int rider,int synthetic,int interval) {
    int64_t cursor=scalar(state,"SELECT cursor FROM checkpoint"),anchor=scalar(state,"SELECT anchor_row FROM checkpoint");
    if (cursor<0 || anchor<0 || scalar(source,"SELECT coalesce(max(rowid),0) FROM fix")<cursor) return -1;
    match_window w;
    if (read_window(source,cursor,anchor,&w)) return -1;
    if (w.cursor==cursor) return 0;
    if (w.count<2) return store_window(state,&w,NULL,NULL) ? -1:1;
    cJSON *response=NULL; const char *status=w.reason;
    if (!status) {
        osrm_trace_point trace[MATCH_POINTS];
        for (size_t i=0;i<w.count;i++) trace[i]=(osrm_trace_point){w.points[i].latitude,w.points[i].longitude,w.points[i].ts_ms/1000};
        size_t size=0; char *json=malloc(512*1024);
        if (!json) return -1;
        osrm_status result=osrm_request_match(trace,w.count,options,json,512*1024,&size);
        if (result==OSRM_OK || result==OSRM_HTTP_ERROR) response=cJSON_ParseWithLength(json,size);
        free(json);
        status=match_validate(response,w.points,w.count);
        if ((result!=OSRM_OK && strcmp(status,"no_match")) || !strcmp(status,"invalid_response")) {
            fprintf(stderr,"OSRM deferred (%d); source checkpoint retained\n",result); cJSON_Delete(response); return MATCH_DEFERRED;
        }
    }
    char id[192]; char *payload=make_payload(&w,status,response,manifest,rider,synthetic,interval,id);
    if (payload && strlen(payload)>512*1024) {
        free(payload); status="geometry_too_large";
        payload=make_payload(&w,status,NULL,manifest,rider,synthetic,interval,id);
    }
    int saved=payload ? store_window(state,&w,id,payload):-1;
    if (!saved) { printf("Match %s: %s (%zu observations)\n",id,status,w.count); fflush(stdout); }
    free(payload); cJSON_Delete(response); return saved ? -1:1;
}

static int publish_one(sqlite3 *state,gps_bus *bus,int synthetic) {
    if (gps_bus_connect(bus,0)) return MATCH_DEFERRED;
    sqlite3_stmt *q=NULL; int result=-1;
    if (sqlite3_prepare_v2(state,"SELECT event_id,payload FROM matches WHERE published=0 ORDER BY rowid LIMIT 1",-1,&q,NULL)!=SQLITE_OK) return -1;
    if (sqlite3_step(q)!=SQLITE_ROW) { sqlite3_finalize(q); return 0; }
    char subject[64],stream[64];
    snprintf(subject,sizeof subject,"argos.rider%d.gps.%s",bus->rider,synthetic ? "match.test":"matched");
    snprintf(stream,sizeof stream,"ARGOS_%s",synthetic ? "GPS_MATCH_TEST":"GPS_MATCHED");
    jsPubOptions options; jsPubOptions_Init(&options);
    options.ExpectStream=stream; options.MaxWait=2000; options.MsgId=(const char *)sqlite3_column_text(q,0);
    jsPubAck *ack=NULL; jsErrCode error=0;
    natsStatus sent=js_Publish(&ack,bus->js,subject,sqlite3_column_text(q,1),sqlite3_column_bytes(q,1),&options,&error);
    jsPubAck_Destroy(ack);
    if (sent==NATS_OK) {
        sqlite3_stmt *save=NULL;
        if (sqlite3_prepare_v2(state,"UPDATE matches SET published=1 WHERE event_id=?",-1,&save,NULL)==SQLITE_OK) {
            sqlite3_bind_text(save,1,(const char *)sqlite3_column_text(q,0),-1,SQLITE_TRANSIENT);
            if (sqlite3_step(save)==SQLITE_DONE) result=1;
        }
        sqlite3_finalize(save);
    } else { fprintf(stderr,"Matched event deferred (%s, %d)\n",natsStatus_GetText(sent),error); result=MATCH_DEFERRED; }
    sqlite3_finalize(q); return result;
}

static int bind_source(sqlite3 *state,const char *path,const struct stat *info,int rider,int synthetic,int interval) {
    if (sql(state,"CREATE TABLE IF NOT EXISTS owner(id INTEGER PRIMARY KEY CHECK(id=1),source TEXT,device INTEGER,inode INTEGER,rider INTEGER,synthetic INTEGER,interval_ms INTEGER)")) return -1;
    sqlite3_stmt *q=NULL;
    if (sqlite3_prepare_v2(state,"INSERT OR IGNORE INTO owner VALUES(1,?,?,?,?,?,?)",-1,&q,NULL)!=SQLITE_OK) return -1;
    sqlite3_bind_text(q,1,path,-1,SQLITE_TRANSIENT); sqlite3_bind_int64(q,2,(sqlite3_int64)info->st_dev);
    sqlite3_bind_int64(q,3,(sqlite3_int64)info->st_ino); sqlite3_bind_int(q,4,rider);
    sqlite3_bind_int(q,5,synthetic); sqlite3_bind_int(q,6,interval);
    int result=sqlite3_step(q)==SQLITE_DONE ? 0:-1; sqlite3_finalize(q); q=NULL;
    if (result || sqlite3_prepare_v2(state,"SELECT source,device,inode,rider,synthetic,interval_ms FROM owner",-1,&q,NULL)!=SQLITE_OK) return -1;
    result=sqlite3_step(q)==SQLITE_ROW && !strcmp((const char *)sqlite3_column_text(q,0),path) &&
        sqlite3_column_int64(q,1)==(sqlite3_int64)info->st_dev && sqlite3_column_int64(q,2)==(sqlite3_int64)info->st_ino &&
        sqlite3_column_int(q,3)==rider && sqlite3_column_int(q,4)==synthetic && sqlite3_column_int(q,5)==interval ? 0:-1;
    sqlite3_finalize(q); return result;
}
static cJSON *load_manifest(const char *path) {
    FILE *file=fopen(path,"rb"); if (!file) return NULL;
    char bytes[16384]; size_t length=fread(bytes,1,sizeof bytes,file); fclose(file);
    if (!length || length==sizeof bytes) return NULL;
    cJSON *manifest=cJSON_ParseWithLength(bytes,length),*profile=cJSON_GetObjectItemCaseSensitive(manifest,"profile");
    if (!cJSON_IsString(profile) || strcmp(profile->valuestring,"bicycle-no-transit")) {
        cJSON_Delete(manifest); return NULL;
    }
    return manifest;
}
static volatile sig_atomic_t stopping;
static void stop_matcher(int signal_number) { (void)signal_number; stopping=1; }
int main(int argc,char **argv) {
    if (argc<3) {
        fprintf(stderr,"Usage: %s SOURCE_SQLITE MATCH_SQLITE [--replay] [--offline] [--osrm-port PORT] [--manifest FILE]\n",argv[0]); return 2;
    }
    int replay=0,offline=0; osrm_options options={5000,10,15};
    char manifest_path[4096]; const char *home=getenv("HOME");
    if (!home || snprintf(manifest_path,sizeof manifest_path,"%s/.local/share/argos-gps/osrm/current/manifest.json",home)>=(int)sizeof manifest_path) return 2;
    const char *manifest_file=manifest_path;
    for (int i=3;i<argc;i++) {
        if (!strcmp(argv[i],"--replay")) replay=1;
        else if (!strcmp(argv[i],"--offline")) offline=1;
        else if (!strcmp(argv[i],"--manifest") && i+1<argc) manifest_file=argv[++i];
        else if (!strcmp(argv[i],"--osrm-port") && i+1<argc) {
            char *end; unsigned long port=strtoul(argv[++i],&end,10);
            if (*end || !port || port>65535) return 2;
            options.port=(unsigned)port;
        } else return 2;
    }
    char *path=realpath(argv[1],NULL); struct stat source_info,state_info;
    if (!path || stat(path,&source_info) || (!stat(argv[2],&state_info) && source_info.st_dev==state_info.st_dev && source_info.st_ino==state_info.st_ino)) {
        free(path); fprintf(stderr,"Source must exist and differ from state\n"); return 2;
    }
    char lockpath[4096];
    if (snprintf(lockpath,sizeof lockpath,"%s.lock",argv[2])>=(int)sizeof lockpath) { free(path); return 2; }
    umask(0077); int lock=open(lockpath,O_CREAT|O_RDWR|O_CLOEXEC,0600);
    if (lock<0 || flock(lock,LOCK_EX|LOCK_NB)) { free(path); if(lock>=0)close(lock); return 1; }
    sqlite3 *source=NULL,*state=NULL; gps_bus bus={0}; cJSON *manifest=load_manifest(manifest_file); int result=1;
    if (!manifest || gps_bus_configure(&bus) || sqlite3_open_v2(path,&source,SQLITE_OPEN_READONLY,NULL)!=SQLITE_OK ||
        sqlite3_open(argv[2],&state)!=SQLITE_OK) goto done;
    sqlite3_busy_timeout(source,5000); sqlite3_busy_timeout(state,5000);
    int synthetic=scalar(source,"SELECT count(*) FROM sqlite_master WHERE type='table' AND name='argos_fixture'")==1;
    int interval=synthetic ? (int)scalar(source,"SELECT sample_interval_ms FROM argos_fixture WHERE synthetic=1"):1000;
    if (replay!=synthetic || interval<1000 || interval>60000) {
        fprintf(stderr,"--replay is required and allowed only for a marked synthetic fixture\n"); goto done;
    }
    if (sql(state,MATCH_SCHEMA) || bind_source(state,path,&source_info,bus.rider,synthetic,interval)) {
        fprintf(stderr,"Matcher state/source identity mismatch\n"); goto done;
    }
    int64_t highest=scalar(source,"SELECT coalesce(max(rowid),0) FROM fix"); if(highest<0)goto done;
    char initial[192]; snprintf(initial,sizeof initial,"INSERT OR IGNORE INTO checkpoint VALUES(1,%lld,0)",(long long)(replay ? 0:highest));
    if (sql(state,initial)) goto done;
    signal(SIGTERM,stop_matcher); signal(SIGINT,stop_matcher);
    while (!stopping) {
        struct stat current;
        if (stat(path,&current) || current.st_dev!=source_info.st_dev || current.st_ino!=source_info.st_ino) {
            fprintf(stderr,"Source replaced; checkpoint review required\n"); goto done;
        }
        int sent=offline ? 0:publish_one(state,&bus,synthetic); if(sent<0)goto done;
        int64_t pending=scalar(state,"SELECT count(*) FROM matches WHERE published=0"); if(pending<0)goto done;
        int worked=pending<1000 ? process_window(source,state,&options,manifest,bus.rider,synthetic,interval):MATCH_DEFERRED;
        if (worked<0) goto done;
        /* Matches and normalized coordinates are retained as local history after PubAck. */
        if (replay && scalar(state,"SELECT cursor FROM checkpoint")==highest && (offline || !scalar(state,"SELECT count(*) FROM matches WHERE published=0"))) break;
        if (worked==MATCH_DEFERRED || sent==MATCH_DEFERRED || (!worked && !sent)) {
            /* Check for new committed fixes promptly, but keep outage/backpressure retries bounded. */
            int deferred=worked==MATCH_DEFERRED || sent==MATCH_DEFERRED;
            struct timespec delay=deferred ? (struct timespec){1,0}:(struct timespec){0,100000000};
            nanosleep(&delay,NULL);
        }
    }
    result=0;
done:
    if (result) fprintf(stderr,"Matcher stopped without advancing unsafe data\n");
    gps_bus_close(&bus); nats_Close(); cJSON_Delete(manifest);
    sqlite3_close(source); sqlite3_close(state); close(lock); free(path); return result;
}
