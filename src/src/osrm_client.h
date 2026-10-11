/**
 * @file osrm_client.h
 * @brief 로컬 OSRM 서버에 경로를 요청하고 JSON 응답을 받는다.
 *
 * OSRM은 도로 지도에서 경로를 계산하는 별도 프로그램이다.
 * 이 모듈은 현재 위치와 목적지를 보내고 응답을 받아 주며,
 * 지도 화면 표시나 경로 이탈 판단은 호출자가 맡는다.
 */
#pragma once

#include "gps_data.h"
#include <stddef.h>
#include <stdint.h>

/**
 * @brief 로컬 경로 서버에 접속할 때 적용할 제한이다.
 * @note 포트는 1~65535, 제한 시간은 1~120초, 도로 탐색 반경은 1~10000m여야 한다.
 */
typedef struct
{
    unsigned port;           // 로컬 OSRM 포트. 기본값은 5000.
    unsigned timeout_seconds; // 연결과 전체 요청에 적용하는 제한 시간(초).
    unsigned snap_radius_m;  // 출발·도착점을 도로에 맞출 때 허용하는 최대 거리(m).
} osrm_options;

#define OSRM_OPTIONS_DEFAULT ((osrm_options){5000, 10, 500})

/**
 * @brief HTTP 상태 숫자와 별개로, 이 클라이언트가 구분하는 요청 결과다.
 */
typedef enum
{
    OSRM_OK = 0,
    OSRM_INVALID_ARGUMENT,
    OSRM_IO_ERROR,
    OSRM_HTTP_ERROR,
    OSRM_TIMEOUT,
    OSRM_RESPONSE_TOO_LARGE
} osrm_status;

/**
 * @brief 유효한 현재 위치에서 목적지까지의 자전거 경로를 요청한다.
 * @param[in] current 위치가 유효한 GPS 측정값.
 * @param[in] destination_latitude_deg 목적지 위도(도).
 * @param[in] destination_longitude_deg 목적지 경도(도).
 * @param[in] options NULL이면 OSRM_OPTIONS_DEFAULT를 사용한다.
 * @param[out] json 응답 문자열을 담을 배열. 입력 메모리와 겹치면 안 된다.
 * @param[in] json_capacity 문자열 끝 NUL을 포함한 배열 크기. 최소 2바이트.
 * @param[out] json_size NUL을 제외한 응답 바이트 수.
 * @return 요청 상태. OSRM_HTTP_ERROR일 때도 오류 응답 본문을 보존한다.
 *
 * @note OSRM_OK는 HTTP 요청 성공이다. JSON의 code가 "Ok"인지와 routes를
 * 확인한 뒤 기존 경로를 교체해야 한다. 응답에는 GeoJSON 좌표, 거리(m),
 * 소요 시간(초), 회전 안내가 들어 있다. 이 함수가 JSON을 해석하지는 않는다.
 *
 * @par 실행 조건
 * 127.0.0.1에만 요청하며 OSRM 서버에는 자전거용 지도가 준비되어 있어야 한다.
 * PATH에서 curl 7.76 이상을 찾을 수 있어야 한다. 쉘과 임시 파일은 사용하지 않는다.
 * 응답을 기다리는 함수이므로 GPS 수집 반복문 밖에서 호출한다.
 * 재탐색 시점, GPS 값의 신선도, 경로 이탈과 재요청 간격은 호출자가 판단한다.
 */
osrm_status osrm_request_route(const gps_data_point *current,
                               double destination_latitude_deg,
                               double destination_longitude_deg,
                               const osrm_options *options,
                               char *json, size_t json_capacity,
                               size_t *json_size);

typedef struct {
    double latitude, longitude;
    int64_t timestamp_seconds;
} osrm_trace_point;

/* At most 100 ordered observations. Radius is GPS standard deviation here,
 * not a hard snap limit. Callers must validate confidence and snap distances.
 * gaps=ignore only disables OSRM's time split; callers must bound gaps first. */
osrm_status osrm_request_match(const osrm_trace_point *points, size_t count,
                               const osrm_options *options,
                               char *json, size_t capacity, size_t *size);

/**
 * @brief 요청 결과를 설명하는 고정 문자열을 반환한다.
 * @note 모르는 코드에도 설명을 반환한다. 반환값은 수정하거나 해제하지 않는다.
 */
const char *osrm_status_message(osrm_status status);
