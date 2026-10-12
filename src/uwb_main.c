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

static bool has_line(const char *response, const char *expected) {
    size_t length = strlen(expected);
    for (const char *p = response; *p;) {
        const char *end = strchr(p, '\n');
        if (!end)
            end = p + strlen(p);
        size_t n = (size_t)(end - p);
        if (n && p[n - 1] == '\r')
            --n;
        if (n == length && memcmp(p, expected, n) == 0)
            return true;
        p = *end ? end + 1 : end;
    }
    return false;
}

static int at(uwb_sensor *s, const char *cmd, const char *expected, char *response) {
    int rc = uwb_command(s, cmd, response, 8192, 1000);
    if (rc < 0 || (expected && !has_line(response, expected))) {
        fprintf(stderr, "UWB command failed: %s; response: %s\n", cmd, response);
        if (rc < 0)
            perror("serial command");
        return -1;
    }
    return 0;
}

static int inspect(uwb_sensor *s, FILE *out) {
    const char *queries[] = {"AT+ROLE=?",          "AT+CH=?",   "AT+SRCADDR=?", "AT+DSTADDR=?",
                             "AT+RESPONDER_NUM=?", "AT+INTV=?", "AT+VERSION"};
    char response[8192];
    fputc('{', out);
    for (size_t i = 0; i < sizeof(queries) / sizeof(*queries); ++i) {
        if (at(s, queries[i], NULL, response) < 0)
            return -1;
        if (i)
            fputc(',', out);
        json_string(out, queries[i]);
        fputc(':', out);
        json_string(out, response);
    }
    fputs("}\n", out);
    return 0;
}

static int verify(uwb_sensor *s, int role, unsigned source, unsigned peer, int channel,
                  int interval) {
    const char *keys[] = {"ROLE", "CH", "RESPONDER_NUM", "SRCADDR", "INTV"};
    const char *prefix[] = {"ROLE", "CH", "RESPONDER_NUM", "SRC_ADDR", "INTV"};
    unsigned values[] = {(unsigned)role, (unsigned)channel, 1, source, (unsigned)interval};
    char cmd[80], expected[80], response[8192];
    for (size_t i = 0; i < 5; ++i) {
        snprintf(cmd, sizeof(cmd), "AT+%s=?", keys[i]);
        snprintf(expected, sizeof(expected), i == 3 ? "%s:%04X" : "%s:%u", prefix[i], values[i]);
        if (at(s, cmd, expected, response) < 0)
            return -1;
    }
    if (at(s, "AT+DSTADDR=?", NULL, response) < 0)
        return -1;
    snprintf(expected, sizeof(expected), "DST_ADDR:%04X0000000000000000", peer);
    if (has_line(response, expected))
        return 0;
    for (int i = 1; i <= 5; ++i) {
        snprintf(expected, sizeof(expected), "DST_ADDR%d:%04X", i, i == 1 ? peer : 0);
        if (!has_line(response, expected)) {
            fprintf(stderr, "Destination readback mismatch: %s\n", response);
            return -1;
        }
    }
    return 0;
}

static int configure(uwb_sensor *s, int role, unsigned source, unsigned peer, int channel,
                     int interval) {
    char response[8192], cmd[80];
    fputs("Configuration before: ", stderr);
    if (inspect(s, stderr) < 0 || at(s, "AT+VERSION", "VERSION:7530-0-11", response) < 0)
        return -1;
    const char *keys[] = {"ROLE", "CH", "RESPONDER_NUM", "SRCADDR", "DSTADDR", "INTV"};
    unsigned values[] = {(unsigned)role, (unsigned)channel, 1, source, peer, (unsigned)interval};
    for (size_t i = 0; i < 6; ++i) {
        const char *format = i == 3   ? "AT+%s=%04X"
                             : i == 4 ? "AT+%s=%04X0000000000000000"
                                      : "AT+%s=%u";
        snprintf(cmd, sizeof(cmd), format, keys[i], values[i]);
        if (at(s, cmd, "+OK", response) < 0)
            return -1;
    }
    if (verify(s, role, source, peer, channel, interval) < 0 ||
        at(s, "AT+RESET", "+OK", response) < 0)
        return -1;
    struct timespec pause = {.tv_sec = 1};
    nanosleep(&pause, NULL);
    if (at(s, "+++", "AT_MODE", response) < 0 ||
        verify(s, role, source, peer, channel, interval) < 0)
        return -1;
    fputs("Configuration after module reset: ", stderr);
    return inspect(s, stderr);
}

