#ifndef ARGOS_LORA_LINK_H
#define ARGOS_LORA_LINK_H
/* Paired REYAX GPS exchange, driven from a thread of the sensor stream. The
 * stream owns GPSD; this module only receives its latest point. */
#include "lora_protocol.h"
#include "gps_data.h"
#include "cJSON.h"
#include <stdatomic.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct {
    int fd;
    unsigned rider, peer_rider, peer_address;
    uint64_t session, sequence, tx_count, ack_count;
    int64_t last_ack_ms, last_ack_mono, pending_at, next_send;
    struct lora_peer peer;
    struct lora_packet ack_due;
    char buffer[2048];
    size_t size;
    bool discard, running, reset;
    unsigned failures;
    const atomic_bool *stop;
} lora_link;

/* Opens and locks the UART, enforces the paired radio settings and loads the
 * encryption key. Returns -1 with a reason in `error`; the key is never logged. */
int lora_link_open(lora_link *link, const char *port, unsigned rider, const char *key_file,
                   const atomic_bool *stop, char *error, size_t size);
/* One bounded step (about 50 ms, longer while a send is acknowledged by the
 * module): receive, acknowledge, and send this rider's report every 5 s.
 * `measured_mono` is when the stream read `point`. Returns -1 once the module
 * reset or failed three commands in a row; it then needs reinitialisation. */
int lora_link_step(lora_link *link, const gps_data_point *point, int64_t measured_mono);
/* Snapshot of the link for the status file, phone and JetStream. */
cJSON *lora_link_status(const lora_link *link);
void lora_link_close(lora_link *link);

#endif
