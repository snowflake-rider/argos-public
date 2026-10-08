#pragma once
#include "gps_protobuf.h"

// Called synchronously with one unframed argos.GpsBatch. The buffer is valid
// only during this call; asynchronous transports must copy it before returning.
// Return 0 only after accepting the whole message, or -1 on failure. The transport
// owns framing, authentication, delivery acknowledgments, and reconnection policy.
typedef int (*gps_stream_sender)(void *context, const uint8_t *data, size_t length);

typedef struct
{
    char session_id[37];
    int user_id;
    gps_stream_sender send;
    void *context;
} gps_stream;

// Starts an in-memory session. sender is required; no files or sockets are opened.
int init_gps_stream(gps_stream *stream, int user_id,
                    gps_stream_sender sender, void *context);

// Encode and dispatch 1..GPS_PROTOBUF_MAX_POINTS. No buffering, retries or disk
// writes. Returns 0 on acceptance by sender, -1 on validation/encoding/send failure.
int send_gps_stream(const gps_stream *stream, const gps_data_point *points, size_t count);
