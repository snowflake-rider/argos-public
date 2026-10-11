#define main direct_main
#include "../src/sensor_stream.c"
#undef main
#include <assert.h>

int main(void) {
    static stream_state s={.mutex=PTHREAD_MUTEX_INITIALIZER,.rider=2,.push_fd=-1,
        .device="/dev/test",.uwb_port="/dev/uwb-test",.host="pi2304"};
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
    char id[192],last[96]="";
    cJSON *radar=cJSON_Parse("{\"state\":\"ok\",\"received_at_ms\":1000,\"targets\":[]}");
    assert(changed(radar,"state",last,sizeof last) && !changed(radar,"state",last,sizeof last));
    cJSON_ReplaceItemInObject(radar,"state",cJSON_CreateString("disconnected"));
    assert(changed(radar,"state",last,sizeof last));
    char *event=telemetry_payload(&s,RADAR,7,radar,id,sizeof id); json=cJSON_Parse(event); free(event);
    assert(!strcmp(id,"r2:0123456789abcdef0123456789abcdef:radar:7"));
    assert(!strcmp(cJSON_GetObjectItem(json,"type")->valuestring,"radar.status"));
    assert(!strcmp(cJSON_GetObjectItem(json,"event_id")->valuestring,id));
    assert(!strcmp(cJSON_GetObjectItem(cJSON_GetObjectItem(json,"radar"),"state")->valuestring,"disconnected"));
    cJSON_Delete(json);
    cJSON *link=cJSON_Parse("{\"connected\":true,\"received_at_ms\":5}"); last[0]=0;
    assert(changed(link,"connected",last,sizeof last) && !changed(link,"connected",last,sizeof last));
    cJSON_Delete(link);
    assert(!local_json(1,"/latest") && !file_json("/nonexistent-argos-status"));
    /* A full queue counts refused telemetry separately from lost GPS. */
    assert(!enqueue(&s,RAW,"first",strdup("original"),8));
    for (int i=1;i<QUEUE_CAP;i++) assert(!enqueue(&s,RAW,"gps",strdup("point"),5));
    assert(enqueue(&s,RAW,"overflow",strdup("later"),5)==-1);
    assert(enqueue(&s,UWB,"uwb",strdup("range"),5)==-1);
    assert(s.dropped==1 && s.telemetry_dropped==1 && s.count==QUEUE_CAP && !strcmp(s.queue[s.head].bytes,"original"));
    for (size_t i=0;i<s.count;i++) free(s.queue[i].bytes);
    s.count=s.head=s.bytes=0;
    assert(!enqueue(&s,RAW,"large",calloc(1,QUEUE_BYTES),QUEUE_BYTES));
    assert(enqueue(&s,RAW,"bytes-overflow",strdup("x"),1)==-1);
    assert(s.count==1 && s.bytes==QUEUE_BYTES); free(s.queue[0].bytes);
    /* Phone feed: only Tailscale or loopback targets, one self-describing datagram per reading. */
    static stream_state none={.push_fd=-1};
    assert(!push_configure(&none,NULL) && none.push_fd<0);
    push(&none,"gps",NULL); push_radar(&none,NULL);
    assert(push_configure(&none,"192.168.1.20:8770")==-1 && push_configure(&none,"8.8.8.8:8770")==-1);
    assert(push_configure(&none,"100.64.10.5")==-1 && push_configure(&none,"100.64.10.5:0")==-1);
    assert(push_configure(&none,"100.128.0.1:8770")==-1 && push_configure(&none,"phone.ts.net:8770")==-1);
    assert(!push_configure(&none,"100.64.10.5:8770") && none.push_fd>=0); close(none.push_fd);
    int receiver=socket(AF_INET,SOCK_DGRAM,0); assert(receiver>=0);
    struct sockaddr_in local={.sin_family=AF_INET,.sin_addr.s_addr=htonl(INADDR_LOOPBACK)}; socklen_t size=sizeof local;
    assert(!bind(receiver,(struct sockaddr *)&local,sizeof local) && !getsockname(receiver,(struct sockaddr *)&local,&size));
    struct timeval wait={.tv_sec=2}; setsockopt(receiver,SOL_SOCKET,SO_RCVTIMEO,&wait,sizeof wait);
    char target[32],datagram[2048]; snprintf(target,sizeof target,"127.0.0.1:%u",ntohs(local.sin_port));
    assert(!push_configure(&s,target));
    cJSON *frame=cJSON_Parse("{\"schema_version\":1,\"source\":\"rear-radar\",\"status\":\"ok\",\"connected\":true,"
        "\"stale\":false,\"radar_present\":true,\"age_seconds\":0.1,\"sequence\":9,\"warning\":\"SAFE\",\"target_count\":0,"
        "\"targets\":[],\"device_address\":\"AA:BB\",\"last_error\":\"private\",\"frames_received\":3}");
    cJSON *targets=cJSON_GetObjectItem(frame,"targets");
    for (int i=0;i<10;i++) cJSON_AddItemToArray(targets,cJSON_Parse(
        "{\"distance_m\":42,\"speed_kmh\":35,\"angle_deg\":-12,\"direction\":1,\"snr\":120,\"ttc_seconds\":4.32}"));
    push_radar(&s,frame); cJSON_Delete(frame);
    ssize_t got=recv(receiver,datagram,sizeof datagram-1,0); assert(got>0 && got<=1252); datagram[got]=0;
    assert(!strstr(datagram,"private") && !strstr(datagram,"AA:BB"));
    json=cJSON_Parse(datagram);
    assert(cJSON_GetObjectItem(json,"v")->valueint==1 && !strcmp(cJSON_GetObjectItem(json,"kind")->valuestring,"radar"));
    assert(!strcmp(cJSON_GetObjectItem(json,"device")->valuestring,"pi2304") && cJSON_GetObjectItem(json,"rider_id")->valueint==2);
    assert(cJSON_GetObjectItem(json,"seq")->valueint==1 && cJSON_GetObjectItem(json,"sent_at_ms")->valuedouble>0);
    assert(cJSON_GetArraySize(cJSON_GetObjectItem(cJSON_GetObjectItem(json,"body"),"targets"))==10); cJSON_Delete(json);
    json=gps_payload(&s,&point,4,12345); push(&s,"gps",json); cJSON_Delete(json);
    got=recv(receiver,datagram,sizeof datagram-1,0); assert(got>0 && got<=1200); datagram[got]=0;
    json=cJSON_Parse(datagram);
    assert(cJSON_GetObjectItem(json,"seq")->valueint==2 && cJSON_IsTrue(cJSON_GetObjectItem(cJSON_GetObjectItem(json,"body"),"fix_valid")));
    cJSON_Delete(json); close(receiver); close(s.push_fd);
    assert(atomic_load(&s.push_sent)==2 && !atomic_load(&s.push_failed));
    puts("PASS direct stream: protobuf contracts, distinct no-fix identity, real GPS time, UWB zero range, radar/LoRa telemetry events and change detection, bounded RAM overflow preserves pending bytes, Tailscale-only phone datagrams");
    return 0;
}
