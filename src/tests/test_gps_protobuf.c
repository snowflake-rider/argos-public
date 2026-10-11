#define _POSIX_C_SOURCE 200809L
#include "gps_protobuf.h"
#include "gps_stream.h"
#include <pb_encode.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CHECK(expr) do { if (!(expr)) { \
    fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #expr); \
    exit(EXIT_FAILURE); \
} } while (0)

static const char session[] = "01234567-89ab-4cde-8fab-0123456789ab";

typedef struct
{
    uint8_t data[GPS_PROTOBUF_MAX_SIZE];
    size_t length;
    size_t calls;
    bool fail;
} captured_message;

static int capture_message(void *context, const uint8_t *data, size_t length)
{
    captured_message *message = context;
    CHECK(length <= sizeof message->data);
    memcpy(message->data, data, length);
    message->length = length;
    ++message->calls;
    return message->fail ? -1 : 0;
}

static gps_data_point sample(void)
{
    return (gps_data_point){
        .latitude_deg=37.5, .longitude_deg=127, .altitude_m=15.5,
        .speed_kmh=12.25, .course_deg=90, .year=2024, .month=2, .day=29,
        .hour=12, .minute=34, .second=56.125,
        .satellites_used=8, .fix_quality=1, .hdop=0.9,
        .position_valid=true, .altitude_valid=true, .speed_valid=true,
        .course_valid=true, .datetime_valid=true
    };
}

