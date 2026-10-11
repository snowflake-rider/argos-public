#include "gps_match.h"
#include <math.h>
#include <string.h>

double match_distance(double lat1,double lon1,double lat2,double lon2) {
    const double rad=0.017453292519943295;
    double a=sin((lat2-lat1)*rad/2),b=sin((lon2-lon1)*rad/2);
    return 12742000*asin(sqrt(fmin(1,a*a+cos(lat1*rad)*cos(lat2*rad)*b*b)));
}
const char *match_boundary(const match_fix *a,const match_fix *b) {
    if (strcmp(a->session,b->session)) return "session_change";
    if (b->ts_ms/1000<=a->ts_ms/1000) return "non_monotonic";
    int64_t gap=b->ts_ms-a->ts_ms;
    if (gap>MATCH_MAX_GAP_MS) return "gap_too_long";
    if (match_distance(a->latitude,a->longitude,b->latitude,b->longitude)/(gap/1000.0)>MATCH_MAX_SPEED_MPS)
        return "implausible_speed";
    return NULL;
}
static const cJSON *get(const cJSON *o,const char *key) { return cJSON_GetObjectItemCaseSensitive(o,key); }
static int text_is(const cJSON *o,const char *s) { return cJSON_IsString(o) && !strcmp(o->valuestring,s); }
static int number(const cJSON *o,double low,double high) {
    return cJSON_IsNumber(o) && isfinite(o->valuedouble) && o->valuedouble>=low && o->valuedouble<=high;
}
static int coordinate(const cJSON *p) {
    return cJSON_IsArray(p) && cJSON_GetArraySize(p)==2 &&
        number(cJSON_GetArrayItem(p,0),-180,180) && number(cJSON_GetArrayItem(p,1),-90,90);
}
static int geometry(const cJSON *g) {
    const cJSON *points=get(g,"coordinates"),*p;
    if (!text_is(get(g,"type"),"LineString") || !cJSON_IsArray(points) ||
        cJSON_GetArraySize(points)<2 || cJSON_GetArraySize(points)>20000) return 0;
    cJSON_ArrayForEach(p,points) if (!coordinate(p)) return 0;
    return 1;
}
const char *match_validate(const cJSON *response,const match_fix *points,size_t count) {
    if (!response || !points || count<2 || count>MATCH_POINTS) return "invalid_response";
    if (text_is(get(response,"code"),"NoMatch") || text_is(get(response,"code"),"NoSegment")) return "no_match";
    if (!text_is(get(response,"code"),"Ok")) return "invalid_response";
    const cJSON *routes=get(response,"matchings"),*trace=get(response,"tracepoints");
    if (!cJSON_IsArray(routes) || cJSON_GetArraySize(routes)!=1) return "split_match";
    const cJSON *route=cJSON_GetArrayItem(routes,0),*legs=get(route,"legs");
    if (!number(get(route,"confidence"),0,1)) return "invalid_response";
    if (get(route,"confidence")->valuedouble<0.5) return "low_confidence";
    if (!cJSON_IsArray(trace) || cJSON_GetArraySize(trace)!=(int)count ||
        !cJSON_IsArray(legs) || cJSON_GetArraySize(legs)!=(int)count-1 || !geometry(get(route,"geometry")))
        return "invalid_response";
    for (size_t i=0;i<count;i++) {
        const cJSON *t=cJSON_GetArrayItem(trace,(int)i);
        if (!cJSON_IsObject(t)) return "unmatched_point";
        if (!number(get(t,"matchings_index"),0,0) || !number(get(t,"waypoint_index"),(double)i,(double)i) ||
            !coordinate(get(t,"location")) || !number(get(t,"distance"),0,1e9)) return "invalid_response";
        if (get(t,"distance")->valuedouble>50) return "snap_too_far";
        if (!i) continue;
        const cJSON *leg=cJSON_GetArrayItem(legs,(int)i-1),*steps=get(leg,"steps"),*step;
        if (!number(get(leg,"distance"),0,1e7) || !cJSON_IsArray(steps) || !cJSON_GetArraySize(steps))
            return "invalid_response";
        if (get(leg,"distance")->valuedouble/((points[i].ts_ms-points[i-1].ts_ms)/1000.0)>MATCH_MAX_SPEED_MPS)
            return "implausible_speed";
        cJSON_ArrayForEach(step,steps) {
            if (!text_is(get(step,"mode"),"cycling") && !text_is(get(step,"mode"),"pushing bike")) return "non_bicycle_mode";
            if (!geometry(get(step,"geometry"))) return "invalid_response";
        }
    }
    return "matched";
}