static void usage(void) {
    fputs("Usage: uwb-sensor --port /dev/serial/by-id/... inspect\n"
          "       uwb-sensor --port PATH read [--duration SECONDS] [--peer HEX] [--require-range]\n"
          "       uwb-sensor --port PATH configure --role initiator|responder --address HEX --peer "
          "HEX\n"
          "                  [--channel 5|9] [--interval-ms 30..2000]\n",
          stderr);
}

static bool hex_address(const char *text, unsigned *value) {
    if (strlen(text) != 4 || strspn(text, "0123456789abcdefABCDEF") != 4)
        return false;
    *value = (unsigned)strtoul(text, NULL, 16);
    return true;
}

static bool integer(const char *text, int *value) {
    char *end;
    errno = 0;
    long parsed = strtol(text, &end, 10);
    if (errno || end == text || *end || parsed < 0 || parsed > INT_MAX)
        return false;
    *value = (int)parsed;
    return true;
}

int main(int argc, char **argv) {
    const char *path = NULL;
    unsigned source = 0, peer = 0;
    bool have_source = false, have_peer = false, require_range = false;
    int role = -1, channel = 9, interval = 500;
    double duration = 0;
    const struct option options[] = {{"port", 1, NULL, 'p'},    {"duration", 1, NULL, 'd'},
                                     {"peer", 1, NULL, 't'},    {"require-range", 0, NULL, 'q'},
                                     {"role", 1, NULL, 'r'},    {"address", 1, NULL, 'a'},
                                     {"channel", 1, NULL, 'c'}, {"interval-ms", 1, NULL, 'i'},
                                     {"help", 0, NULL, 'h'},    {NULL, 0, NULL, 0}};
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
        case 'a':
            if (!(have_source = hex_address(optarg, &source)))
                goto invalid;
            break;
        case 'r':
            role = !strcmp(optarg, "initiator") ? 1 : !strcmp(optarg, "responder") ? 0 : -1;
            if (role < 0)
                goto invalid;
            break;
        case 'c':
            if (!integer(optarg, &channel) || (channel != 5 && channel != 9))
                goto invalid;
            break;
        case 'i':
            if (!integer(optarg, &interval) || interval < 30 || interval > 2000)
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
    if (!path || optind != argc - 1)
        goto invalid;
    const char *action = argv[optind];
    bool config = !strcmp(action, "configure"), query = !strcmp(action, "inspect");
    if (!config && !query && strcmp(action, "read"))
        goto invalid;
    if (config && (role < 0 || !have_source || !have_peer || source == peer))
        goto invalid;
    if (!config && !query && require_range && duration <= 0)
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
    if (config || query) {
        char response[8192];
        if (at(&sensor, "+++", "AT_MODE", response) < 0 ||
            (config ? configure(&sensor, role, source, peer, channel, interval)
                    : inspect(&sensor, stdout)) < 0)
            result = 1;
        /* Always try to resume ranging, including after partially applied settings. */
        if (uwb_command(&sensor, "AT+EXIT", response, sizeof(response), 300) < 0)
            result = 1;
    } else {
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
                   (long long)now.tv_sec * 1000 + now.tv_nsec / 1000000,
                   valid ? "range" : "serial");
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
    }
    uwb_close(&sensor);
    return stopped ? 130 : result;
invalid:
    usage();
    return 1;
}
