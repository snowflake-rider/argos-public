#include "gpsd_reader.h"
#include "find_module.h"
#include <string.h>
#include <stdlib.h>
#include <signal.h>

// Stub only acquisition for fast pipeline tests. test_gpsd_stream.py exercises
// the actual libgps adapter with an isolated local GPSD feed.
int prepare_gpsd_reader(const char *port, const char *device)
{
    (void)port;
    (void)device;
    return 0;
}

// Only linked by the simulated integration test, never by the real application.
int read_gpsd(gps_data_point *point)
{
    static int index;
    const char *limit = getenv("GPS_TEST_READ_COUNT");
    if (index >= (limit ? atoi(limit) : 1200))
    {
        if (getenv("GPS_TEST_READ_FAIL") == NULL)
            raise(SIGTERM);
        return -1;
    }
    *point = (gps_data_point){
        .latitude_deg=37.5, .longitude_deg=127, .altitude_m=15.5,
        .speed_kmh=12.25, .course_deg=90, .year=2026, .month=10, .day=8,
        .hour=1, .minute=index / 60, .second=index % 60 + 0.125,
        .satellites_used=8, .fix_quality=1, .hdop=0.9,
        .position_valid=true, .altitude_valid=true, .speed_valid=true,
        .course_valid=true, .datetime_valid=true
    };
    ++index;
    return 0;
}

void close_gpsd_reader(void) {}

/* Acquisition-only double for host-side protobuf pipeline tests. Real discovery
 * is exercised by test_find_module.c against libgps and filesystem fixtures. */
int find_modules(const find_module_options *options, module_inventory *out)
{
    (void)options;
    memset(out, 0, sizeof *out);
    out->gps.state = MODULE_FOUND;
    strcpy(out->gps.path, "/dev/test");
    return 0;
}
bool find_module_has_port(const module_port *port) { return port->path[0] != '\0'; }
void find_module_print(FILE *stream, const module_inventory *inventory)
{
    (void)stream;
    (void)inventory;
}
