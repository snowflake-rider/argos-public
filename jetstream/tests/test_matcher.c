#define main matcher_main
#include "../src/gps_matcher.c"
#undef main
#include <assert.h>
#include <arpa/inet.h>
#include <sys/socket.h>

static void test_publish_outage(sqlite3 *state) {
    /* Own a non-listening loopback port: no real broker or external traffic. */
    int fd=socket(AF_INET,SOCK_STREAM,0); assert(fd>=0);
    struct sockaddr_in address={.sin_family=AF_INET,.sin_addr.s_addr=htonl(INADDR_LOOPBACK)};
    assert(!bind(fd,(struct sockaddr *)&address,sizeof address));
    socklen_t size=sizeof address; assert(!getsockname(fd,(struct sockaddr *)&address,&size));
    char url[64]; snprintf(url,sizeof url,"nats://127.0.0.1:%u",ntohs(address.sin_port));
    assert(!setenv("NATS_URL",url,1)); assert(!setenv("NATS_USER","",1)); assert(!setenv("NATS_PASSWORD","",1));
    gps_bus bus={.rider=1};
    int64_t cursor=scalar(state,"SELECT cursor FROM checkpoint");
    int64_t pending=scalar(state,"SELECT count(*) FROM matches WHERE published=0");
    assert(pending>0 && publish_one(state,&bus,1)==MATCH_DEFERRED);
    assert(scalar(state,"SELECT cursor FROM checkpoint")==cursor);
    assert(scalar(state,"SELECT count(*) FROM matches WHERE published=0")==pending);
    gps_bus_close(&bus); nats_Close(); close(fd);
}

static void test_point_storage(sqlite3 *state) {
    match_window w={.count=2,.cursor=9,.points={{7,1700000000000,37,127,"ride"},
        {9,1700000010000,37.0001,127,"ride"}}};
    cJSON *response=cJSON_Parse("{\"code\":\"Ok\",\"tracepoints\":["
        "{\"distance\":0,\"location\":[127,37],\"matchings_index\":0,\"waypoint_index\":0},"
        "{\"distance\":0,\"location\":[127,37.0001],\"matchings_index\":0,\"waypoint_index\":1}],"
        "\"matchings\":[{\"confidence\":0.95,\"geometry\":{\"type\":\"LineString\",\"coordinates\":[[127,37],[127,37.00002],[127,37.0001]]},"
        "\"legs\":[{\"distance\":11,\"steps\":[{\"mode\":\"cycling\",\"geometry\":{\"type\":\"LineString\","
        "\"coordinates\":[[127,37],[127,37.00002],[127,37.0001]]}}]}]}]}");
    cJSON *manifest=cJSON_Parse("{\"profile\":\"bicycle-no-transit\"}");
    char id[192]; char *payload=match_event_payload(&w,"matched",response,manifest,1,1,1000,id);
    assert(payload && strstr(payload,"\"timestamps_inferred\":true") && strstr(payload,"bike-v2"));
    assert(!sql(state,"CREATE TRIGGER fail_point BEFORE INSERT ON matched_points WHEN NEW.point_index=1 "
        "BEGIN SELECT RAISE(ABORT,'test write failure'); END"));
    assert(store_window(state,&w,id,payload)==-1);
    assert(scalar(state,"SELECT cursor FROM checkpoint")==7);
    assert(scalar(state,"SELECT count(*) FROM matched_points")==0);
    assert(scalar(state,"SELECT count(*) FROM matches")==1);
    assert(!sql(state,"DROP TRIGGER fail_point"));
    assert(!store_window(state,&w,id,payload));
    assert(!store_window(state,&w,id,payload));
    assert(scalar(state,"SELECT count(*) FROM matched_points")==3);
    assert(scalar(state,"SELECT ts_ms FROM matched_points WHERE point_index=1")==1700000005000);
    assert(scalar(state,"SELECT count(*) FROM matched_points WHERE inferred=1 AND timestamps_inferred=1 "
        "AND timestamp_method='uniform_index_v1' AND rider_id=1 AND source_session='ride' AND synthetic=1")==3);
    assert(scalar(state,"SELECT count(*) FROM matched_points WHERE after_row=7 AND before_row=9")==3);
    assert(scalar(state,"SELECT cursor FROM checkpoint")==9);
    assert(!sql(state,"UPDATE matches SET published=1"));
    assert(scalar(state,"SELECT count(*) FROM matched_points")==3);
    free(payload);
    payload=match_event_payload(&w,"low_confidence",response,manifest,1,1,1000,id);
    assert(payload && !strstr(payload,"timed_points") && strstr(payload,"\"timestamps_inferred\":false"));
    free(payload); cJSON_Delete(response); cJSON_Delete(manifest);
}

