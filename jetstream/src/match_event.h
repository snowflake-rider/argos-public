#pragma once
#include "gps_match.h"
typedef struct { match_fix points[MATCH_POINTS]; size_t count; int64_t cursor; const char *reason; } match_window;
char *match_event_payload(const match_window *w, const char *status, const cJSON *response,
                         const cJSON *manifest, int rider, int synthetic, int interval, char id[192]);
