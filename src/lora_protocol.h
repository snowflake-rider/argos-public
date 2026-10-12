#ifndef ARGOS_LORA_PROTOCOL_H
#define ARGOS_LORA_PROTOCOL_H
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#define LORA_PAYLOAD_MAX 240
#define LORA_FRESH_MS    15000
#define LORA_PERIOD_MS   6000 /* each rider reports once per period; see lora_slot_wait */
/* One report: this rider's measured GPS position, or a no-fix heartbeat. */
struct lora_packet {
    unsigned rider;
    uint64_t session, sequence;
    int64_t sent_ms, fix_ms;
    double lat, lng;
};
struct lora_peer {
    struct lora_packet packet;
    int64_t received_ms, received_mono;
    int rssi, snr;
    uint64_t count;
};
int lora_encode(char *out, size_t size, const struct lora_packet *p);
bool lora_decode(const char *payload, unsigned peer, int64_t now, struct lora_packet *out);
bool lora_receive(const char *line, unsigned address, unsigned rider, int64_t now,
                  struct lora_packet *out, int *rssi, int *snr);
bool lora_accept(struct lora_peer *peer, const struct lora_packet *p, int64_t now, int64_t mono);
bool lora_peer_fresh(const struct lora_peer *peer, int64_t now, int64_t mono);
/* Milliseconds from wall-clock time now to this rider's next send slot. */
int64_t lora_slot_wait(unsigned rider, int64_t now);
#endif
