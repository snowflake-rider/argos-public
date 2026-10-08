#define _POSIX_C_SOURCE 200809L
#include "gpsd_reader.h"
#ifdef ARGOS_WITH_GPSD
#include <gps.h>
#endif
#include <stdio.h>
#include <string.h>

#ifdef ARGOS_WITH_GPSD
#include <errno.h>
#include <math.h>
#include <poll.h>
#include <sys/socket.h>
#include <time.h>

#if GPSD_API_MAJOR_VERSION != 14
#error "This adapter is qualified against libgps API 14 (GPSD 3.25). Review before upgrading."
#endif

#define FRESH_SECONDS 3.0
#define LINE_CAPACITY 16384

static struct gps_data_t session;
static bool connected;
static char server_port[6], device_path[GPS_PATH_MAX];
static char line[LINE_CAPACITY];
static size_t line_length;
static bool dropping_line;
static gps_data_point latest, gga;
static double fix_received, gga_received, sky_received, retry_at;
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
    memset(&gga, 0, sizeof gga);
    fix_received = gga_received = sky_received = -1;
    sky_used = 0;
    sky_hdop = 0;
    line_length = 0;
    dropping_line = false;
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
    point->fix_quality = nmea_quality(fix->status);
    if (fix->mode == MODE_3D && isfinite(fix->altMSL))
    {
        point->altitude_valid = true;
        point->altitude_m = fix->altMSL;
    }
    if (isfinite(fix->speed) && fix->speed >= 0 && isfinite(fix->speed * 3.6))
    {
        point->speed_valid = true;
        point->speed_kmh = fix->speed * 3.6;
    }
    if (isfinite(fix->track) && fix->track >= 0 && fix->track < 360)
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

static void consume_line(char *message, double now)
{
    if (message[0] == '$')
    {
        gps_data_point parsed;
        if (parse_gga_sentence(message, &parsed) == 0)
        {
            gga = parsed;
            gga_received = now;
        }
        return;
    }
    if (message[0] != '{')
        return;
    /* gps_unpack is the official decoder. A fresh report prevents omitted
     * fields or a SKY-only update from reviving an old fix. */
    struct gps_data_t report;
    memset(&report, 0, sizeof report);
    gps_clear_fix(&report.fix);
    report.dop.hdop = NAN;
    if (gps_unpack(message, &report) != 0)
        return;
    if (strcmp(report.dev.path, device_path) != 0)
        return;
    if (report.set & MODE_SET)
    {
        gpsd_point_from_report(&report, &latest);
        fix_received = now;
    }
    if (report.set & SATELLITE_SET)
    {
        sky_used = report.satellites_used;
        sky_hdop = report.dop.hdop;
        sky_received = now;
    }
    if ((report.set & DEVICE_SET) && report.dev.activated.tv_sec == 0)
    {
        reset_measurements();
    }
}

static void consume_bytes(const char *bytes, size_t count, double now)
{
    for (size_t i = 0; i < count; ++i)
    {
        if (bytes[i] == '\n')
        {
            if (!dropping_line)
            {
                if (line_length && line[line_length - 1] == '\r')
                    --line_length;
                line[line_length] = '\0';
                consume_line(line, now);
            }
            line_length = 0;
            dropping_line = false;
        }
        else if (!dropping_line)
        {
            if (line_length + 1 < sizeof line)
                line[line_length++] = bytes[i];
            else
            {
                reset_measurements();
                dropping_line = true;
            }
        }
    }
}

void close_gpsd_reader(void)
{
    if (connected)
        gps_close(&session);
    connected = false;
    reset_measurements();
}

int prepare_gpsd_reader(const char *port, const char *device)
{
    if (!port || !device || strlen(port) >= sizeof server_port || !*device || strlen(device) >= sizeof device_path)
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
                if (gps_stream(&session, WATCH_ENABLE | WATCH_JSON | WATCH_RARE | WATCH_DEVICE,
                               device_path) != 0)
                    close_gpsd_reader();
                else
                    fprintf(stderr, "GPSD connected: localhost:%s (%s)\n", server_port, device_path);
            }
        }
        int wait_ms = (int)((deadline - monotonic_seconds()) * 1000);
        if (wait_ms <= 0)
            break;
        if (wait_ms > 100)
            wait_ms = 100;
        struct pollfd fd = {.fd = connected ? session.gps_fd : -1, .events = POLLIN};
        int ready = poll(&fd, 1, wait_ms);
        if (ready < 0 && errno == EINTR)
            continue;
        if (ready < 0)
            return -1;
        if (connected && ready > 0)
        {
            char buffer[8192];
            ssize_t count = recv(session.gps_fd, buffer, sizeof buffer, MSG_DONTWAIT);
            if (count > 0)
                consume_bytes(buffer, (size_t)count, monotonic_seconds());
            else if (count == 0 || (errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR))
            {
                fprintf(stderr, "GPSD disconnected; retrying\n");
                close_gpsd_reader();
                retry_at = monotonic_seconds() + 2;
            }
        }
    }
    double now = monotonic_seconds();
    memset(point, 0, sizeof *point);
    if (!connected || fix_received < 0 || now - fix_received >= FRESH_SECONDS)
        return 0;
    *point = latest;
    if (sky_received >= 0 && now - sky_received < FRESH_SECONDS)
    {
        point->satellites_used = sky_used >= 0 ? sky_used : 0;
        point->hdop = isfinite(sky_hdop) && sky_hdop > 0 ? sky_hdop : 0;
    }
    /* Preserve exact GGA diagnostics when available. Archived GSV without GSA
     * cannot tell GPSD how many satellites contributed to the position. */
    if (gga_received >= 0 && now - gga_received < FRESH_SECONDS && (!point->position_valid || (point->datetime_valid && point->hour == gga.hour && point->minute == gga.minute && fabs(point->second - gga.second) < 0.001)))
    {
        point->satellites_used = gga.satellites_used;
        point->hdop = isfinite(gga.hdop) && gga.hdop > 0 ? gga.hdop : 0;
        point->fix_quality = point->position_valid ? gga.fix_quality : 0;
    }
    return 0;
}
#else
int prepare_gpsd_reader(const char *port, const char *device)
{
    (void)port;
    (void)device;
    fprintf(stderr, "GPSD support not built. Configure xmake with --gpsd=y.\n");
    return -1;
}
int read_gpsd(gps_data_point *point)
{
    (void)point;
    return -1;
}
void close_gpsd_reader(void) {}
#endif
