#define _POSIX_C_SOURCE 200809L
#include "lora_protocol.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <errno.h>
#include <inttypes.h>

static bool integer(const char *s, uint64_t *out, int base) {
    if (!s || !*s || *s == '-' || *s == '+' || *s == ' ')
        return false;
    for (const char *p = s; *p; p++)
        if (!(*p >= '0' && *p <= '9') && !(base == 16 && *p >= 'a' && *p <= 'f'))
            return false;
    char *end;
    errno = 0;
    *out = strtoull(s, &end, base);
    return !errno && !*end;
}
static bool coordinate(const char *s, double bound, double *out) {
    if (!s || !*s || strlen(s) > 16)
        return false;
    for (const char *p = s; *p; p++)
        if (!(*p >= '0' && *p <= '9') && *p != '-' && *p != '.')
            return false;
    char *end;
    errno = 0;
    *out = strtod(s, &end);
    return !errno && !*end && isfinite(*out) && fabs(*out) <= bound;
}
int lora_encode(char *out, size_t size, const struct lora_packet *p) {
    if (!out || !p || (p->rider != 1 && p->rider != 2) || !p->session || !p->sequence ||
        p->sent_ms <= 0 || (p->kind != 'G' && p->kind != 'A'))
        return -1;
    int n;
    if (p->kind == 'A')
        n = snprintf(out, size, "AG1,A,%u,%016" PRIx64 ",%" PRIu64 ",%" PRId64, p->rider,
                     p->session, p->sequence, p->sent_ms);
    else if (p->fix_ms == 0)
        n = snprintf(out, size, "AG1,G,%u,%016" PRIx64 ",%" PRIu64 ",%" PRId64 ",0,-,-", p->rider,
                     p->session, p->sequence, p->sent_ms);
    else {
        if (p->fix_ms < 0 || !isfinite(p->lat) || fabs(p->lat) > 90 || !isfinite(p->lng) ||
            fabs(p->lng) > 180)
            return -1;
        n = snprintf(out, size,
                     "AG1,G,%u,%016" PRIx64 ",%" PRIu64 ",%" PRId64 ",%" PRId64 ",%.6f,%.6f",
                     p->rider, p->session, p->sequence, p->sent_ms, p->fix_ms, p->lat, p->lng);
    }
    return n > 0 && n <= LORA_PAYLOAD_MAX && (size_t)n < size ? n : -1;
}
bool lora_decode(const char *payload, unsigned peer, int64_t now, struct lora_packet *out) {
    if (!payload || !out || strlen(payload) > LORA_PAYLOAD_MAX || now <= 0)
        return false;
    char copy[LORA_PAYLOAD_MAX + 1];
    strcpy(copy, payload);
    char *fields[10], *save = NULL;
    size_t count = 0;
    for (char *s = strtok_r(copy, ",", &save); s && count < 10; s = strtok_r(NULL, ",", &save))
        fields[count++] = s;
    if (count < 6 || strcmp(fields[0], "AG1") || strlen(fields[1]) != 1)
        return false;
    struct lora_packet p = {.kind = fields[1][0]};
    uint64_t rider, sent, fix = 0;
    if ((p.kind == 'G' ? count != 9 : p.kind != 'A' || count != 6) ||
        !integer(fields[2], &rider, 10) || rider != peer || (rider != 1 && rider != 2) ||
        strlen(fields[3]) != 16 || !integer(fields[3], &p.session, 16) || !p.session ||
        !integer(fields[4], &p.sequence, 10) || !p.sequence || !integer(fields[5], &sent, 10) ||
        sent > INT64_MAX || sent == 0)
        return false;
    p.rider = (unsigned)rider;
    p.sent_ms = (int64_t)sent;
    if (p.sent_ms > now + 2000 || now - p.sent_ms >= LORA_FRESH_MS)
        return false;
    if (p.kind == 'G') {
        if (!integer(fields[6], &fix, 10) || fix > INT64_MAX)
            return false;
        p.fix_ms = (int64_t)fix;
        if (p.fix_ms) {
            if (p.fix_ms > now + 2000 || now - p.fix_ms >= LORA_FRESH_MS ||
                p.fix_ms > p.sent_ms + 2000 || p.sent_ms - p.fix_ms >= 5000 ||
                !coordinate(fields[7], 90, &p.lat) || !coordinate(fields[8], 180, &p.lng))
                return false;
        } else if (strcmp(fields[7], "-") || strcmp(fields[8], "-"))
            return false;
    }
    /* Canonical encoding rejects omitted/extra separators and ambiguous numerics. */
    char canonical[LORA_PAYLOAD_MAX + 1];
    if (lora_encode(canonical, sizeof canonical, &p) < 0 || strcmp(payload, canonical))
        return false;
    *out = p;
    return true;
}
bool lora_receive(const char *line, unsigned address, unsigned rider, int64_t now,
                  struct lora_packet *out, int *rssi, int *snr) {
    unsigned sender, length;
    int offset = 0, used = 0;
    if (!line || sscanf(line, "+RCV=%u,%u,%n", &sender, &length, &offset) != 2 || !offset ||
        sender != address || !length || length > LORA_PAYLOAD_MAX ||
        strlen(line + offset) < length + 1 || line[offset + length] != ',')
        return false;
    char payload[LORA_PAYLOAD_MAX + 1];
    memcpy(payload, line + offset, length);
    payload[length] = 0;
    const char *tail = line + offset + length + 1;
    if (sscanf(tail, "%d,%d%n", rssi, snr, &used) != 2 || !used ||
        (tail[used] && strcmp(tail + used, ",")) || *rssi < -200 || *rssi > 0 || *snr < -128 ||
        *snr > 127)
        return false;
    return lora_decode(payload, rider, now, out);
}
bool lora_accept(struct lora_peer *peer, const struct lora_packet *p, int64_t now, int64_t mono) {
    if (p->kind != 'G')
        return false;
    if (peer->count &&
        ((p->session == peer->packet.session && p->sequence <= peer->packet.sequence) ||
         p->sent_ms <= peer->packet.sent_ms))
        return false;
    peer->packet = *p;
    peer->received_ms = now;
    peer->received_mono = mono;
    peer->count++;
    return true;
}
/* Rider 1 sends on every fifth wall-clock second and rider 2 2.5 s later, so
 * the half-duplex radios do not collide. A wait under 2.5 s means this slot's
 * send has just gone out, possibly late, so the following slot is used. */
int64_t lora_slot_wait(unsigned rider, int64_t now) {
    int64_t wait = 5000 - ((now - (rider - 1) * 2500) % 5000);
    return wait < 2500 ? wait + 5000 : wait;
}
bool lora_peer_fresh(const struct lora_peer *peer, int64_t now, int64_t mono) {
    return peer->count && now >= peer->received_ms && mono >= peer->received_mono &&
           mono - peer->received_mono < LORA_FRESH_MS &&
           now - peer->packet.sent_ms < LORA_FRESH_MS && peer->packet.sent_ms <= now + 2000;
}
