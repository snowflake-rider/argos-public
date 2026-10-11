/**
 * @file osrm_client.c
 * @brief curl 자식 프로세스로 로컬 OSRM에 HTTP 요청을 보낸다.
 *
 * 자식 프로세스의 표준 출력을 파이프로 받아 호출자가 준 JSON 버퍼에 담는다.
 * 쉘 명령 문자열을 만들지 않고 인자 배열을 직접 넘긴다.
 * 응답이 너무 크거나 읽기에 실패하면 자식 프로세스를 종료하고 회수한다.
 *
 * @note 응답을 기다리는 동안 호출이 멈추므로 GPS 수집 반복문과 분리해서 사용한다.
 */
#define _GNU_SOURCE
#include "osrm_client.h"

#include <errno.h>
#include <fcntl.h>
#include <locale.h>
#include <math.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;

static osrm_status request_url(char *url, unsigned seconds,
                               char *json, size_t json_capacity, size_t *json_size);

/**
 * @brief 위도·경도가 유한한 수이고 지구 좌표 범위 안인지 검사한다.
 */
static int valid_position(double latitude, double longitude)
{
    return isfinite(latitude) && fabs(latitude) <= 90 &&
           isfinite(longitude) && fabs(longitude) <= 180;
}

/**
 * @brief curl의 표준 출력을 받을 파이프를 만들고 양 끝을 파일 번호 3 이상으로 옮긴다.
 * @note 표준 입력·출력·오류의 번호 0, 1, 2와 겹치면 자식의 출력 연결 과정에서
 * 잘못 닫힐 수 있다. O_CLOEXEC는 실행된 프로그램에 불필요한 핸들이 남는 것을 막는다.
 */
static int response_pipe(int descriptors[2])
{
    if (pipe2(descriptors, O_CLOEXEC) != 0)
        return -1;
    for (int i = 0; i < 2; ++i)
    {
        if (descriptors[i] < 3)
        {
            int replacement = fcntl(descriptors[i], F_DUPFD_CLOEXEC, 3);
            if (replacement == -1)
            {
                close(descriptors[0]);
                close(descriptors[1]);
                return -1;
            }
            close(descriptors[i]);
            descriptors[i] = replacement;
        }
    }
    return 0;
}

/**
 * @brief 좌표로 요청 URL을 만들고 curl 응답을 크기 제한 안에서 읽는다.
 *
 * 입력 검사 → 숫자 형식 고정 → 파이프 연결 → curl 실행 → 응답 읽기 → 자식 회수 순서다.
 * HTTP 오류의 응답 본문은 호출자가 원인을 확인할 수 있도록 남긴다.
 * 다른 오류에서는 결과 길이를 0으로 비운다.
 */
osrm_status osrm_request_route(const gps_data_point *current,
                               double destination_latitude_deg,
                               double destination_longitude_deg,
                               const osrm_options *options,
                               char *json, size_t json_capacity,
                               size_t *json_size)
{
    if (json_size) *json_size = 0;
    if (json && json_capacity) json[0] = '\0';
    osrm_options config = options ? *options : OSRM_OPTIONS_DEFAULT;
    if (!current || !current->position_valid ||
        !valid_position(current->latitude_deg, current->longitude_deg) ||
        !valid_position(destination_latitude_deg, destination_longitude_deg) ||
        !json || json_capacity < 2 || !json_size ||
        config.port == 0 || config.port > 65535 ||
        config.timeout_seconds == 0 || config.timeout_seconds > 120 ||
        config.snap_radius_m == 0 || config.snap_radius_m > 10000)
        return OSRM_INVALID_ARGUMENT;

    // OSRM 좌표 순서는 경도,위도다. 숫자의 소수점이 항상 점(.)이 되도록
    // 현재 스레드에서만 잠시 C 숫자 형식을 적용하고 원래 설정으로 복원한다.
    locale_t numeric = newlocale(LC_NUMERIC_MASK, "C", (locale_t)0);
    if (!numeric) return OSRM_IO_ERROR;
    locale_t previous = uselocale(numeric);
    if (!previous)
    {
        freelocale(numeric);
        return OSRM_IO_ERROR;
    }
    char url[512];
    int length = snprintf(url, sizeof url,
        "http://127.0.0.1:%u/route/v1/bike/%.8f,%.8f;%.8f,%.8f"
        "?overview=full&geometries=geojson&steps=true&alternatives=false"
        "&radiuses=%u;%u",
        config.port, current->longitude_deg, current->latitude_deg,
        destination_longitude_deg, destination_latitude_deg,
        config.snap_radius_m, config.snap_radius_m);
    uselocale(previous);
    freelocale(numeric);
    if (length < 0 || (size_t)length >= sizeof url) return OSRM_INVALID_ARGUMENT;
    return request_url(url, config.timeout_seconds, json, json_capacity, json_size);
}

