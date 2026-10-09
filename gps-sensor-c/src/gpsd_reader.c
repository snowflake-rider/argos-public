#define _POSIX_C_SOURCE 200809L
#include "gpsd_reader.h"
#include <gps.h>
#include <stdio.h>
#include <string.h>

#include <errno.h>
#include <math.h>
#include <poll.h>
#include <fcntl.h>
#include <time.h>

#if GPSD_API_MAJOR_VERSION != 14
#error "This adapter is qualified against libgps API 14 (GPSD 3.25). Review before upgrading."
#endif

#define FRESH_SECONDS 3.0

static struct gps_data_t session;
static bool connected;
static char server_port[6], device_path[GPS_PATH_MAX];
static gps_data_point latest;
static double fix_received, sky_received, dop_received, retry_at;
static int sky_used;
static double sky_hdop;

static double monotonic_seconds(void)
{
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return now.tv_sec + now.tv_nsec / 1e9;
}

static void reset_measurements(void)
{
    memset(&latest, 0, sizeof latest);
    fix_received = sky_received = dop_received = -1;
    sky_used = 0;
    sky_hdop = 0;
}

/* GPSD status is NOT the NMEA GGA quality enum. */
static int nmea_quality(int status)
{
    switch (status)
    {
    case STATUS_GPS:
        return 1;
    case STATUS_DGPS:
        return 2;
    case STATUS_PPS_FIX:
        return 3;
    case STATUS_RTK_FIX:
        return 4;
    case STATUS_RTK_FLT:
        return 5;
    case STATUS_DR:
        return 6;
    case STATUS_SIM:
        return 8;
    default:
        return 0; /* Unknown / hybrid / time-only have no exact mapping. */
    }
}

void gpsd_point_from_report(const struct gps_data_t *report, gps_data_point *point)
{
    memset(point, 0, sizeof *point);
    const struct gps_fix_t *fix = &report->fix;
    bool valid = (report->set & MODE_SET) && (report->set & LATLON_SET) && (fix->mode == MODE_2D || fix->mode == MODE_3D) && isfinite(fix->latitude) && fabs(fix->latitude) <= 90 && isfinite(fix->longitude) && fabs(fix->longitude) <= 180;
    if (!valid)
        return;
    point->position_valid = true;
    point->latitude_deg = fix->latitude;
    point->longitude_deg = fix->longitude;
    point->fix_quality = (report->set & STATUS_SET) ? nmea_quality(fix->status) : 0;
    if ((report->set & ALTITUDE_SET) && fix->mode == MODE_3D && isfinite(fix->altMSL))
    {
        point->altitude_valid = true;
        point->altitude_m = fix->altMSL;
    }
    if ((report->set & SPEED_SET) && isfinite(fix->speed) && fix->speed >= 0 && isfinite(fix->speed * 3.6))
    {
        point->speed_valid = true;
        point->speed_kmh = fix->speed * 3.6;
    }
    if ((report->set & TRACK_SET) && isfinite(fix->track) && fix->track >= 0 && fix->track < 360)
    {
        point->course_valid = true;
        point->course_deg = fix->track;
    }
    if ((report->set & TIME_SET) && fix->time.tv_sec > 0 && fix->time.tv_nsec >= 0 && fix->time.tv_nsec < 1000000000)
    {
        struct tm utc;
        if (gmtime_r(&fix->time.tv_sec, &utc))
        {
            point->datetime_valid = true;
            point->year = utc.tm_year + 1900;
            point->month = utc.tm_mon + 1;
            point->day = utc.tm_mday;
            point->hour = utc.tm_hour;
            point->minute = utc.tm_min;
            point->second = utc.tm_sec + fix->time.tv_nsec / 1e9;
        }
    }
}

/* Only flags from this read may refresh our caches. libgps owns framing and
 * its private receive buffer; clear public measurements, never the session. */
static void clear_report(void)
{
    session.set = 0;
    gps_clear_fix(&session.fix);
    memset(&session.dev, 0, sizeof session.dev);
    session.dop.hdop = NAN;
    session.satellites_used = 0;
}

