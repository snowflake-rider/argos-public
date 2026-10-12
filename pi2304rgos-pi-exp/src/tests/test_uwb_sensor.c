#define _POSIX_C_SOURCE 200809L
#include "uwb_sensor.h"
/* Keep checks active even in optimized builds. */
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

int main(void) {
    uwb_reading r;
    assert(uwb_parse("P0,02AA,18cm,16dB\r\n", &r));
    assert(r.peer_address == 0xAA02 && r.wire_address == 0x02AA);
    assert(r.distance_cm == 18 && r.snr_db == 16 && r.has_snr);
    assert(r.slot == 0 && !r.sleep_mode);
    assert(uwb_parse("P,01aa,21cm", &r));
    assert(r.peer_address == 0xAA01 && r.slot == -1 && !r.has_snr);
    assert(uwb_parse("LP4,2222,20.5cm,-2.5dB", &r));
    assert(r.sleep_mode && r.slot == 4 && r.distance_cm == 20.5 && r.snr_db == -2.5);
    const char *bad[] = {"",
                         "P",
                         "P0",
                         "P0,",
                         "P0,0",
                         "P0,02AA",
                         "P0,02AA,",
                         "P0,02AA,-1cm,20dB",
                         "P0,02AA,nancm",
                         "P0,02AA,infcm",
                         "P0,02AA,1e3cm",
                         "P0,02AA,12cm,20dBjunk",
                         "P0,02AA,12cm,",
                         "P5,02AA,12cm,20dB",
                         "P0,GGGG,12cm",
                         "P0,02AA,12",
                         "+OK",
                         "RSSI:-40",
                         "P0,02AA,1.cm"};
    for (size_t i = 0; i < sizeof(bad) / sizeof(*bad); ++i)
        assert(!uwb_parse(bad[i], &r));
    assert(!uwb_parse(NULL, &r));
    assert(!uwb_parse("P,01AA,1cm", NULL));

    int pair[2];
    assert(pipe(pair) == 0);
    uwb_sensor s = {.fd = pair[0]};
    char line[100];
    assert(write(pair[1], "P0,02", 5) == 5);
    assert(uwb_read_line(&s, line, sizeof(line), 5) == 0);
    const char *tail = "AA,18cm,16dB\r\nP,01AA,21cm\n";
    assert(write(pair[1], tail, strlen(tail)) == (ssize_t)strlen(tail));
    assert(uwb_read_line(&s, line, sizeof(line), 100) == 1);
    assert(uwb_parse(line, &r) && r.peer_address == 0xAA02);
    assert(uwb_read_line(&s, line, sizeof(line), 100) == 1);
    assert(uwb_parse(line, &r) && r.peer_address == 0xAA01);
    /* A line longer than the output buffer must be discarded as a whole. */
    const char *oversize = "P0,02AA,18cm,16dB\nP,01AA,21cm\n";
    assert(write(pair[1], oversize, strlen(oversize)) == (ssize_t)strlen(oversize));
    assert(uwb_read_line(&s, line, 16, 100) == 1);
    assert(!strcmp(line, "P,01AA,21cm"));
    char nul_frame[] = "P,01AA,1cm\0junk\nP,01AA,2cm\n";
    assert(write(pair[1], nul_frame, sizeof(nul_frame) - 1) == (ssize_t)sizeof(nul_frame) - 1);
    assert(uwb_read_line(&s, line, sizeof(line), 100) == 1);
    assert(uwb_parse(line, &r) && r.distance_cm == 2);
    close(pair[1]);
    assert(uwb_read_line(&s, line, sizeof(line), 100) == -1);
    close(pair[0]);
    puts("UWB parser and serial framing tests passed");
    return 0;
}
