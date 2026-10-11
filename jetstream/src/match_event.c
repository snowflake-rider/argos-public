#include "match_event.h"
#include <stdio.h>
#include <string.h>

char *match_event_payload(const match_window *w,const char *status,const cJSON *response,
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
