/**
 * @file gps_protobuf.c
 * @brief GPS 데이터를 검증하고 nanopb로 인코딩하거나 디코딩한다.
 *
 * 인코딩은 구조체를 바이트로 바꾸는 일이고, 디코딩은 그 반대다.
 * 양쪽 모두 세션 이름, 날짜, 수치 범위를 확인해서 잘못된 값을 거른다.
 * 디코딩은 임시 구조체에서 끝까지 검증한 뒤에만 호출자의 결과를 바꾼다.
 */
#define _POSIX_C_SOURCE 200809L
#include "gps_protobuf.h"
#include <pb_decode.h>
#include <pb_encode.h>
#include <math.h>
#include <string.h>

/**
 * @brief 세션 이름의 길이와 허용 문자를 확인한다.
 * @note 최대 37바이트까지만 살펴보며, UUID 형식 자체를 강제하지는 않는다.
 */
static bool session_valid(const char *session)
{
    if (session == NULL)
        return false;
    size_t length = strnlen(session, 37);
    if (length == 0 || length > 36)
        return false;
    for (size_t i = 0; i < length; ++i)
    {
        unsigned char c = (unsigned char)session[i];
        if (!(c >= 'a' && c <= 'z') && !(c >= 'A' && c <= 'Z') &&
            !(c >= '0' && c <= '9') && c != '-')
            return false;
    }
    return true;
}

/**
 * @brief 날짜와 시각의 범위를 검사하고 윤년의 2월 29일을 허용한다.
 * @note 초는 0 이상 60 미만이다. 이 형식의 검증에서는 윤초 60을 허용하지 않는다.
 */
static bool datetime_valid(const argos_GpsDateTime *t)
{
    static const int days[] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    if (t->year < 1970 || t->year > 9999 || t->month < 1 || t->month > 12 ||
        t->hour < 0 || t->hour > 23 || t->minute < 0 || t->minute > 59 ||
        !isfinite(t->second) || t->second < 0 || t->second >= 60)
        return false;
    int max_day = days[t->month - 1];
    if (t->month == 2 && t->year % 4 == 0 && (t->year % 100 != 0 || t->year % 400 == 0))
        ++max_day;
    return t->day >= 1 && t->day <= max_day;
}

/**
 * @brief 존재한다고 표시한 항목의 수치 범위를 검사한다.
 * @note has_*가 false인 칸은 사용하지 않는다. 위성 수와 품질 코드는 항상 검사한다.
 */
static bool point_valid(const argos_GpsPoint *p)
{
    if (p->has_position &&
        (!isfinite(p->position.latitude_deg) || !isfinite(p->position.longitude_deg) ||
         p->position.latitude_deg < -90 || p->position.latitude_deg > 90 ||
         p->position.longitude_deg < -180 || p->position.longitude_deg > 180))
        return false;
    return (!p->has_altitude_m || isfinite(p->altitude_m)) &&
           (!p->has_speed_kmh || (isfinite(p->speed_kmh) && p->speed_kmh >= 0)) &&
           (!p->has_course_deg || (isfinite(p->course_deg) && p->course_deg >= 0 && p->course_deg < 360)) &&
           (!p->has_datetime_utc || datetime_valid(&p->datetime_utc)) &&
           p->satellites_used >= 0 && p->fix_quality >= 0 &&
           (!p->has_hdop || (isfinite(p->hdop) && p->hdop > 0));
}

/**
 * @brief 수집용 구조체를 전송용 구조체로 옮긴 뒤 nanopb 인코더를 실행한다.
 * @note written을 먼저 0으로 만들어 실패한 바이트를 성공한 결과로 오해하지 않게 한다.
 * 배열은 고정 크기이며 실제로 인코딩할 개수는 points_count에 넣는다.
 */
int encode_gps_protobuf(const char *session_id, int user_id,
                        const gps_data_point *points, size_t count,
                        uint8_t *buffer, size_t capacity, size_t *written)
{
    if (written == NULL)
        return -1;
    *written = 0;
    if (!session_valid(session_id) || user_id < 0 || buffer == NULL ||
        count > GPS_PROTOBUF_MAX_POINTS || (count > 0 && points == NULL))
        return -1;

    argos_GpsBatch batch = argos_GpsBatch_init_zero;
    batch.schema_version = GPS_PROTOBUF_SCHEMA_VERSION;
    strcpy(batch.session_id, session_id);
    batch.user_id = user_id;
    batch.points_count = (pb_size_t)count;
    for (size_t i = 0; i < count; ++i)
    {
        const gps_data_point *source = &points[i];
        argos_GpsPoint *p = &batch.points[i];
        p->has_position = source->position_valid;
        if (p->has_position)
            p->position = (argos_GpsPosition){source->latitude_deg, source->longitude_deg};
        p->has_altitude_m = source->altitude_valid;
        if (p->has_altitude_m)
            p->altitude_m = source->altitude_m;
        p->has_speed_kmh = source->speed_valid;
        if (p->has_speed_kmh)
            p->speed_kmh = source->speed_kmh;
        p->has_course_deg = source->course_valid;
        if (p->has_course_deg)
            p->course_deg = source->course_deg;
        p->has_datetime_utc = source->datetime_valid;
        if (p->has_datetime_utc)
            p->datetime_utc = (argos_GpsDateTime){source->year, source->month, source->day,
                                                 source->hour, source->minute, source->second};
        p->satellites_used = source->satellites_used;
        p->fix_quality = source->fix_quality;
        p->has_hdop = source->hdop != 0;
        if (p->has_hdop)
            p->hdop = source->hdop;
        if (!point_valid(p))
            return -1;
    }
    // nanopb 출력 스트림은 이 메모리 범위 안에서만 쓴다. 파일 스트림이 아니다.
    pb_ostream_t stream = pb_ostream_from_buffer(buffer, capacity);
    if (!pb_encode(&stream, argos_GpsBatch_fields, &batch))
        return -1;
    *written = stream.bytes_written;
    return 0;
}

/**
 * @brief 임시 구조체에 디코딩하고 모든 점을 검증한 뒤 결과를 공개한다.
 * @note 바이트 형식이 맞아도 위도 범위 같은 의미상의 조건은 틀릴 수 있어 따로 검사한다.
 */
int decode_gps_protobuf(const uint8_t *buffer, size_t length, argos_GpsBatch *batch)
{
    if (buffer == NULL || batch == NULL || length == 0)
        return -1;
    argos_GpsBatch decoded = argos_GpsBatch_init_zero;
    pb_istream_t stream = pb_istream_from_buffer(buffer, length);
    if (!pb_decode(&stream, argos_GpsBatch_fields, &decoded) ||
        decoded.schema_version != GPS_PROTOBUF_SCHEMA_VERSION ||
        !session_valid(decoded.session_id) || decoded.user_id < 0)
        return -1;
    for (size_t i = 0; i < decoded.points_count; ++i)
        if (!point_valid(&decoded.points[i]))
            return -1;
    *batch = decoded;
    return 0;
}