osrm_status osrm_request_match(const osrm_trace_point *points, size_t count,
                               const osrm_options *options,
                               char *json, size_t capacity, size_t *size)
{
    if (size) *size = 0;
    if (json && capacity) json[0] = '\0';
    osrm_options config = options ? *options : OSRM_OPTIONS_DEFAULT;
    if (!points || count < 2 || count > 100 || !json || capacity < 2 || !size ||
        !config.port || config.port > 65535 || !config.timeout_seconds ||
        config.timeout_seconds > 120 || !config.snap_radius_m || config.snap_radius_m > 10000)
        return OSRM_INVALID_ARGUMENT;
    for (size_t i = 0; i < count; ++i)
        if (!valid_position(points[i].latitude, points[i].longitude) ||
            points[i].timestamp_seconds <= 0 ||
            (i && points[i].timestamp_seconds <= points[i-1].timestamp_seconds))
            return OSRM_INVALID_ARGUMENT;
    locale_t numeric = newlocale(LC_NUMERIC_MASK, "C", (locale_t)0);
    if (!numeric) return OSRM_IO_ERROR;
    locale_t previous = uselocale(numeric);
    if (!previous) { freelocale(numeric); return OSRM_IO_ERROR; }
    /* Each point needs less than 100 bytes including its timestamp and radius. */
    char url[11000];
    size_t used = (size_t)snprintf(url, sizeof url, "http://127.0.0.1:%u/match/v1/bike/", config.port);
    for (size_t i = 0; i < count; ++i)
        used += (size_t)snprintf(url + used, sizeof url - used, "%s%.8f,%.8f",
                                i ? ";" : "", points[i].longitude, points[i].latitude);
    used += (size_t)snprintf(url + used, sizeof url - used,
        "?overview=full&geometries=geojson&steps=true&tidy=false&gaps=ignore&timestamps=");
    for (size_t i = 0; i < count; ++i)
        used += (size_t)snprintf(url + used, sizeof url - used, "%s%lld",
                                i ? ";" : "", (long long)points[i].timestamp_seconds);
    used += (size_t)snprintf(url + used, sizeof url - used, "&radiuses=");
    for (size_t i = 0; i < count; ++i)
        used += (size_t)snprintf(url + used, sizeof url - used, "%s%u", i ? ";" : "", config.snap_radius_m);
    uselocale(previous);
    freelocale(numeric);
    if (used >= sizeof url) return OSRM_INVALID_ARGUMENT;
    return request_url(url, config.timeout_seconds, json, capacity, size);
}

