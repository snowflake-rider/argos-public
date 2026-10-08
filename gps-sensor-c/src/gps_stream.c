#include "gps_stream.h"
#include "gps_session.h"

int init_gps_stream(gps_stream *stream, int user_id,
                    gps_stream_sender sender, void *context)
{
    if (stream == NULL || user_id < 0 || sender == NULL)
        return -1;
    gps_stream initialized = {0};
    if (create_gps_session_id(initialized.session_id) == -1)
        return -1;
    initialized.user_id = user_id;
    initialized.send = sender;
    initialized.context = context;
    *stream = initialized;
    return 0;
}

int send_gps_stream(const gps_stream *stream, const gps_data_point *points, size_t count)
{
    if (stream == NULL || stream->send == NULL || count == 0)
        return -1;
    uint8_t buffer[GPS_PROTOBUF_MAX_SIZE];
    size_t length;
    if (encode_gps_protobuf(stream->session_id, stream->user_id, points, count,
                           buffer, sizeof buffer, &length) == -1)
        return -1;
    return stream->send(stream->context, buffer, length) == 0 ? 0 : -1;
}
