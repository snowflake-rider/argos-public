#define main direct_main
#include "../src/sensor_stream.c"
#undef main
#include <assert.h>

int main(void) {
    static stream_state s={.mutex=PTHREAD_MUTEX_INITIALIZER,.rider=2,
        .device="/dev/test",.uwb_port="/dev/uwb-test"};
    strcpy(s.session,"0123456789abcdef0123456789abcdef");
    snprintf(s.identity,sizeof s.identity,"r2-%s",s.session);
    gps_data_point point={0}; size_t a=0,b=0;
    char *first=raw_payload(&s,&point,1,&a),*next=raw_payload(&s,&point,2,&b);
    assert(first && next && a==b && memcmp(first,next,a));
    argos_GpsBatch decoded;
    assert(!decode_gps_protobuf((uint8_t *)first,a,&decoded));
    assert(decoded.user_id==2 && !strcmp(decoded.session_id,s.identity));
    assert(decoded.points_count==1 && !decoded.points[0].has_position);
    free(first); free(next);
    cJSON *json=gps_payload(&s,&point,1,12345);
    assert(cJSON_IsNull(cJSON_GetObjectItem(json,"latitude")));
    assert(cJSON_IsNull(cJSON_GetObjectItem(json,"ts_ms")));
    assert(cJSON_IsFalse(cJSON_GetObjectItem(json,"synthetic"))); cJSON_Delete(json);
    point=(gps_data_point){.position_valid=true,.latitude_deg=37.65,.longitude_deg=126.77,
        .datetime_valid=true,.year=2026,.month=10,.day=11,.hour=10,.minute=0,.second=1.25};
    assert(point_time(&point)==1791712801250LL);
    first=raw_payload(&s,&point,3,&a); assert(first);
    assert(!decode_gps_protobuf((uint8_t *)first,a,&decoded));
    assert(decoded.points[0].has_position && decoded.points[0].position.latitude_deg==37.65);
    assert(decoded.points[0].has_datetime_utc && decoded.points[0].datetime_utc.second==1.25); free(first);
    uwb_reading reading={.peer_address=0xAA01,.wire_address=0x01AA,.distance_cm=0};
    json=uwb_payload(&s,&reading,1);
    assert(cJSON_GetObjectItem(json,"distance_m")->valuedouble==0);
    assert(!strcmp(cJSON_GetObjectItem(json,"peer_address")->valuestring,"AA01"));
    assert(cJSON_IsNull(cJSON_GetObjectItem(json,"snr_db"))); cJSON_Delete(json);
    assert(!enqueue(&s,RAW,"first",strdup("original"),8));
    for (int i=1;i<QUEUE_CAP;i++) assert(!enqueue(&s,UWB,"range",strdup("range"),5));
    assert(enqueue(&s,RAW,"overflow",strdup("later"),5)==-1);
    assert(s.dropped==1 && s.count==QUEUE_CAP && !strcmp(s.queue[s.head].bytes,"original"));
    for (size_t i=0;i<s.count;i++) free(s.queue[i].bytes);
    s.count=s.head=s.bytes=0;
    assert(!enqueue(&s,RAW,"large",calloc(1,QUEUE_BYTES),QUEUE_BYTES));
    assert(enqueue(&s,RAW,"bytes-overflow",strdup("x"),1)==-1);
    assert(s.count==1 && s.bytes==QUEUE_BYTES); free(s.queue[0].bytes);
    puts("PASS direct stream: protobuf contracts, distinct no-fix identity, real GPS time, UWB zero range, bounded RAM overflow preserves pending bytes");
    return 0;
}
