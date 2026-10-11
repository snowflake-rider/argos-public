#include "gps_match.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static void test_timed_points(void) {
    match_fix fixes[3]={{10,1700000000001,37,127,"ride"},
        {12,1700000010001,37,127.0001,"ride"},{13,1700000030002,37,127.0003,"ride"}};
    cJSON *response=cJSON_Parse("{\"code\":\"Ok\",\"tracepoints\":["
        "{\"distance\":0,\"location\":[127,37],\"matchings_index\":0,\"waypoint_index\":0},"
        "{\"distance\":0,\"location\":[127.0001,37],\"matchings_index\":0,\"waypoint_index\":1},"
        "{\"distance\":0,\"location\":[127.0003,37],\"matchings_index\":0,\"waypoint_index\":2}],"
        "\"matchings\":[{\"confidence\":0.95,\"geometry\":{\"type\":\"LineString\",\"coordinates\":[[127,37],[127.0003,37]]},\"legs\":["
        "{\"distance\":10,\"steps\":[{\"mode\":\"cycling\",\"geometry\":{\"type\":\"LineString\",\"coordinates\":[[127,37],[127.00001,37],[127.00004,37]]}},"
        "{\"mode\":\"cycling\",\"geometry\":{\"type\":\"LineString\",\"coordinates\":[[127.00004,37],[127.0001,37],[127.0001,37]]}}]},"
        "{\"distance\":20,\"steps\":[{\"mode\":\"cycling\",\"geometry\":{\"type\":\"LineString\",\"coordinates\":[[127.0001,37],[127.0002,37],[127.0003,37]]}}]}]}]}");
    assert(response);
    cJSON *timed=match_timed_points(response,fixes,3);
    assert(timed && cJSON_GetArraySize(timed)==6);
    const int offsets[]={0,3333,6667,10000,20001,30001};
    for (int i=0;i<6;i++) {
        cJSON *p=cJSON_GetArrayItem(timed,i);
        assert(cJSON_GetObjectItem(p,"point_index")->valueint==i);
        assert((int64_t)cJSON_GetObjectItem(p,"ts_ms")->valuedouble==fixes[0].ts_ms+offsets[i]);
        assert(cJSON_GetObjectItem(p,"after_row")->valueint==(i<4 ? 10:12));
        assert(cJSON_GetObjectItem(p,"before_row")->valueint==(i<4 ? 12:13));
    }
    assert(cJSON_GetObjectItem(cJSON_GetArrayItem(timed,1),"longitude")->valuedouble==127.00001);
    assert(fixes[0].ts_ms==1700000000001 && fixes[1].ts_ms==1700000010001);
    cJSON_Delete(timed);
    cJSON *route=cJSON_GetArrayItem(cJSON_GetObjectItem(response,"matchings"),0);
    cJSON *second=cJSON_GetArrayItem(cJSON_GetObjectItem(route,"legs"),1);
    cJSON *step=cJSON_GetArrayItem(cJSON_GetObjectItem(second,"steps"),0);
    cJSON *geometry=cJSON_GetObjectItem(step,"geometry");
    cJSON *coordinates=cJSON_GetObjectItem(geometry,"coordinates");
    cJSON_SetNumberValue(cJSON_GetArrayItem(cJSON_GetArrayItem(coordinates,0),0),127.0001005);
    timed=match_timed_points(response,fixes,3);
    assert(timed && cJSON_GetArraySize(timed)==7);
    assert((int64_t)cJSON_GetObjectItem(cJSON_GetArrayItem(timed,3),"ts_ms")->valuedouble==fixes[1].ts_ms);
    assert((int64_t)cJSON_GetObjectItem(cJSON_GetArrayItem(timed,4),"ts_ms")->valuedouble==fixes[1].ts_ms);
    cJSON_Delete(timed);
    assert(cJSON_ReplaceItemInObject(geometry,"coordinates",cJSON_Parse("[[127.0001,37],[127.0001,37]]")));
    fixes[2].longitude=127.0001;
    timed=match_timed_points(response,fixes,3);
    assert(timed && cJSON_GetArraySize(timed)==5);
    assert((int64_t)cJSON_GetObjectItem(cJSON_GetArrayItem(timed,4),"ts_ms")->valuedouble==fixes[2].ts_ms);
    cJSON_Delete(timed);
    cJSON_SetNumberValue(cJSON_GetObjectItem(route,"confidence"),0.1);
    assert(!match_timed_points(response,fixes,3));
    cJSON_Delete(response);
}

