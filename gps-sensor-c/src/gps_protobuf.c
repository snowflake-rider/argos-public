#define _POSIX_C_SOURCE 200809L
#include "gps_protobuf.h"
#include <pb_decode.h>
#include <pb_encode.h>
#include <math.h>
#include <string.h>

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
    pb_ostream_t stream = pb_ostream_from_buffer(buffer, capacity);
    if (!pb_encode(&stream, argos_GpsBatch_fields, &batch))
        return -1;
    *written = stream.bytes_written;
    return 0;
}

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

