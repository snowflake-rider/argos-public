#pragma once
#include "gps_reader.h"
#include "generated/gps.pb.h"
#include <stddef.h>
#include <stdint.h>

#define GPS_PROTOBUF_SCHEMA_VERSION 1
#define GPS_PROTOBUF_MAX_POINTS \
    (sizeof(((argos_GpsBatch *)0)->points) / sizeof(argos_GpsPoint))
#define GPS_PROTOBUF_MAX_SIZE argos_GpsBatch_size

// Encode one unframed argos.GpsBatch into caller-owned memory; no heap allocation.
// session_id must contain 1..36 ASCII letters, digits or hyphens; user_id >= 0.
// count may be 0..GPS_PROTOBUF_MAX_POINTS; points may be NULL only for count=0.
// Invalid GPS fields are omitted. datetime_utc never substitutes the system clock.
// Returns 0 on success, -1 for invalid input or insufficient capacity.
// *written is zero on failure; partial buffer contents must then be discarded.
int encode_gps_protobuf(const char *session_id, int user_id,
                        const gps_data_point *points, size_t count,
                        uint8_t *buffer, size_t capacity, size_t *written);

// Decode and validate one batch. On failure, *batch is unchanged.
// Unknown protobuf fields are accepted; unsupported schema versions are rejected.
int decode_gps_protobuf(const uint8_t *buffer, size_t length, argos_GpsBatch *batch);
