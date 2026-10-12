#ifndef ARGOS_LORA_LINK_H
#define ARGOS_LORA_LINK_H
/* One-way REYAX GPS link, driven from a thread of the sensor stream: rider 1
 * sends its position and rider 2 listens. The stream owns GPSD; this module
 * only receives its latest point. */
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
    uint64_t session, sequence, tx_count;
    int64_t next_send, transmitted_ms; /* wall clock of the last send the module accepted */
    struct lora_peer peer;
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
/* One bounded step (about 50 ms, longer while the module completes a send):
 * rider 1 sends its report every 5 s and rider 2 takes in what arrives.
 * Nothing is acknowledged over the air; the next report supersedes a lost one.
 * `measured_mono` is when the stream read `point`. Returns -1 once the module
 * reset or failed three commands in a row; close it and open it again. */
int lora_link_step(lora_link *link, const gps_data_point *point, int64_t measured_mono);
/* Snapshot of the link for the status file and the phone feed. */
cJSON *lora_link_status(const lora_link *link);
void lora_link_close(lora_link *link);

#endif
