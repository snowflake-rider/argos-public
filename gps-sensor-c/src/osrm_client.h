#pragma once

#include "gps_reader.h"
#include <stddef.h>

typedef struct
{
    unsigned port;           // Local OSRM port; normally 5000.
    unsigned timeout_seconds;
    unsigned snap_radius_m;  // Maximum distance from each endpoint to a road.
} osrm_options;

#define OSRM_OPTIONS_DEFAULT ((osrm_options){5000, 10, 500})

typedef enum
{
    OSRM_OK = 0,
    OSRM_INVALID_ARGUMENT,
    OSRM_IO_ERROR,
    OSRM_HTTP_ERROR,
    OSRM_TIMEOUT,
    OSRM_RESPONSE_TOO_LARGE
} osrm_status;

/* Request a bicycle route from a valid current GPS position to a destination.
 * Pass NULL options for OSRM_OPTIONS_DEFAULT. Calls localhost only.
 * The bicycle profile must already be loaded by the OSRM daemon.
 *
 * This is a blocking call: run outside the GPS acquisition loop. For rerouting,
 * call again with the latest valid fix and the same destination. The caller owns
 * GPS freshness checks, off-route detection, cooldowns, and the previous route.
 *
 * json_capacity includes space for a terminating NUL. json_size excludes it.
 * OSRM_OK means an HTTP success; the caller must also check JSON code == "Ok"
 * and routes before replacing its route. The unmodified JSON contains full
 * GeoJSON geometry, distance (meters), duration (seconds), and turn steps.
 * OSRM_HTTP_ERROR preserves the error body (e.g. code NoRoute or NoSegment).
 * Other errors clear json/json_size. Do not use input and output buffers that
 * overlap. Requires curl >= 7.76 on PATH; no shell or temporary file is used.
 */
osrm_status osrm_request_route(const gps_data_point *current,
                               double destination_latitude_deg,
                               double destination_longitude_deg,
                               const osrm_options *options,
                               char *json, size_t json_capacity,
                               size_t *json_size);

const char *osrm_status_message(osrm_status status);
