/**
 * @file gpsd_reader.c
 * @brief GPSD 보고서를 공통 측정값으로 바꾸고 최근 값의 유효 기간을 관리한다.
 *
 * TPV는 위치·시각·속도 보고서, SKY는 위성 정보 보고서다.
 * 두 보고서는 따로 도착하므로 위치, 위성 수, HDOP의 수신 시각도 따로 기억한다.
 * 약 1초 동안 보고서를 모은 뒤 한 점을 돌려주고, 3초 이상 지난 값은 버린다.
 *
 * @par 연결이 끊겼을 때
 * 최근 값을 비우고 2초 간격으로 재접속을 시도한다.
 * 측정값이 없으면 유효 표시가 false인 점을 돌려주므로, 호출자는 오래된
 * 위치를 현재 위치로 오해하지 않고 계속 실행할 수 있다.
 */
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

// libgps가 관리하는 연결 상태. 측정값을 비울 때 이 구조체 전체를 초기화하면 안 된다.
static struct gps_data_t session;
static bool connected;
static char server_port[6], device_path[GPS_PATH_MAX];
static gps_data_point latest;
static double tpv_received = -1, sky_received, dop_received, retry_at;
static int sky_used;
static double sky_hdop;

/**
 * @brief 시스템 날짜 변경에 영향을 받지 않는 경과 시간용 시계를 초로 읽는다.
 * @note 수신 데이터의 나이와 재접속 시점을 비교하는 용도다. UTC 날짜로 저장하지 않는다.
 */
static double monotonic_seconds(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return now.tv_sec + now.tv_nsec / 1e9;
}

/**
 * @brief 재연결할 때 위치와 위성 정보를 비운다. 마지막 TPV 수신 시각은 보존한다.
 */
static void reset_measurements(void) {
    memset(&latest, 0, sizeof latest);
    sky_received = dop_received = -1;
    sky_used = 0;
    sky_hdop = 0;
}

/**
 * @brief GPSD 상태를 저장 형식에서 쓰는 NMEA 호환 품질 코드로 옮긴다.
 * @note 두 코드 체계의 숫자는 같지 않다. 정확히 대응하지 않는 상태는 0으로 둔다.
 */
static int nmea_quality(int status) {
    switch (status) {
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
        return 0; /* 미상·혼합·시각 전용 상태는 정확히 대응하는 코드가 없다. */
    }
}

/**
 * @brief 이번 보고서에 포함되었고 범위도 올바른 값만 측정값에 복사한다.
 *
 * 먼저 위치가 유효한지 확인한 뒤 고도·속도·방향·시각을 각각 검사한다.
 * isfinite는 NaN(숫자가 아님)과 무한대를 걸러낸다.
 * 속도는 GPSD의 m/s를 프로젝트에서 쓰는 km/h로 바꾸기 위해 3.6을 곱한다.
 */
