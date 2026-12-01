/* Standalone UWB reader for bench work: prints each serial line as one JSON
 * object. It only reads; the module's settings are changed by hand over a
 * serial terminal (see docs/UWB.md). */
#define _POSIX_C_SOURCE 200809L
#include "uwb_sensor.h"

#include <errno.h>
#include <getopt.h>
#include <limits.h>
#include <math.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static volatile sig_atomic_t stopped;
static void stop(int signal_number) {
    (void)signal_number;
    stopped = 1;
}

static void json_string(FILE *f, const char *s) {
    fputc('"', f);
    for (const unsigned char *p = (const unsigned char *)s; *p; ++p) {
        if (*p == '"' || *p == '\\')
            fprintf(f, "\\%c", *p);
        else if (*p < 32 || *p >= 127)
            fprintf(f, "\\u%04x", *p);
        else
            fputc(*p, f);
    }
    fputc('"', f);
}

static void usage(void) {
    fputs("Usage: uwb-sensor --port /dev/serial/by-id/... read [--duration SECONDS] [--peer HEX]\n"
          "                  [--require-range]\n",
          stderr);
}

static bool hex_address(const char *text, unsigned *value) {
    if (strlen(text) != 4 || strspn(text, "0123456789abcdefABCDEF") != 4)
        return false;
    *value = (unsigned)strtoul(text, NULL, 16);
    return true;
}

int main(int argc, char **argv) {
    const char *path = NULL;
    unsigned peer = 0;
    bool have_peer = false, require_range = false;
    double duration = 0;
    const struct option options[] = {{"port", 1, NULL, 'p'}, {"duration", 1, NULL, 'd'},
                                     {"peer", 1, NULL, 't'}, {"require-range", 0, NULL, 'q'},
                                     {"help", 0, NULL, 'h'}, {NULL, 0, NULL, 0}};
    int opt;
    while ((opt = getopt_long(argc, argv, "", options, NULL)) != -1) {
        switch (opt) {
        case 'p':
            path = optarg;
            break;
        case 'd': {
            char *end;
            errno = 0;
            duration = strtod(optarg, &end);
            if (errno || end == optarg || *end || !isfinite(duration) || duration < 0 ||
                duration > INT_MAX / 1000)
                goto invalid;
            break;
        }
        case 't':
            if (!(have_peer = hex_address(optarg, &peer)))
                goto invalid;
            break;
        case 'q':
            require_range = true;
            break;
        case 'h':
            usage();
            return 0;
        default:
            goto invalid;
        }
    }
    if (!path || optind != argc - 1 || strcmp(argv[optind], "read"))
        goto invalid;
    if (require_range && duration <= 0)
        goto invalid;
    struct sigaction handler = {0};
    handler.sa_handler = stop;
    sigemptyset(&handler.sa_mask);
    sigaction(SIGINT, &handler, NULL);
    sigaction(SIGTERM, &handler, NULL);
    uwb_sensor sensor;
    if (uwb_open(&sensor, path) < 0) {
        perror(path);
        return 1;
    }
    int result = 0;
    unsigned count = 0;
    int64_t deadline = duration ? uwb_monotonic_ms() + (int64_t)(duration * 1000) : INT64_MAX;
    while (!stopped && uwb_monotonic_ms() < deadline) {
        char line[4096];
        int64_t left = deadline - uwb_monotonic_ms();
        if (left <= 0)
            break;
        int rc = uwb_read_line(&sensor, line, sizeof(line), left < 200 ? (int)left : 200);
        if (rc < 0) {
            if (!stopped) {
                perror("UWB read");
                result = 1;
            }
            break;
        }
        if (!rc || !line[0])
            continue;
        line[strcspn(line, "\r\n")] = '\0';
        uwb_reading r;
        bool valid = uwb_parse(line, &r);
        struct timespec now;
        clock_gettime(CLOCK_REALTIME, &now);
        printf("{\"timestamp_ms\":%lld,\"event\":\"%s\",\"port\":",
               (long long)now.tv_sec * 1000 + now.tv_nsec / 1000000, valid ? "range" : "serial");
        json_string(stdout, path);
        fputs(",\"raw\":", stdout);
        json_string(stdout, line);
        if (valid) {
            printf(",\"peer_address\":\"%04X\",\"peer_address_raw\":\"%04X\","
                   "\"distance_cm\":%.6g,\"distance_m\":%.6g,\"snr_db\":",
                   (unsigned)r.peer_address, (unsigned)r.wire_address, r.distance_cm,
                   r.distance_cm / 100);
            if (r.has_snr)
                printf("%.6g", r.snr_db);
            else
                fputs("null", stdout);
            fputs(",\"slot\":", stdout);
            if (r.slot < 0)
                fputs("null", stdout);
            else
                printf("%d", r.slot);
            printf(",\"sleep_mode\":%s", r.sleep_mode ? "true" : "false");
            if (!have_peer || peer == r.peer_address)
                ++count;
        }
        fputs("}\n", stdout);
        fflush(stdout);
    }
    fprintf(stderr, "{\"event\":\"summary\",\"matching_ranges\":%u}\n", count);
    if (!result && require_range && !count)
        result = 2;
    uwb_close(&sensor);
    return stopped ? 130 : result;
invalid:
    usage();
    return 1;
}
