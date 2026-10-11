/**
 * @file sim.c
 * @brief 약 1초 간격으로 가상의 GPS 측정값을 만들거나 시험 파일을 재생한다.
 *
 * 기본 경로는 잠실 부근의 반지름 250m 원이며 속도는 5m/s(18km/h)다.
 * 파일 입력은 모든 행을 먼저 검사해 메모리에 올리고 한 행씩 반환한다.
 *
 * @par 서로 다른 두 시계
 * CLOCK_MONOTONIC은 대기 간격과 경과 시간을 재는 데 쓴다.
 * CLOCK_REALTIME은 생성한 점에 현재 UTC 날짜를 붙이는 데 쓴다.
 * 파일 재생에서는 파일에 있던 날짜와 값을 유지한다.
 */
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

/**
 * @brief 시험 파일을 위해 할당한 메모리를 반환하고 재생 위치를 초기화한다.
 */
void close_sim(void)
{
    free(fixture);
    fixture = NULL;
    fixture_count = fixture_index = 0;
    initialized = false;
}

/**
 * @brief JSON 객체 한 개의 이름·자료형·범위를 검사해 측정값으로 옮긴다.
 *
 * 정해진 9개 키가 모두 있어야 하고, 모르는 키나 같은 키의 중복은 거부한다.
 * null은 선택 값의 부재로 처리한다. 위도와 경도는 함께 있거나 함께 없어야 한다.
 * @param[out] timestamp 행 순서 검사에 사용할 원래 Unix 밀리초.
 * @retval 0 올바른 행이다.
 * @retval -1 필드, 값 또는 시각이 올바르지 않다.
 */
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

/**
 * @brief 크기가 제한된 시험 파일을 읽어 모든 행을 미리 검증한다.
 *
 * 파일 크기는 1MiB 미만, 행 수는 1~3600개로 제한한다.
 * 각 행의 time_ms는 이전 행보다 커야 한다. 하나라도 실패하면 읽어 둔 점도 해제한다.
 * @note fixture는 같은 입력으로 시험을 반복하기 위해 준비한 데이터라는 뜻이다.
 */
static int load_fixture(const char *path)
{
    // 파싱용 글자 배열과 보관할 측정값 수에 모두 상한을 둔다.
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

/**
 * @brief 이전 상태를 정리하고 첫 출력 시점을 현재부터 1초 뒤로 정한다.
 */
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

/**
 * @brief 예정된 시각까지 기다린 뒤 파일의 다음 점 또는 원 위의 점을 반환한다.
 * @note 처리 지연으로 놓친 출력 시점은 건너뛴다. 밀린 점을 한꺼번에 생성하지 않는다.
 */
int read_sim(gps_data_point *point)
{
    if (!point || !initialized)
    {
        errno = EINVAL;
        return -1;
    }
    if (fixture && fixture_index == fixture_count) return 1;
    // 매번 1초를 더 기다리는 대신 미리 정한 시각까지 기다려 처리 시간 누적을 줄인다.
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
    // 처리가 늦어졌으면 지난 출력 시점은 건너뛰고 다음 시점을 1초 뒤로 잡는다.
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
    // 이동 거리 = 시간 × 속도, 원의 각도(라디안) = 이동 거리 ÷ 반지름이다.
    double angle = fmod(elapsed * SPEED_MPS / ROUTE_RADIUS_M, 2 * PI);
    double radius_deg = ROUTE_RADIUS_M / EARTH_RADIUS_M * 180 / PI;
    // 경도 1도의 길이는 위도에 따라 달라지므로 cos(중심 위도)로 보정한다.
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
        .fix_quality = 8, // NMEA의 가상 측정 코드. 저장 후에도 실제 측정과 구분할 수 있다.
        .hdop = 0.9,
        .position_valid = true,
        .altitude_valid = true,
        .speed_valid = true,
        .course_valid = true,
        .datetime_valid = true,
    };
    return 0;
}
