#include "osrm_client.h"
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

int main(int argc, char **argv)
{
    gps_data_point fix = {.latitude_deg = 37.513, .longitude_deg = 127.099,
                          .position_valid = true};
    osrm_options options = OSRM_OPTIONS_DEFAULT;
    char small[32] = "old response";
    size_t size = 123;
    assert(osrm_request_route(NULL, 37.515, 127.105, NULL, small, sizeof small,
                              &size) == OSRM_INVALID_ARGUMENT);
    assert(size == 0 && small[0] == '\0');
    fix.position_valid = false;
    assert(osrm_request_route(&fix, 37.515, 127.105, NULL, small, sizeof small,
                              &size) == OSRM_INVALID_ARGUMENT);
    fix.position_valid = true;
    assert(osrm_request_route(&fix, NAN, 127.105, NULL, small, sizeof small,
                              &size) == OSRM_INVALID_ARGUMENT);
    fix.longitude_deg = INFINITY;
    assert(osrm_request_route(&fix, 37.515, 127.105, NULL, small, sizeof small,
                              &size) == OSRM_INVALID_ARGUMENT);
    fix.longitude_deg = 127.099;
    assert(osrm_request_route(&fix, 91, 127.105, NULL, small, sizeof small,
                              &size) == OSRM_INVALID_ARGUMENT);
    options.port = 65536;
    assert(osrm_request_route(&fix, 37.515, 127.105, &options, small, sizeof small,
                              &size) == OSRM_INVALID_ARGUMENT);
    osrm_trace_point trace[2] = {{37.513, 127.099, 1700000000},
                               {37.515, 127.105, 1700000020}};
    options = OSRM_OPTIONS_DEFAULT;
    assert(osrm_request_match(trace, 1, &options, small, sizeof small,
                              &size) == OSRM_INVALID_ARGUMENT);
    trace[1].timestamp_seconds = trace[0].timestamp_seconds;
    assert(osrm_request_match(trace, 2, &options, small, sizeof small,
                              &size) == OSRM_INVALID_ARGUMENT);
    trace[1].timestamp_seconds++;
    trace[1].latitude = NAN;
    assert(osrm_request_match(trace, 2, &options, small, sizeof small,
                              &size) == OSRM_INVALID_ARGUMENT);
    assert(size == 0 && small[0] == '\0');
    if (argc == 1) return 0;
    // Used by the Python HTTP fixture and an optional live OSRM smoke check.
    assert(argc == 5 || argc == 6);
    options = OSRM_OPTIONS_DEFAULT;
    options.port = (unsigned)strtoul(argv[1], NULL, 10);
    osrm_status expected = (osrm_status)atoi(argv[2]);
    size_t capacity = (size_t)strtoul(argv[3], NULL, 10);
    options.timeout_seconds = (unsigned)strtoul(argv[4], NULL, 10);
    if (argc == 6) fix.latitude_deg = strtod(argv[5], NULL);
    assert(capacity >= 2 && capacity <= 16 * 1024 * 1024);
    char *json = malloc(capacity);
    assert(json);
    osrm_status result = osrm_request_route(&fix, 37.515, 127.105, &options,
                                            json, capacity, &size);
    if (result != expected)
    {
        fprintf(stderr, "Expected status %d, got %d: %s\n", expected, result,
                osrm_status_message(result));
        free(json);
        return 1;
    }
    assert(size < capacity && json[size] == '\0');
    if (result != OSRM_OK && result != OSRM_HTTP_ERROR)
        assert(size == 0);
    assert(fwrite(json, 1, size, stdout) == size);
    free(json);
    return 0;
}