void gpsd_point_from_report(const struct gps_data_t *report, gps_data_point *point) {
    memset(point, 0, sizeof *point);
    const struct gps_fix_t *fix = &report->fix;
    bool valid = (report->set & MODE_SET) && (report->set & LATLON_SET) &&
                 (fix->mode == MODE_2D || fix->mode == MODE_3D) && isfinite(fix->latitude) &&
                 fabs(fix->latitude) <= 90 && isfinite(fix->longitude) &&
                 fabs(fix->longitude) <= 180;
    if (!valid)
        return;
    point->position_valid = true;
    point->latitude_deg = fix->latitude;
    point->longitude_deg = fix->longitude;
    point->fix_quality = (report->set & STATUS_SET) ? nmea_quality(fix->status) : 0;
    if ((report->set & ALTITUDE_SET) && fix->mode == MODE_3D && isfinite(fix->altMSL)) {
        point->altitude_valid = true;
        point->altitude_m = fix->altMSL;
    }
    if ((report->set & SPEED_SET) && isfinite(fix->speed) && fix->speed >= 0 &&
        isfinite(fix->speed * 3.6)) {
        point->speed_valid = true;
        point->speed_kmh = fix->speed * 3.6;
    }
    if ((report->set & TRACK_SET) && isfinite(fix->track) && fix->track >= 0 && fix->track < 360) {
        point->course_valid = true;
        point->course_deg = fix->track;
    }
    if ((report->set & TIME_SET) && fix->time.tv_sec > 0 && fix->time.tv_nsec >= 0 &&
        fix->time.tv_nsec < 1000000000) {
        struct tm utc;
        if (gmtime_r(&fix->time.tv_sec, &utc)) {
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

/**
 * @brief 다음 gps_read 전에 공개 측정 필드만 비워 이전 보고서와 섞이지 않게 한다.
 * @note session 전체를 지우면 libgps가 관리하는 연결과 수신 버퍼도 망가진다.
 */
static void clear_report(void) {
    session.set = 0;
    gps_clear_fix(&session.fix);
    memset(&session.dev, 0, sizeof session.dev);
    session.dop.hdop = NAN;
    session.satellites_used = 0;
}

/**
 * @brief 선택한 장치의 보고서만 골라 위치·위성 수·HDOP 캐시를 갱신한다.
 * @note 캐시는 다음 출력 시점까지 기억해 두는 최근 값이다.
 * 보고서에 실제 포함된 항목의 수신 시각만 갱신하고, 장치 비활성 보고는 값을 비운다.
 */
static void consume_report(double now) {
    if (!(session.set & PACKET_SET) || strcmp(session.dev.path, device_path) != 0)
        return;
    if (session.set & MODE_SET) {
        gpsd_point_from_report(&session, &latest);
        latest.receiver_reporting = true;
        tpv_received = now;
    }
    if (session.set & SATELLITE_SET) {
        sky_used = session.satellites_used;
        sky_received = now;
    }
    if (session.set & DOP_SET) {
        sky_hdop = session.dop.hdop;
        dop_received = now;
    }
    if ((session.set & DEVICE_SET) && session.dev.activated.tv_sec == 0)
        reset_measurements();
}

/**
 * @brief 연결을 닫고 이전 위치가 계속 출력되지 않도록 측정값을 지운다.
 */
static void disconnect_gpsd(void) {
    if (connected)
        gps_close(&session);
    connected = false;
    reset_measurements();
}

/**
 * @brief 구독 중지를 요청한 다음 연결과 캐시를 정리한다.
 */
void close_gpsd_reader(void) {
    if (connected)
        (void)gps_stream(&session, WATCH_DISABLE, NULL);
    disconnect_gpsd();
    tpv_received = -1;
}

/**
 * @brief 설정 문자열의 길이를 확인하고 내부 배열에 복사한다.
 * @note 여기서 연결 성공을 확인하는 것은 아니다. 첫 read_gpsd가 접속을 시도한다.
 */
int prepare_gpsd_reader(const char *port, const char *device) {
    if (!port || !*port || !device || strlen(port) >= sizeof server_port || !*device ||
        strlen(device) >= sizeof device_path)
        return -1;
    close_gpsd_reader();
    strcpy(server_port, port);
    strcpy(device_path, device);
    retry_at = 0;
    return 0;
}

/**
 * @brief 한 출력 주기 동안 재접속과 수신을 처리한 뒤 신선한 값만 반환한다.
 *
 * 반복문은 대기를 최대 100ms씩 나눠 수행한다. 연결이 끊겨도 출력 주기는 유지하며,
 * 반환 직전에 각 항목의 나이를 검사해 3초 이상 지난 값은 내보내지 않는다.
 */
int read_gpsd(gps_data_point *point) {
    if (!point)
        return -1;
    double deadline = monotonic_seconds() + 1;
    while (monotonic_seconds() < deadline) {
        double now = monotonic_seconds();
        if (!connected && now >= retry_at) {
            retry_at = now + 2;
            if (gps_open("127.0.0.1", server_port, &session) == 0) {
                connected = true;
                int socket_flags = fcntl(session.gps_fd, F_GETFL);
                if (socket_flags < 0)
                    disconnect_gpsd();
                else if (gps_stream(&session, WATCH_ENABLE | WATCH_JSON | WATCH_DEVICE,
                                    device_path) != 0)
                    disconnect_gpsd();
                else if (fcntl(session.gps_fd, F_SETFL, socket_flags | O_NONBLOCK) == -1)
                    disconnect_gpsd();
                else
                    fprintf(stderr, "GPSD connected: localhost:%s (%s)\n", server_port,
                            device_path);
            }
        }
        int wait_ms = (int)((deadline - monotonic_seconds()) * 1000);
        if (wait_ms <= 0)
            break;
        if (wait_ms > 100)
            wait_ms = 100;
        if (!connected) {
            if (poll(NULL, 0, wait_ms) < 0 && errno != EINTR)
                return -1;
            continue;
        }
        // 이 짧은 대기는 출력 주기를 위한 것이다. 잠시 보고서가 없다고 연결 실패로
        // 판단하지 않는다. 연결은 유지하고 오래된 측정값만 반환 단계에서 제외한다.
        if (!gps_waiting(&session, wait_ms * 1000))
            continue;
        clear_report();
        int count = gps_read(&session, NULL, 0);
        if (count < 0) {
            fprintf(stderr, "GPSD disconnected; retrying\n");
            disconnect_gpsd();
            retry_at = monotonic_seconds() + 2;
        } else if (count == 0) {
            // 메시지 일부만 도착했을 수도 있다. 다음 조각을 잠시 기다려
            // 미완성 메시지 때문에 계속 빈 읽기만 반복하는 것을 막는다.
            struct pollfd fd = {.fd = session.gps_fd, .events = POLLIN};
            if (poll(&fd, 1, wait_ms) < 0 && errno != EINTR)
                return -1;
        } else
            consume_report(monotonic_seconds());
    }
    double now = monotonic_seconds();
    memset(point, 0, sizeof *point);
    if (tpv_received < 0)
        return 0;
    if (connected && latest.receiver_reporting && now - tpv_received < FRESH_SECONDS) {
        *point = latest;
        // 위치가 신선해도 SKY 정보는 별도로 오래됐을 수 있어 각각 나이를 검사한다.
        if (sky_received >= 0 && now - sky_received < FRESH_SECONDS)
            point->satellites_used = sky_used >= 0 ? sky_used : 0;
        if (dop_received >= 0 && now - dop_received < FRESH_SECONDS)
            point->hdop = isfinite(sky_hdop) && sky_hdop > 0 ? sky_hdop : 0;
    }
    point->receiver_age_valid = true;
    point->receiver_age_ms = (int64_t)((now - tpv_received) * 1000);
    return 0;
}
