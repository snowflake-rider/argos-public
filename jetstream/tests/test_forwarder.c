/* Native C regression and optional isolated-broker integration tests. */
#define main forwarder_main
#include "../src/gps_forwarder.c"
#undef main
#include <assert.h>
#include <sys/wait.h>

static pid_t child=-1;
static void stop_child(void) {
    if (child<=0) return;
    kill(child,SIGTERM);
    for (int i=0;i<100;++i) {
        if (waitpid(child,NULL,WNOHANG)==child) { child=-1; return; }
        struct timespec t={0,100000000}; nanosleep(&t,NULL);
    }
    kill(child,SIGKILL); waitpid(child,NULL,0); child=-1;
}
static void run_child(const char *source,const char *state) {
    child=fork(); assert(child>=0);
    if (!child) {
        execl("./build/argos-gps-jetstream","argos-gps-jetstream",source,state,(char *)NULL);
        _exit(127);
    }
}
static int checkpoint(const char *path,sqlite3_int64 last,sqlite3_int64 pending) {
    sqlite3 *db=NULL; sqlite3_stmt *q=NULL; int found=0;
    if (sqlite3_open_v2(path,&db,SQLITE_OPEN_READONLY,NULL)==SQLITE_OK &&
        sqlite3_prepare_v2(db,"SELECT last_row,coalesce(pending_row,0) FROM checkpoint",-1,&q,NULL)==SQLITE_OK &&
        sqlite3_step(q)==SQLITE_ROW)
        found=sqlite3_column_int64(q,0)==last && sqlite3_column_int64(q,1)==pending;
    sqlite3_finalize(q); sqlite3_close(db); return found;
}
static void await_checkpoint(const char *path,sqlite3_int64 last,sqlite3_int64 pending) {
    for (int i=0;i<150;++i) {
        if (checkpoint(path,last,pending)) return;
        struct timespec t={0,100000000}; nanosleep(&t,NULL);
    }
    stop_child(); assert(!"Timed out waiting for checkpoint");
}
static int payload(sqlite3 *db,unsigned char *bytes) {
    sqlite3_stmt *q=NULL;
    assert(sqlite3_prepare_v2(db,"SELECT payload FROM checkpoint",-1,&q,NULL)==SQLITE_OK);
    assert(sqlite3_step(q)==SQLITE_ROW);
    int n=sqlite3_column_bytes(q,0); assert(n>0 && n<GPS_PROTOBUF_MAX_SIZE+16);
    memcpy(bytes,sqlite3_column_blob(q,0),(size_t)n); sqlite3_finalize(q); return n;
}
int main(void) {
    atexit(stop_child);
    char identity[37];
    assert(!session_identity(identity,"550e8400-e29b-41d4-a716-446655440000"));
    assert(!strcmp(identity,"r1-550e8400e29b41d4a716446655440000"));
    assert(!session_identity(identity,"short-session"));
    assert(!strcmp(identity,"r1-short-session"));
    assert(session_identity(identity,"")==-1);
    assert(session_identity(identity,"xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx")==-1);
    char folder[]="/tmp/argos-forwarder-test-XXXXXX"; assert(mkdtemp(folder));
    char source_path[256],state_path[256];
    snprintf(source_path,sizeof source_path,"%s/source.db",folder);
    snprintf(state_path,sizeof state_path,"%s/state.db",folder);
    sqlite3 *source=NULL,*state=NULL;
    assert(sqlite3_open(source_path,&source)==SQLITE_OK);
    assert(!exec_sql(source,"CREATE TABLE fix(session TEXT,ts_ms INTEGER,fix_valid INTEGER,latitude REAL,longitude REAL,altitude_m REAL,speed_kmh REAL,course_deg REAL,satellites_used INTEGER,hdop REAL,fix_quality INTEGER);"
        "INSERT INTO fix VALUES('550e8400-e29b-41d4-a716-446655440000',NULL,0,NULL,NULL,NULL,NULL,NULL,0,NULL,0);"));
    assert(sqlite3_open(state_path,&state)==SQLITE_OK);
    assert(!exec_sql(state,"CREATE TABLE checkpoint(id INTEGER PRIMARY KEY,last_row INTEGER,pending_row INTEGER,payload BLOB); INSERT INTO checkpoint VALUES(1,0,NULL,NULL);"));
    assert(enqueue(source,state,0)==1);
    unsigned char first[GPS_PROTOBUF_MAX_SIZE+16],second[GPS_PROTOBUF_MAX_SIZE+16];
    int n=payload(state,first);
    argos_GpsBatch batch;
    assert(!decode_gps_protobuf(first,(size_t)n,&batch));
    assert(!strcmp(batch.session_id,"r1-550e8400e29b41d4a716446655440000"));
    assert(batch.user_id==1 && batch.points_count==1 && !batch.points[0].has_position);
    profile=&profiles[1];
    assert(enqueue(source,state,0)==1);
    int rider2_length=payload(state,second);
    assert(!decode_gps_protobuf(second,(size_t)rider2_length,&batch));
    assert(batch.user_id==2 && !strcmp(batch.session_id,"r2-550e8400e29b41d4a716446655440000"));
    assert(!strcmp(profile->subject,"argos.rider2.gps.batch"));
    assert(!strcmp(profile->stream,"ARGOS_RIDER2_GPS"));
    assert(!strcmp(profile->inbox,"_INBOX.rider2"));
    profile=&profiles[0];
    assert(enqueue(source,state,0)==1);
    sqlite3_close(state); state=NULL;
    assert(sqlite3_open(state_path,&state)==SQLITE_OK);
    assert(payload(state,second)==n && !memcmp(first,second,(size_t)n));
    assert(!exec_sql(source,"INSERT INTO fix SELECT * FROM fix WHERE rowid=1"));
    assert(enqueue(source,state,1)==1);
    assert(payload(state,second)==n && memcmp(first,second,(size_t)n));
    assert(first[n-2]==40 && first[n-1]==1 && second[n-1]==2);
    assert(enqueue(source,state,2)==0);
    assert(!exec_sql(source,"INSERT INTO fix VALUES('bad session',NULL,0,NULL,NULL,NULL,NULL,NULL,0,NULL,0)"));
    assert(enqueue(source,state,2)==-1);
    assert(payload(state,first)==n && !memcmp(first,second,(size_t)n));
    assert(!exec_sql(source,"DELETE FROM fix WHERE rowid>1"));
    sqlite3_close(state); state=NULL; assert(!unlink(state_path));
    puts("PASS: UUID sessions, protobuf compatibility, distinct no-fix rows, durable pending bytes, invalid-row retention");
    const char *url=getenv("NATS_TEST_URL");
    if (url && *url) {
        /* This must be a disposable, initially empty broker, never production. */
        assert(!setenv("NATS_URL",url,1));
        assert(!setenv("NATS_USER","",1)); assert(!setenv("NATS_PASSWORD","",1));
        natsConnection *nc=NULL; jsCtx *js=NULL; jsErrCode err=0; jsStreamInfo *info=NULL;
        assert(natsConnection_ConnectTo(&nc,url)==NATS_OK);
        assert(natsConnection_JetStream(&js,nc,NULL)==NATS_OK);
        assert(js_GetStreamInfo(&info,js,"ARGOS_RIDER1_GPS",NULL,&err)!=NATS_OK && err==JSStreamNotFoundErr);
        run_child(source_path,state_path);
        await_checkpoint(state_path,1,0); /* Historical row must be skipped. */
        assert(!exec_sql(source,"INSERT INTO fix SELECT * FROM fix WHERE rowid=1; INSERT INTO fix SELECT * FROM fix WHERE rowid=1;"));
        await_checkpoint(state_path,1,2); /* No stream => no PubAck. */
        stop_child();
        assert(sqlite3_open(state_path,&state)==SQLITE_OK); n=payload(state,first); sqlite3_close(state); state=NULL;
        jsStreamConfig cfg; jsStreamConfig_Init(&cfg);
        const char *subjects[]={"argos.rider1.gps.batch"};
        cfg.Name="ARGOS_RIDER1_GPS"; cfg.Subjects=subjects; cfg.SubjectsLen=1; cfg.Storage=js_FileStorage;
        assert(js_AddStream(&info,js,&cfg,NULL,&err)==NATS_OK); jsStreamInfo_Destroy(info); info=NULL;
        run_child(source_path,state_path); await_checkpoint(state_path,3,0);
        stop_child();
        natsMsg *msg=NULL;
        assert(js_GetMsg(&msg,js,"ARGOS_RIDER1_GPS",1,NULL,&err)==NATS_OK);
        assert(natsMsg_GetDataLength(msg)==n && !memcmp(natsMsg_GetData(msg),first,(size_t)n)); natsMsg_Destroy(msg); msg=NULL;
        assert(js_GetMsg(&msg,js,"ARGOS_RIDER1_GPS",2,NULL,&err)==NATS_OK);
        assert(natsMsg_GetDataLength(msg)==n && memcmp(natsMsg_GetData(msg),first,(size_t)n)); natsMsg_Destroy(msg);
        assert(js_GetStreamInfo(&info,js,"ARGOS_RIDER1_GPS",NULL,&err)==NATS_OK);
        assert(info->State.Msgs==2); jsStreamInfo_Destroy(info);
        assert(js_DeleteStream(js,"ARGOS_RIDER1_GPS",NULL,&err)==NATS_OK);
        jsCtx_Destroy(js); natsConnection_Destroy(nc); nats_Close();
        puts("PASS: real JetStream PubAck, first-start tail, missing-stream retention, restart replay, two distinct messages");
    } else puts("SKIP: isolated broker integration (set NATS_TEST_URL)");
    assert(max_row(source)==(url && *url ? 3 : 1)); sqlite3_close(source);
    const char *files[]={"source.db","state.db","state.db-wal","state.db-shm","state.db.lock"};
    for (size_t i=0;i<sizeof files/sizeof files[0];++i) { char p[256]; snprintf(p,sizeof p,"%s/%s",folder,files[i]); unlink(p); }
    assert(!rmdir(folder));
    return 0;
}