static int same_coordinate(const cJSON *a,const cJSON *b) {
    return a && b && cJSON_GetArrayItem(a,0)->valuedouble==cJSON_GetArrayItem(b,0)->valuedouble &&
        cJSON_GetArrayItem(a,1)->valuedouble==cJSON_GetArrayItem(b,1)->valuedouble;
}

cJSON *match_timed_points(const cJSON *response,const match_fix *points,size_t count) {
    if (strcmp(match_validate(response,points,count),"matched")) return NULL;
    const cJSON *route=cJSON_GetArrayItem(get(response,"matchings"),0),*leg=get(route,"legs")->child;
    cJSON *result=cJSON_CreateArray(),*coordinates=NULL;
    if (!result) return NULL;
    int index=0;
    for (size_t i=1;i<count;i++,leg=leg->next) {
        if (match_boundary(&points[i-1],&points[i])) goto fail;
        coordinates=cJSON_CreateArray();
        if (!coordinates) goto fail;
        const cJSON *step,*position,*previous=NULL;
        int n=0;
        cJSON_ArrayForEach(step,get(leg,"steps")) {
            cJSON_ArrayForEach(position,get(get(step,"geometry"),"coordinates")) {
                if (same_coordinate(previous,position)) continue;
                cJSON *copy=cJSON_Duplicate(position,1);
                if (!copy || !cJSON_AddItemToArray(coordinates,copy)) { cJSON_Delete(copy); goto fail; }
                previous=position;
                if (++n>20000) goto fail;
            }
        }
        if (!n) goto fail;
        if (n==1) { /* A stationary pair still has two distinct observation times. */
            cJSON *copy=cJSON_Duplicate(coordinates->child,1);
            if (!copy || !cJSON_AddItemToArray(coordinates,copy)) { cJSON_Delete(copy); goto fail; }
            n=2;
        }
        int j=0;
        cJSON_ArrayForEach(position,coordinates) {
            double lon=cJSON_GetArrayItem(position,0)->valuedouble,lat=cJSON_GetArrayItem(position,1)->valuedouble;
            if (i>1 && j==0) {
                const cJSON *last=result->child->prev;
                if (get(last,"longitude")->valuedouble==lon && get(last,"latitude")->valuedouble==lat) {
                    j++; continue;
                }
                /* OSRM may trim adjacent legs to slightly different positions.
                 * Preserve both coordinates at the shared observation time. */
            }
            if (index>=20000) goto fail;
            int64_t elapsed=points[i].ts_ms-points[i-1].ts_ms;
            int64_t ts=points[i-1].ts_ms+(elapsed*j+(n-1)/2)/(n-1);
            cJSON *p=cJSON_CreateObject();
            if (!p) goto fail;
            if (!cJSON_AddNumberToObject(p,"point_index",index++) ||
                !cJSON_AddNumberToObject(p,"after_row",(double)points[i-1].row) ||
                !cJSON_AddNumberToObject(p,"before_row",(double)points[i].row) ||
                !cJSON_AddNumberToObject(p,"ts_ms",(double)ts) ||
                !cJSON_AddNumberToObject(p,"latitude",lat) || !cJSON_AddNumberToObject(p,"longitude",lon) ||
                !cJSON_AddItemToArray(result,p)) { cJSON_Delete(p); goto fail; }
            j++;
        }
        cJSON_Delete(coordinates); coordinates=NULL;
    }
    return result;
fail:
    cJSON_Delete(coordinates); cJSON_Delete(result); return NULL;
}
