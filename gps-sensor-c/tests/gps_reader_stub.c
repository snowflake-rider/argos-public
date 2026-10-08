#include "gpsd_reader.h"
#include <fcntl.h>
#include <stdlib.h>
#include <signal.h>

// Only linked by the simulated integration test, never by the real application.
int prepare_gps_sensor(void)
{
    return open("/dev/null", O_RDONLY);
}

int read_gps(int fd, gps_data_point *point)
{
    (void)fd;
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

// Stub only acquisition for fast pipeline tests. test_gpsd_stream.py exercises
// the actual libgps adapter with an isolated local GPSD feed.
int prepare_gpsd_reader(const char *port, const char *device)
{
    (void)port;
    (void)device;
    return 0;
}

int read_gpsd(gps_data_point *point)
{
    return read_gps(-1, point);
}

void close_gpsd_reader(void) {}