static osrm_status request_url(char *url, unsigned seconds,
                               char *json, size_t json_capacity, size_t *json_size)
{
    char timeout[16];
    snprintf(timeout, sizeof timeout, "%u", seconds);

    int descriptors[2];
    if (response_pipe(descriptors) != 0) return OSRM_IO_ERROR;
    posix_spawn_file_actions_t actions;
    int error = posix_spawn_file_actions_init(&actions);
    if (error)
    {
        close(descriptors[0]);
        close(descriptors[1]);
        return OSRM_IO_ERROR;
    }
    error = posix_spawn_file_actions_adddup2(&actions, descriptors[1], STDOUT_FILENO);
    if (!error) error = posix_spawn_file_actions_addclose(&actions, descriptors[0]);
    if (!error) error = posix_spawn_file_actions_addclose(&actions, descriptors[1]);
    if (!error) error = posix_spawn_file_actions_addopen(&actions, STDIN_FILENO, "/dev/null", O_RDONLY, 0);

    // 첫 인자 --disable로 사용자 curl 설정을 무시하고 프록시도 건너뛴다.
    // 쉘을 거치지 않는 인자 배열이며 리다이렉트도 허용하지 않는다.
    char *argv[] = {"curl", "--disable", "--silent", "--fail-with-body",
                    "--globoff", "--noproxy", "*", "--proto", "=http",
                    "--location", "--max-redirs", "0",
                    "--connect-timeout", timeout, "--max-time", timeout,
                    "--url", url, NULL};
    pid_t child = -1;
    if (!error) error = posix_spawnp(&child, "curl", &actions, NULL, argv, environ);
    posix_spawn_file_actions_destroy(&actions);
    close(descriptors[1]);
    if (error)
    {
        close(descriptors[0]);
        return OSRM_IO_ERROR;
    }

    size_t used = 0;
    osrm_status result = OSRM_OK;
    for (;;)
    {
        // 꽉 찼을 때 한 바이트를 더 읽어 정확히 맞는 응답과 넘치는 응답을 구분한다.
        char extra;
        size_t remaining = json_capacity - 1 - used;
        ssize_t count = read(descriptors[0], remaining ? json + used : &extra,
                             remaining ? (remaining < 8192 ? remaining : 8192) : 1);
        if (count < 0 && errno == EINTR) continue;
        if (count < 0) { result = OSRM_IO_ERROR; break; }
        if (count == 0) break;
        if (!remaining) { result = OSRM_RESPONSE_TOO_LARGE; break; }
        used += (size_t)count;
    }
    close(descriptors[0]);
    // 버퍼 부족 등으로 중단했어도 자식을 종료하고 waitpid로 종료 상태를 회수한다.
    if (result != OSRM_OK) kill(child, SIGKILL);
    int status;
    pid_t waited;
    do { waited = waitpid(child, &status, 0); } while (waited == -1 && errno == EINTR);
    if (result == OSRM_OK)
    {
        if (waited == -1 || !WIFEXITED(status)) result = OSRM_IO_ERROR;
        else if (WEXITSTATUS(status) == 28) result = OSRM_TIMEOUT;
        else if (WEXITSTATUS(status) == 22) result = OSRM_HTTP_ERROR;
        else if (WEXITSTATUS(status) != 0 || !used) result = OSRM_IO_ERROR;
    }
    if (result != OSRM_OK && result != OSRM_HTTP_ERROR) used = 0;
    json[used] = '\0';
    *json_size = used;
    return result;
}

/**
 * @brief 상태 코드를 로그에 사용할 고정 문자열로 바꾼다.
 * @note 반환된 문자열은 정적 데이터이므로 수정하거나 free하지 않는다.
 */
const char *osrm_status_message(osrm_status status)
{
    switch (status)
    {
    case OSRM_OK: return "OSRM response received; check the JSON code and routes";
    case OSRM_INVALID_ARGUMENT: return "Invalid GPS position, destination, options, or output buffer";
    case OSRM_IO_ERROR: return "Could not run curl or complete the OSRM request";
    case OSRM_HTTP_ERROR: return "OSRM returned an HTTP error; see the JSON response";
    case OSRM_TIMEOUT: return "OSRM request timed out";
    case OSRM_RESPONSE_TOO_LARGE: return "OSRM response exceeds the output buffer";
    default: return "Unknown OSRM client status";
    }
}