int main(void) {
    sqlite3 *source=NULL,*state=NULL;
    assert(sqlite3_open(":memory:",&source)==SQLITE_OK);
    assert(sqlite3_open(":memory:",&state)==SQLITE_OK);
    assert(!sql(source,"CREATE TABLE fix(session TEXT,ts_ms INTEGER,fix_valid INTEGER,latitude REAL,longitude REAL,hdop REAL,connected INTEGER,nmea_fresh INTEGER);"
        "INSERT INTO fix VALUES('ride',1700000000000,1,37,127,1,1,1);"
        "INSERT INTO fix VALUES('ride',NULL,0,NULL,NULL,NULL,1,1);"
        "INSERT INTO fix VALUES('ride',1700000020000,1,37.0001,127,1,1,1);"
        "INSERT INTO fix VALUES('next',1700000021000,1,37.0002,127,1,1,1);"));
    match_window window;
    assert(!read_window(source,0,0,&window));
    assert(window.count==2 && window.cursor==3 && !window.reason && window.points[1].row==3);
    assert(!read_window(source,3,3,&window));
    assert(window.count==1 && window.cursor==4 && !strcmp(window.points[0].session,"next"));
    assert(!sql(source,"INSERT INTO fix VALUES('next',1700000200000,1,37.0003,127,1,1,1);"));
    assert(!read_window(source,4,4,&window));
    assert(window.count==2 && !strcmp(window.reason,"gap_too_long"));
    assert(!sql(source,"INSERT INTO fix VALUES('next',1700000210000,1,37.0004,127,1,1,0);"));
    assert(!read_window(source,5,5,&window)); assert(window.count==1 && window.cursor==6);
    assert(!sql(state,MATCH_SCHEMA));
    assert(!sql(state,"INSERT INTO checkpoint VALUES(1,0,0)"));
    assert(!store_window(state,&window,NULL,NULL));
    assert(scalar(state,"SELECT cursor FROM checkpoint")==6);
    assert(scalar(state,"SELECT anchor_row FROM checkpoint")==5);
    window.count=2; window.cursor=7;
    assert(!store_window(state,&window,"event-one","{\"status\":\"matched\"}"));
    assert(!store_window(state,&window,"event-one","{\"status\":\"matched\"}"));
    assert(scalar(state,"SELECT count(*) FROM matches")==1);
    assert(scalar(state,"SELECT published FROM matches")==0);
    test_publish_outage(state);
    test_point_storage(state);
    struct stat identity={.st_dev=1,.st_ino=2};
    assert(!bind_source(state,"/test-source",&identity,1,1,20000));
    assert(!bind_source(state,"/test-source",&identity,1,1,20000));
    assert(bind_source(state,"/other-source",&identity,1,1,20000)==-1);
    assert(bind_source(state,"/test-source",&identity,2,1,20000)==-1);
    assert(bind_source(state,"/test-source",&identity,1,0,20000)==-1);
    identity.st_ino++;
    assert(bind_source(state,"/test-source",&identity,1,1,20000)==-1);
    sqlite3_close(source); sqlite3_close(state);
    puts("PASS: missing fixes, session boundaries, long gaps, stale fixes, durable cursor, idempotent outbox, broker outage retention, source/rider binding");
}
