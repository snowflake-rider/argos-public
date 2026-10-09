#define _POSIX_C_SOURCE 200809L
#include "sim.h"
#include "cJSON.h"
#include <errno.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define PI 3.14159265358979323846
#define EARTH_RADIUS_M 6371000.0
#define ROUTE_RADIUS_M 250.0
#define SPEED_MPS 5.0
#define CENTER_LAT 37.5186875
#define CENTER_LON 127.1065625

static struct timespec started, next_tick;
static bool initialized;
static gps_data_point *fixture;
static size_t fixture_count, fixture_index;

void close_sim(void)
{
    free(fixture);
    fixture = NULL;
    fixture_count = fixture_index = 0;
    initialized = false;
}

static int parse_point(const cJSON *row, gps_data_point *point, double *timestamp)
{
    static const char *keys[] = {"time_ms", "latitude_deg", "longitude_deg",
        "altitude_m", "speed_kmh", "course_deg", "satellites_used", "fix_quality", "hdop"};
    double values[9] = {0};
    bool valid[9] = {false}, seen[9] = {false};
    if (!cJSON_IsObject(row)) return -1;
    const cJSON *item;
    cJSON_ArrayForEach(item, row)
    {
        size_t i;
        for (i = 0; i < 9; ++i)
            if (strcmp(item->string, keys[i]) == 0) break;
        if (i == 9 || seen[i]) return -1;
        seen[i] = true;
        if (cJSON_IsNumber(item) && isfinite(item->valuedouble))
        {
            values[i] = item->valuedouble;
            valid[i] = true;
        }
        else if (!cJSON_IsNull(item)) return -1;
    }
    for (size_t i = 0; i < 9; ++i)
        if (!seen[i]) return -1;
    if (!valid[0] || values[0] < 0 || values[0] > 253402300799999.0 || floor(values[0]) != values[0] ||
        valid[1] != valid[2] || fabs(values[1]) > 90 || fabs(values[2]) > 180 ||
        values[4] < 0 || values[5] < 0 || values[5] >= 360 ||
        !valid[6] || values[6] < 0 || values[6] > 255 || floor(values[6]) != values[6] ||
        !valid[7] || values[7] < 0 || values[7] > 8 || floor(values[7]) != values[7] ||
        (valid[8] && values[8] <= 0) || (valid[1] && values[7] == 0) || (!valid[1] && values[7] != 0))
        return -1;
    time_t seconds = (time_t)(values[0] / 1000);
    struct tm utc;
    if (!gmtime_r(&seconds, &utc)) return -1;
    *timestamp = values[0];
    *point = (gps_data_point){
        .latitude_deg = values[1], .longitude_deg = values[2],
        .altitude_m = values[3], .speed_kmh = values[4], .course_deg = values[5],
        .satellites_used = (int)values[6], .fix_quality = (int)values[7], .hdop = values[8],
        .year = utc.tm_year + 1900, .month = utc.tm_mon + 1, .day = utc.tm_mday,
        .hour = utc.tm_hour, .minute = utc.tm_min,
        .second = utc.tm_sec + fmod(values[0], 1000) / 1000,
        .position_valid = valid[1], .altitude_valid = valid[3],
        .speed_valid = valid[4], .course_valid = valid[5], .datetime_valid = true,
    };
    return 0;
}

static int load_fixture(const char *path)
{
    // Bound both parsing memory and the number of retained readings.
    const size_t limit = 1024 * 1024;
    FILE *file = fopen(path, "rb");
    if (!file) return -1;
    char *text = malloc(limit + 1);
    if (!text) { fclose(file); return -1; }
    size_t length = fread(text, 1, limit, file);
    int failed = ferror(file) || length == limit || memchr(text, '\0', length) != NULL;
    fclose(file);
    text[length] = '\0';
    cJSON *root = failed ? NULL : cJSON_ParseWithLengthOpts(text, length + 1, NULL, true);
    free(text);
    int count = cJSON_IsArray(root) ? cJSON_GetArraySize(root) : 0;
    if (count < 1 || count > 3600) failed = 1;
    if (!failed)
    {
        fixture = calloc((size_t)count, sizeof *fixture);
        if (!fixture) failed = 1;
    }
    double previous = -1;
    const cJSON *row;
    if (!failed) cJSON_ArrayForEach(row, root)
    {
        double timestamp;
        if (parse_point(row, &fixture[fixture_count], &timestamp) != 0 || timestamp <= previous)
        { failed = 1; break; }
        previous = timestamp;
        ++fixture_count;
    }
    cJSON_Delete(root);
    if (failed)
    {
        fprintf(stderr, "Invalid simulator fixture: %s (row %zu).\n", path, fixture_count + 1);
        close_sim();
        errno = EINVAL;
        return -1;
    }
    return 0;
}

int prepare_sim(const char *path)
{
    close_sim();
    if (path && load_fixture(path) != 0) return -1;
    if (clock_gettime(CLOCK_MONOTONIC, &started) != 0)
    {
        close_sim();
        return -1;
    }
    next_tick = started;
    ++next_tick.tv_sec;
    initialized = true;
    return 0;
}

int read_sim(gps_data_point *point)
{
    if (!point || !initialized)
    {
        errno = EINVAL;
        return -1;
    }
    if (fixture && fixture_index == fixture_count) return 1;
    // Absolute monotonic deadlines avoid drift and wall-clock adjustments.
    int error = clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &next_tick, NULL);
    if (error != 0)
    {
        errno = error;
        return -1;
    }
    struct timespec now, utc_now;
    struct tm utc;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0 ||
        clock_gettime(CLOCK_REALTIME, &utc_now) != 0 ||
        !gmtime_r(&utc_now.tv_sec, &utc))
        return -1;

    ++next_tick.tv_sec;
    // If processing fell behind, skip missed ticks instead of flooding callers.
    if (next_tick.tv_sec < now.tv_sec ||
        (next_tick.tv_sec == now.tv_sec && next_tick.tv_nsec <= now.tv_nsec))
    {
        next_tick = now;
        ++next_tick.tv_sec;
    }

    if (fixture)
    {
        *point = fixture[fixture_index++];
        return 0;
    }

    double elapsed = difftime(now.tv_sec, started.tv_sec) +
                     (now.tv_nsec - started.tv_nsec) / 1e9;
    double angle = fmod(elapsed * SPEED_MPS / ROUTE_RADIUS_M, 2 * PI);
    double radius_deg = ROUTE_RADIUS_M / EARTH_RADIUS_M * 180 / PI;
    *point = (gps_data_point){
        .latitude_deg = CENTER_LAT + radius_deg * cos(angle),
        .longitude_deg = CENTER_LON + radius_deg * sin(angle) / cos(CENTER_LAT * PI / 180),
        .altitude_m = 15.0,
        .speed_kmh = SPEED_MPS * 3.6,
        .course_deg = fmod(90 + angle * 180 / PI, 360),
        .year = utc.tm_year + 1900,
        .month = utc.tm_mon + 1,
        .day = utc.tm_mday,
        .hour = utc.tm_hour,
        .minute = utc.tm_min,
        .second = utc.tm_sec,
        .satellites_used = 12,
        .fix_quality = 8, // NMEA simulated fix, distinguishable in recorded data.
        .hdop = 0.9,
        .position_valid = true,
        .altitude_valid = true,
        .speed_valid = true,
        .course_valid = true,
        .datetime_valid = true,
    };
    return 0;
}