static void consume_report(double now)
{
    if (!(session.set & PACKET_SET) || strcmp(session.dev.path, device_path) != 0)
        return;
    if (session.set & MODE_SET)
    {
        gpsd_point_from_report(&session, &latest);
        fix_received = now;
    }
    if (session.set & SATELLITE_SET)
    {
        sky_used = session.satellites_used;
        sky_received = now;
    }
    if (session.set & DOP_SET)
    {
        sky_hdop = session.dop.hdop;
        dop_received = now;
    }
    if ((session.set & DEVICE_SET) && session.dev.activated.tv_sec == 0)
        reset_measurements();
}

static void disconnect_gpsd(void)
{
    if (connected)
        gps_close(&session);
    connected = false;
    reset_measurements();
}

void close_gpsd_reader(void)
{
    if (connected)
        (void)gps_stream(&session, WATCH_DISABLE, NULL);
    disconnect_gpsd();
}

int prepare_gpsd_reader(const char *port, const char *device)
{
    if (!port || !*port || !device || strlen(port) >= sizeof server_port || !*device || strlen(device) >= sizeof device_path)
        return -1;
    close_gpsd_reader();
    strcpy(server_port, port);
    strcpy(device_path, device);
    retry_at = 0;
    return 0;
}

int read_gpsd(gps_data_point *point)
{
    if (!point)
        return -1;
    double deadline = monotonic_seconds() + 1;
    while (monotonic_seconds() < deadline)
    {
        double now = monotonic_seconds();
        if (!connected && now >= retry_at)
        {
            retry_at = now + 2;
            if (gps_open("127.0.0.1", server_port, &session) == 0)
            {
                connected = true;
                int socket_flags = fcntl(session.gps_fd, F_GETFL);
                if (socket_flags < 0)
                    disconnect_gpsd();
                else if (gps_stream(&session, WATCH_ENABLE | WATCH_JSON | WATCH_DEVICE,
                               device_path) != 0)
                    disconnect_gpsd();
                else if (fcntl(session.gps_fd, F_SETFL,
                               socket_flags | O_NONBLOCK) == -1)
                    disconnect_gpsd();
                else
                    fprintf(stderr, "GPSD connected: localhost:%s (%s)\n", server_port, device_path);
            }
        }
        int wait_ms = (int)((deadline - monotonic_seconds()) * 1000);
        if (wait_ms <= 0)
            break;
        if (wait_ms > 100)
            wait_ms = 100;
        if (!connected)
        {
            if (poll(NULL, 0, wait_ms) < 0 && errno != EINTR)
                return -1;
            continue;
        }
        /* A short wait serves the one-second output cadence, not a failure
         * timeout. A quiet receiver stays connected and its fix ages out. */
        if (!gps_waiting(&session, wait_ms * 1000))
            continue;
        clear_report();
        int count = gps_read(&session, NULL, 0);
        if (count < 0)
        {
            fprintf(stderr, "GPSD disconnected; retrying\n");
            disconnect_gpsd();
            retry_at = monotonic_seconds() + 2;
        }
        else if (count == 0)
        {
            /* gps_waiting also sees partial buffered packets. Nonblocking
             * reads plus this wait avoid hanging or spinning on a fragment. */
            struct pollfd fd = {.fd = session.gps_fd, .events = POLLIN};
            if (poll(&fd, 1, wait_ms) < 0 && errno != EINTR)
                return -1;
        }
        else
            consume_report(monotonic_seconds());
    }
    double now = monotonic_seconds();
    memset(point, 0, sizeof *point);
    if (!connected || fix_received < 0 || now - fix_received >= FRESH_SECONDS)
        return 0;
    *point = latest;
    if (sky_received >= 0 && now - sky_received < FRESH_SECONDS)
        point->satellites_used = sky_used >= 0 ? sky_used : 0;
    if (dop_received >= 0 && now - dop_received < FRESH_SECONDS)
        point->hdop = isfinite(sky_hdop) && sky_hdop > 0 ? sky_hdop : 0;
    return 0;
}