int main(int argc, char *argv[])
{
    uint8_t buffer[GPS_PROTOBUF_MAX_SIZE + 3];
    size_t length = 99;
    gps_data_point point = sample();
    argos_GpsBatch decoded = argos_GpsBatch_init_zero;
    CHECK(encode_gps_protobuf(session, 7, &point, 1, buffer, sizeof buffer, &length) == 0);
    CHECK(length > 0 && length <= GPS_PROTOBUF_MAX_SIZE);
    CHECK(decode_gps_protobuf(buffer, length, &decoded) == 0);
    CHECK(decoded.schema_version == 1 && decoded.user_id == 7);
    CHECK(strcmp(decoded.session_id, session) == 0 && decoded.points_count == 1);
    argos_GpsPoint *p = &decoded.points[0];
    CHECK(p->has_position && p->position.latitude_deg == 37.5 && p->position.longitude_deg == 127);
    CHECK(p->has_altitude_m && p->altitude_m == 15.5);
    CHECK(p->has_speed_kmh && p->speed_kmh == 12.25);
    CHECK(p->has_course_deg && p->course_deg == 90);
    CHECK(p->has_datetime_utc && p->datetime_utc.year == 2024 &&
          p->datetime_utc.month == 2 && p->datetime_utc.day == 29 &&
          p->datetime_utc.hour == 12 && p->datetime_utc.minute == 34 &&
          p->datetime_utc.second == 56.125);
    CHECK(p->satellites_used == 8 && p->fix_quality == 1 && p->has_hdop && p->hdop == 0.9);

    // Unknown field 100, varint 1: forward-compatible additions are ignored.
    buffer[length] = 0xa0;
    buffer[length + 1] = 0x06;
    buffer[length + 2] = 0x01;
    CHECK(decode_gps_protobuf(buffer, length + 3, &decoded) == 0);
    CHECK(decode_gps_protobuf(buffer, length - 1, &decoded) == -1);
    CHECK(decoded.points_count == 1 && decoded.points[0].position.latitude_deg == 37.5);
    CHECK(decode_gps_protobuf(buffer, 0, &decoded) == -1);
    CHECK(decode_gps_protobuf(NULL, length, &decoded) == -1);
    CHECK(decode_gps_protobuf(buffer, length, NULL) == -1);
    const uint8_t missing_required[] = {0x08, 0x01};
    CHECK(decode_gps_protobuf(missing_required, sizeof missing_required, &decoded) == -1);

    decoded.schema_version = 2;
    pb_ostream_t stream = pb_ostream_from_buffer(buffer, sizeof buffer);
    CHECK(pb_encode(&stream, argos_GpsBatch_fields, &decoded));
    CHECK(decode_gps_protobuf(buffer, stream.bytes_written, &decoded) == -1);
    decoded.schema_version = 1;
    decoded.points[0].position.latitude_deg = 91;
    stream = pb_ostream_from_buffer(buffer, sizeof buffer);
    CHECK(pb_encode(&stream, argos_GpsBatch_fields, &decoded));
    CHECK(decode_gps_protobuf(buffer, stream.bytes_written, &decoded) == -1);

    gps_data_point batch[GPS_PROTOBUF_MAX_POINTS];
    for (size_t i = 0; i < GPS_PROTOBUF_MAX_POINTS; ++i)
        batch[i] = sample();
    CHECK(encode_gps_protobuf(session, 7, batch, GPS_PROTOBUF_MAX_POINTS,
                              buffer, sizeof buffer, &length) == 0);
    CHECK(decode_gps_protobuf(buffer, length, &decoded) == 0);
    CHECK(decoded.points_count == GPS_PROTOBUF_MAX_POINTS);
    CHECK(encode_gps_protobuf(session, 7, batch, GPS_PROTOBUF_MAX_POINTS + 1,
                              buffer, sizeof buffer, &length) == -1 && length == 0);

    CHECK(encode_gps_protobuf(session, 7, NULL, 0, buffer, sizeof buffer, &length) == 0);
    CHECK(decode_gps_protobuf(buffer, length, &decoded) == 0 && decoded.points_count == 0);
    CHECK(encode_gps_protobuf(NULL, 7, &point, 1, buffer, sizeof buffer, &length) == -1);
    CHECK(encode_gps_protobuf("", 7, &point, 1, buffer, sizeof buffer, &length) == -1);
    CHECK(encode_gps_protobuf("bad/session", 7, &point, 1, buffer, sizeof buffer, &length) == -1);
    CHECK(encode_gps_protobuf("01234567-89ab-4cde-8fab-0123456789abX", 7, &point, 1,
                              buffer, sizeof buffer, &length) == -1);
    CHECK(encode_gps_protobuf(session, -1, &point, 1, buffer, sizeof buffer, &length) == -1);
    CHECK(encode_gps_protobuf(session, 7, NULL, 1, buffer, sizeof buffer, &length) == -1);
    CHECK(encode_gps_protobuf(session, 7, &point, 1, NULL, sizeof buffer, &length) == -1);
    CHECK(encode_gps_protobuf(session, 7, &point, 1, buffer, sizeof buffer, NULL) == -1);
    CHECK(encode_gps_protobuf(session, 7, &point, 1, buffer, 1, &length) == -1 && length == 0);

    point.latitude_deg = NAN;
    CHECK(encode_gps_protobuf(session, 7, &point, 1, buffer, sizeof buffer, &length) == -1);
    point = sample();
    point.year = 2023; // February 29 is invalid in 2023.
    CHECK(encode_gps_protobuf(session, 7, &point, 1, buffer, sizeof buffer, &length) == -1);
    point = sample();
    point.course_deg = 360;
    CHECK(encode_gps_protobuf(session, 7, &point, 1, buffer, sizeof buffer, &length) == -1);

    point = (gps_data_point){.latitude_deg=NAN, .altitude_m=INFINITY};
    CHECK(encode_gps_protobuf(session, 7, &point, 1, buffer, sizeof buffer, &length) == 0);
    CHECK(decode_gps_protobuf(buffer, length, &decoded) == 0);
    p = &decoded.points[0];
    CHECK(!p->has_position && !p->has_altitude_m && !p->has_speed_kmh &&
          !p->has_course_deg && !p->has_datetime_utc && !p->has_hdop);
    CHECK(p->satellites_used == 0 && p->fix_quality == 0);

    captured_message capture = {0};
    gps_stream sender;
    CHECK(init_gps_stream(NULL, 7, capture_message, &capture) == -1);
    CHECK(init_gps_stream(&sender, -1, capture_message, &capture) == -1);
    CHECK(init_gps_stream(&sender, 7, NULL, &capture) == -1);
    CHECK(init_gps_stream(&sender, 7, capture_message, &capture) == 0);
    CHECK(strlen(sender.session_id) == 36 && sender.session_id[14] == '4');
    CHECK(strchr("89ab", sender.session_id[19]) != NULL);
    point = sample();
    CHECK(send_gps_stream(&sender, &point, 1) == 0);
    CHECK(capture.calls == 1);
    CHECK(decode_gps_protobuf(capture.data, capture.length, &decoded) == 0);
    CHECK(strcmp(decoded.session_id, sender.session_id) == 0 && decoded.user_id == 7);
    CHECK(decoded.points_count == 1 && decoded.points[0].position.latitude_deg == 37.5);
    CHECK(send_gps_stream(&sender, batch, GPS_PROTOBUF_MAX_POINTS) == 0);
    CHECK(capture.calls == 2);
    CHECK(decode_gps_protobuf(capture.data, capture.length, &decoded) == 0);
    CHECK(decoded.points_count == GPS_PROTOBUF_MAX_POINTS);
    CHECK(send_gps_stream(NULL, &point, 1) == -1);
    CHECK(send_gps_stream(&sender, NULL, 1) == -1);
    CHECK(send_gps_stream(&sender, &point, 0) == -1);
    point.latitude_deg = 91;
    CHECK(send_gps_stream(&sender, &point, 1) == -1 && capture.calls == 2);
    point = sample();
    capture.fail = true;
    CHECK(send_gps_stream(&sender, &point, 1) == -1 && capture.calls == 3);
    capture.fail = false;
    CHECK(send_gps_stream(&sender, &point, 1) == 0 && capture.calls == 4);
    gps_stream other;
    CHECK(init_gps_stream(&other, 7, capture_message, &capture) == 0);
    CHECK(strcmp(sender.session_id, other.session_id) != 0);

    // Optional raw test fixture for independent Python protobuf decoding.
    if (argc == 2 && strcmp(argv[1], "--emit") == 0)
    {
        CHECK(fwrite(capture.data, 1, capture.length, stdout) == capture.length);
        CHECK(fflush(stdout) == 0);
        return EXIT_SUCCESS;
    }
    puts("Protobuf and stream callback tests passed.");
    return EXIT_SUCCESS;
}
