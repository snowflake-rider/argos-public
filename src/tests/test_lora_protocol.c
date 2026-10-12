#include "lora_protocol.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <math.h>
int main(void) {
    int64_t now = 1791708400000LL;
    struct lora_packet p = {.rider = 2,
                            .session = 0xabc,
                            .sequence = 1,
                            .sent_ms = now,
                            .fix_ms = now - 500,
                            .lat = 37.123456,
                            .lng = 126.123456},
                       out;
    char payload[241], line[512];
    int size = lora_encode(payload, sizeof payload, &p);
    assert(size > 0);
    assert(lora_decode(payload, 2, now, &out));
    assert(out.lat == p.lat && out.lng == p.lng);
    assert(!lora_decode(payload, 1, now, &out));
    assert(!lora_decode(payload, 2, now + 15000, &out));
    assert(!lora_decode(payload, 2, now - 2001, &out));
    snprintf(line, sizeof line, "+RCV=202,%d,%s,-40,10,", size, payload);
    int rssi, snr;
    assert(lora_receive(line, 202, 2, now, &out, &rssi, &snr));
    assert(rssi == -40 && snr == 10);
    assert(!lora_receive(line, 201, 2, now, &out, &rssi, &snr));
    line[11] = '0';
    assert(!lora_receive(line, 202, 2, now, &out, &rssi, &snr));
    struct lora_peer peer = {0};
    assert(lora_accept(&peer, &p, now, 1000));
    assert(!lora_accept(&peer, &p, now, 1001));
    assert(lora_peer_fresh(&peer, now, 1000));
    assert(!lora_peer_fresh(&peer, now, 16000));
    assert(!lora_peer_fresh(&peer, now - 1, 1001));
    p.sequence++;
    p.sent_ms++;
    p.fix_ms = 0;
    assert(lora_accept(&peer, &p, now + 1, 1001));
    assert(peer.packet.fix_ms == 0);
    assert(lora_encode(payload, sizeof payload, &p) > 0);
    assert(lora_decode(payload, 2, now + 1, &out));
    assert(out.fix_ms == 0);
    /* The acknowledgment of older builds is no longer a packet. */
    assert(!lora_decode("AG1,A,2,0000000000000abc,1,1791708400000", 2, now, &out));
    p.fix_ms = now;
    p.lat = NAN;
    assert(lora_encode(payload, sizeof payload, &p) == -1);
    assert(!lora_decode("AG1,G,2,0000000000000abc,1,1791708400000,0,0,0", 2, now, &out));
    assert(!lora_decode("AG1,G,2,0000000000000abc,1,1791708400000,0,-,-,", 2, now, &out));
    assert(!lora_decode("AG1,G,2,0000000000000abc,1,1791708400000,1791708400000,91.000000,0.000000",
                        2, now, &out));
    /* Send slots: a 6 s cycle, rider 2 half a cycle (3 s) behind rider 1, and a
     * late send returns to its slot. */
    int64_t slot = now - now % LORA_PERIOD_MS;
    assert(LORA_PERIOD_MS == 6000 && lora_slot_wait(1, slot) == 6000 &&
           lora_slot_wait(2, slot) == 3000 && lora_slot_wait(2, slot + 3000) == 6000);
    assert(lora_slot_wait(1, slot + 330) == 5670 && lora_slot_wait(1, slot + 1400) == 4600);
    assert(lora_slot_wait(1, slot - 5) == 6005 && lora_slot_wait(1, slot + 3001) == 8999);
    puts("LoRa protocol: GPS, no-fix, retired ACK, addressing, framing, duplicate, expiry and send-slot "
         "checks passed");
}