int main(void) {
    test_timed_points();
    match_fix p[2]={{1,1700000000000,37,127,"session"},{2,1700000002000,37.0001,127,"session"}};
    assert(!match_boundary(p,p+1));
    p[1].ts_ms=p[0].ts_ms; assert(!strcmp(match_boundary(p,p+1),"non_monotonic"));
    p[1].ts_ms=p[0].ts_ms+121000; assert(!strcmp(match_boundary(p,p+1),"gap_too_long"));
    p[1].ts_ms=p[0].ts_ms+1000; p[1].latitude=38;
    assert(!strcmp(match_boundary(p,p+1),"implausible_speed"));
    strcpy(p[1].session,"next"); assert(!strcmp(match_boundary(p,p+1),"session_change"));
    strcpy(p[1].session,"session"); p[1].latitude=37.0001; p[1].ts_ms=p[0].ts_ms+2000;
    cJSON *response=cJSON_Parse("{\"code\":\"Ok\",\"tracepoints\":[{\"distance\":1,\"location\":[127,37],\"matchings_index\":0,\"waypoint_index\":0},{\"distance\":1,\"location\":[127,37.0001],\"matchings_index\":0,\"waypoint_index\":1}],\"matchings\":[{\"confidence\":0.95,\"geometry\":{\"type\":\"LineString\",\"coordinates\":[[127,37],[127,37.0001]]},\"legs\":[{\"distance\":11,\"steps\":[{\"mode\":\"cycling\",\"geometry\":{\"type\":\"LineString\",\"coordinates\":[[127,37],[127,37.0001]]}}]}]}]}");
    assert(response && !strcmp(match_validate(response,p,2),"matched"));
    cJSON *route=cJSON_GetArrayItem(cJSON_GetObjectItem(response,"matchings"),0);
    cJSON_SetNumberValue(cJSON_GetObjectItem(route,"confidence"),0.1);
    assert(!strcmp(match_validate(response,p,2),"low_confidence"));
    cJSON_SetNumberValue(cJSON_GetObjectItem(route,"confidence"),0.95);
    cJSON *step=cJSON_GetArrayItem(cJSON_GetObjectItem(cJSON_GetArrayItem(cJSON_GetObjectItem(route,"legs"),0),"steps"),0);
    cJSON_SetValuestring(cJSON_GetObjectItem(step,"mode"),"ferry");
    assert(!strcmp(match_validate(response,p,2),"non_bicycle_mode"));
    cJSON_SetValuestring(cJSON_GetObjectItem(step,"mode"),"pushing bike");
    assert(!strcmp(match_validate(response,p,2),"matched"));
    cJSON *leg=cJSON_GetArrayItem(cJSON_GetObjectItem(route,"legs"),0);
    cJSON_SetNumberValue(cJSON_GetObjectItem(leg,"distance"),100);
    assert(!strcmp(match_validate(response,p,2),"implausible_speed"));
    cJSON_SetNumberValue(cJSON_GetObjectItem(leg,"distance"),11);
    cJSON_AddItemToArray(cJSON_GetObjectItem(response,"matchings"),cJSON_Duplicate(route,1));
    assert(!strcmp(match_validate(response,p,2),"split_match"));
    cJSON_DeleteItemFromArray(cJSON_GetObjectItem(response,"matchings"),1);
    cJSON_SetValuestring(cJSON_GetObjectItem(cJSON_GetObjectItem(route,"geometry"),"type"),"Polygon");
    assert(!strcmp(match_validate(response,p,2),"invalid_response"));
    cJSON_SetValuestring(cJSON_GetObjectItem(cJSON_GetObjectItem(route,"geometry"),"type"),"LineString");
    cJSON_SetNumberValue(cJSON_GetObjectItem(cJSON_GetArrayItem(cJSON_GetObjectItem(response,"tracepoints"),1),"distance"),75);
    assert(!strcmp(match_validate(response,p,2),"snap_too_far"));
    cJSON_ReplaceItemInArray(cJSON_GetObjectItem(response,"tracepoints"),1,cJSON_CreateNull());
    assert(!strcmp(match_validate(response,p,2),"unmatched_point"));
    cJSON_Delete(response);
    response=cJSON_Parse("{\"code\":\"NoMatch\"}");
    assert(!strcmp(match_validate(response,p,2),"no_match")); cJSON_Delete(response);
    assert(!strcmp(match_validate(NULL,p,2),"invalid_response"));
    puts("PASS: per-pair uniform times, rounding, shared endpoints, stationary pairs, bounded gaps, sessions, confidence, bicycle modes, outliers");
}
