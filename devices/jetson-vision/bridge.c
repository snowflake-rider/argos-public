#include <stdint.h>
#include <string.h>
#include "pb_encode.h"
#include "pb_decode.h"
#include "counts.pb.h"

/* Stable ctypes ABI, independent of nanopb's generated struct layout. */
typedef struct {
    uint64_t sequence, captured_at_ms;
    uint32_t schema_version, humans, bicycles, motorcycles, cars, bikes;
    uint32_t frame_width, frame_height;
    float inference_ms, processing_fps;
    char source_id[32], session_id[40], model[64], source_kind[16];
} Counts;

#define SCALARS(X) X(sequence) X(captured_at_ms) X(schema_version) X(humans) \
    X(bicycles) X(motorcycles) X(cars) X(bikes) X(frame_width) X(frame_height) \
    X(inference_ms) X(processing_fps)
#define STRINGS(X) X(source_id) X(session_id) X(model) X(source_kind)

size_t counts_encode(const Counts *input, uint8_t *output, size_t capacity) {
    argos_Counts msg = argos_Counts_init_zero;
#define COPY_FIELD(f) msg.f = input->f;
    SCALARS(COPY_FIELD)
#undef COPY_FIELD
#define COPY_STRING(f) memcpy(msg.f, input->f, sizeof(msg.f)); msg.f[sizeof(msg.f)-1] = 0;
    STRINGS(COPY_STRING)
#undef COPY_STRING
    pb_ostream_t stream = pb_ostream_from_buffer(output, capacity);
    return pb_encode(&stream, argos_Counts_fields, &msg) ? stream.bytes_written : 0;
}

int counts_decode(const uint8_t *input, size_t size, Counts *output) {
    argos_Counts msg = argos_Counts_init_zero;
    pb_istream_t stream = pb_istream_from_buffer(input, size);
    if (!pb_decode(&stream, argos_Counts_fields, &msg)) return 0;
    memset(output, 0, sizeof(*output));
#define COPY_FIELD(f) output->f = msg.f;
    SCALARS(COPY_FIELD)
#undef COPY_FIELD
#define COPY_STRING(f) memcpy(output->f, msg.f, sizeof(output->f));
    STRINGS(COPY_STRING)
#undef COPY_STRING
    return 1;
}
