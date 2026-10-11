#define main live_main
#include "../src/gps_live.c"
#undef main
#include <assert.h>

int main(void) {
    struct gps_data_t report={0};
    strcpy(report.dev.path,"/dev/test");
    report.set=PACKET_SET|MODE_SET|LATLON_SET|TIME_SET;
    report.fix.mode=MODE_2D; report.fix.latitude=37.65; report.fix.longitude=126.77;
    report.fix.time.tv_sec=1700000000; report.fix.time.tv_nsec=123000000;
    char *payload=live_payload(&report,"/dev/test",1,1,"run"); assert(payload);
    cJSON *json=cJSON_Parse(payload); free(payload);
    assert(cJSON_IsTrue(cJSON_GetObjectItem(json,"fix_valid")));
    assert(cJSON_GetObjectItem(json,"ts_ms")->valuedouble==1700000000123.0);
    assert(cJSON_GetObjectItem(json,"latitude")->valuedouble==37.65);
    assert(cJSON_IsFalse(cJSON_GetObjectItem(json,"inferred"))); cJSON_Delete(json);
    assert(!live_payload(&report,"/dev/other",1,1,"run"));
    report.fix.mode=MODE_NO_FIX;
    payload=live_payload(&report,"/dev/test",1,2,"run"); assert(payload);
    json=cJSON_Parse(payload); free(payload);
    assert(cJSON_IsFalse(cJSON_GetObjectItem(json,"fix_valid")));
    assert(cJSON_IsNull(cJSON_GetObjectItem(json,"latitude"))); cJSON_Delete(json);
    report.set=PACKET_SET|SATELLITE_SET;
    assert(!live_payload(&report,"/dev/test",1,3,"run"));
    puts("PASS: new TPV only, device isolation, GPS vs receipt timestamps, no-fix null coordinates, measured provenance");
}
