#pragma once
#include <stdint.h>
#include <stddef.h>
#include "cJSON.h"

#define MATCH_POINTS 24
#define MATCH_MAX_GAP_MS 120000
#define MATCH_MAX_SPEED_MPS 15.0
typedef struct {
    int64_t row, ts_ms;
    double latitude, longitude;
    char session[65];
} match_fix;

double match_distance(double lat1,double lon1,double lat2,double lon2);
/* NULL means a bounded, plausible transition; otherwise never bridge it. */
const char *match_boundary(const match_fix *a,const match_fix *b);
/* Only "matched" permits using returned geometry as an inference. */
const char *match_validate(const cJSON *response,const match_fix *points,size_t count);
/* Uniform time intervals per observation pair, rounded to the nearest ms.
 * Shared step/leg endpoints are emitted once; stationary legs retain both times.
 * Returns an owned JSON array, or NULL for rejected/invalid matches or allocation failure. */
cJSON *match_timed_points(const cJSON *response,const match_fix *points,size_t count);
