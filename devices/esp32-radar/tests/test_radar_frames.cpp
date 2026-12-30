#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

static unsigned long tick = 10000;
static unsigned logged;
static std::string sent;
unsigned long millis() { return tick; }
void logRadarFrame() { ++logged; }
void bleSend(const char *data, int length) { sent.append(data, length); }
#include "radar_from_firmware.h"

static void feed(const std::vector<uint8_t>& payload, bool trailer = true) {
    for (uint8_t byte : {0xF4, 0xF3, 0xF2, 0xF1})
        parseRadarByte(byte);
    parseRadarByte(payload.size() & 0xff);
    parseRadarByte(payload.size() >> 8);
    for (uint8_t byte : payload)
        parseRadarByte(byte);
    if (trailer)
        for (uint8_t byte : {0xF8, 0xF7, 0xF6, 0xF5})
            parseRadarByte(byte);
}

static void reject(const std::vector<uint8_t>& payload) {
    const RadarFrame before = radar;
    const bool pending = radarPending;
    const unsigned long accepted = lastRadarFrame;
    const uint32_t count = radarFrames;
    ++tick;
    feed(payload);
    assert(!std::memcmp(&before, &radar, sizeof radar));
    assert(lastRadarFrame == accepted && radarPending == pending);
    assert(radarFrames == count && logged == count);
}

int main() {
    feed({1, 1, 128, 6, 1, 30, 90});
    assert(radarPending && radarFrames == 1 && lastRadarFrame == tick);
    reject({1, 1});                              // missing declared record
    reject({1});                                 // partial header
    reject({1, 0, 128, 6, 1, 30});              // partial target
    reject({0, 0, 128, 6, 1, 30, 90});          // extra target
    reject({1, 1, 128, 6, 1, 30, 90, 0});       // trailing byte
    reject({2, 0, 130, 2, 0, 5, 1, 128, 6, 2, 30, 90}); // invalid second direction
    reject({RADAR_MAX_TARGET + 1, 0});
    reject(std::vector<uint8_t>(2 + 5 * (RADAR_MAX_TARGET + 1)));
    sendRadar();
    assert(sent == "T,0,1,1,0,6,1,30,90\n");
    sent.clear();

    // Bad input cannot refresh the last valid frame or postpone the missing signal.
    tick = lastRadarFrame + RADAR_TIMEOUT - 1;
    reject({1, 0});
    sendRadar();
    assert(sent == "N,1\n");
    sent.clear();
    feed({0, 0}, false); // next frame starts where a trailer was expected
    feed({});
    sendRadar();
    assert(sent == "T,2,0,0\n");
    sent.clear();
    tick += 1000;
    feed({0, 0});
    sendRadar();
    assert(sent == "T,3,0,0\n");

    std::vector<uint8_t> full(2 + 5 * RADAR_MAX_TARGET);
    full[0] = RADAR_MAX_TARGET;
    feed(full);
    assert(radar.count == RADAR_MAX_TARGET && radarPending);
    sent.clear();
    tick += RADAR_TIMEOUT;
    sendRadar();
    assert(!radarPending && sent == "N,4\n"); // delayed loop must not replay a stale frame
    puts("PASS radar UART framing, pending data, timeout and BLE recovery");
}
