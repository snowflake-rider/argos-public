#define _GNU_SOURCE
#include "lora_link.h"
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <math.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/ioctl.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

static int64_t ms(clockid_t clock) {
    struct timespec now;
    clock_gettime(clock, &now);
    return now.tv_sec * 1000LL + now.tv_nsec / 1000000;
}
static bool stopping(const lora_link *l) {
    return l->stop && atomic_load(l->stop);
}
static bool fatal(const lora_link *l) {
    return l->reset || l->failures >= 3;
}
static bool write_all(lora_link *l, const char *bytes, size_t count) {
    int64_t deadline = ms(CLOCK_MONOTONIC) + 1000;
    while (count && !stopping(l)) {
        ssize_t sent = write(l->fd, bytes, count);
        if (sent > 0) {
            bytes += sent;
            count -= (size_t)sent;
        } else if (sent < 0 && errno != EINTR && errno != EAGAIN)
            return false;
        else {
            struct pollfd p = {.fd = l->fd, .events = POLLOUT};
            (void)poll(&p, 1, 20);
        }
        if (ms(CLOCK_MONOTONIC) >= deadline)
            return false;
    }
    return count == 0;
}
/* Returns a complete bounded line; overflow is discarded until the next newline. */
static bool line_read(lora_link *l, char *out, size_t capacity, int timeout) {
    struct pollfd p = {.fd = l->fd, .events = POLLIN};
    if (poll(&p, 1, timeout) <= 0)
        return false;
    char byte;
    while (read(l->fd, &byte, 1) == 1) {
        if (byte == '\n') {
            if (!l->discard) {
                while (l->size && l->buffer[l->size - 1] == '\r')
                    l->size--;
                if (l->size < capacity) {
                    memcpy(out, l->buffer, l->size);
                    out[l->size] = 0;
                    l->size = 0;
                    return true;
                }
            }
            l->size = 0;
            l->discard = false;
        } else if (!l->discard) {
            if (l->size < sizeof l->buffer - 1)
                l->buffer[l->size++] = byte;
            else {
                l->size = 0;
                l->discard = true;
            }
        }
    }
    return false;
}
static void received(lora_link *l, const char *line) {
    if (l->running && (!strcmp(line, "+READY") || !strcmp(line, "+RESET"))) {
        l->reset = true;
        return;
    }
    struct lora_packet packet;
    int rssi, snr;
    int64_t now = ms(CLOCK_REALTIME), mono = ms(CLOCK_MONOTONIC);
    if (!lora_receive(line, l->peer_address, l->peer_rider, now, &packet, &rssi, &snr))
        return;
    if (packet.kind == 'A') {
        if (packet.session == l->session && packet.sequence == l->sequence && l->pending_at > 0 &&
            mono - l->pending_at < LORA_FRESH_MS) {
            if (l->last_ack_mono < l->pending_at)
                l->ack_count++;
            l->last_ack_ms = now;
            l->last_ack_mono = mono;
        }
    } else if (lora_accept(&l->peer, &packet, now, mono)) {
        l->peer.rssi = rssi;
        l->peer.snr = snr;
        l->ack_due = (struct lora_packet){
            .kind = 'A', .rider = l->rider, .session = packet.session, .sequence = packet.sequence};
    }
}
static bool command(lora_link *l, const char *text, const char *prefix, char *reply, size_t size) {
    char bytes[512];
    int n = snprintf(bytes, sizeof bytes, "%s\r\n", text);
    if (n < 0 || n >= (int)sizeof bytes || !write_all(l, bytes, (size_t)n))
        return false;
    int64_t deadline = ms(CLOCK_MONOTONIC) + 3000;
    while (!stopping(l) && ms(CLOCK_MONOTONIC) < deadline) {
        char line[2048];
        if (!line_read(l, line, sizeof line, 100))
            continue;
        if (l->running && (!strcmp(line, "+READY") || !strcmp(line, "+RESET"))) {
            l->reset = true;
            return false;
        }
        if (!strncmp(line, "+RCV=", 5)) {
            received(l, line);
            continue;
        }
        if (!strncmp(line, "+ERR=", 5))
            return false;
        if (!strncmp(line, prefix, strlen(prefix))) {
            if (reply && size) {
                if (strlen(line) >= size)
                    return false;
                memcpy(reply, line, strlen(line) + 1);
            }
            return true;
        }
    }
    return false;
}
/* Reads a setting and writes the paired value only when it differs. */
static bool setting(lora_link *l, const char *key, const char *value) {
    char query[96], expected[96], reply[128];
    snprintf(query, sizeof query, "AT+%s?", key);
    snprintf(expected, sizeof expected, "+%s=%s", key, value);
    char prefix[48];
    snprintf(prefix, sizeof prefix, "+%s=", key);
    if (!command(l, query, prefix, reply, sizeof reply))
        return false;
    if (!strcmp(reply, expected))
        return true;
    snprintf(query, sizeof query, "AT+%s=%s", key, value);
    if (!command(l, query, "+OK", NULL, 0))
        return false;
    snprintf(query, sizeof query, "AT+%s?", key);
    return command(l, query, prefix, reply, sizeof reply) && !strcmp(reply, expected);
}
static bool send_packet(lora_link *l, struct lora_packet *packet) {
    if (stopping(l) || fatal(l))
        return false;
    char payload[241], text[300];
    packet->sent_ms = ms(CLOCK_REALTIME);
    int length = lora_encode(payload, sizeof payload, packet);
    if (length < 0)
        return false;
    snprintf(text, sizeof text, "AT+SEND=%u,%d,%s", l->peer_address, length, payload);
    return command(l, text, "+OK", NULL, 0);
}
static int refuse(lora_link *l, char *error, size_t size, const char *why) {
    snprintf(error, size, "%s", why);
    lora_link_close(l);
    return -1;
}
int lora_link_open(lora_link *l, const char *port, unsigned rider, const char *key_file,
                   const atomic_bool *stop, char *error, size_t size) {
    *l = (lora_link){.fd = -1,
                     .rider = rider,
                     .peer_rider = 3 - rider,
                     .peer_address = 200 + (3 - rider),
                     .stop = stop};
    if ((rider != 1 && rider != 2) || !port || !key_file)
        return refuse(l, error, size, "LoRa rider, port or key file missing");
    l->fd = open(port, O_RDWR | O_NOCTTY | O_NONBLOCK | O_CLOEXEC);
    if (l->fd < 0 || flock(l->fd, LOCK_EX | LOCK_NB) < 0 || ioctl(l->fd, TIOCEXCL) < 0)
        return refuse(l, error, size, "LoRa UART unavailable or busy");
    struct termios tty;
    if (tcgetattr(l->fd, &tty) < 0)
        return refuse(l, error, size, "LoRa UART attributes unavailable");
    cfmakeraw(&tty);
    cfsetispeed(&tty, B115200);
    cfsetospeed(&tty, B115200);
    tty.c_cflag |= CLOCAL | CREAD;
    tty.c_cflag &= ~CRTSCTS;
    tty.c_cc[VMIN] = 0;
    tty.c_cc[VTIME] = 0;
    if (tcsetattr(l->fd, TCSANOW, &tty) < 0 || tcflush(l->fd, TCIFLUSH) < 0)
        return refuse(l, error, size, "LoRa UART setup failed");
    if (!command(l, "AT", "+OK", NULL, 0))
        return refuse(l, error, size, "No LoRa AT response at 115200 baud");
    char address[16];
    snprintf(address, sizeof address, "%u", 200 + rider);
    if (!setting(l, "ADDRESS", address) || !setting(l, "NETWORKID", "6") ||
        !setting(l, "BAND", "920900000") || !setting(l, "PARAMETER", "9,7,1,4") ||
        !setting(l, "MODE", "0"))
        return refuse(l, error, size, "LoRa paired configuration unavailable");
    /* The module encryption key is reset at boot and never logged. */
    char key[34] = {0};
    FILE *secret = fopen(key_file, "r");
    size_t got = secret ? fread(key, 1, 33, secret) : 0;
    if (secret)
        fclose(secret);
    bool valid = got == 32;
    for (int i = 0; valid && i < 32; i++)
        valid = (key[i] >= '0' && key[i] <= '9') || (key[i] >= 'A' && key[i] <= 'F');
    if (!valid) {
        memset(key, 0, sizeof key);
        return refuse(l, error, size, "Invalid LoRa key file");
    }
    char crypt[48];
    snprintf(crypt, sizeof crypt, "AT+CPIN=%s", key);
    memset(key, 0, sizeof key);
    bool encrypted = command(l, crypt, "+OK", NULL, 0);
    memset(crypt, 0, sizeof crypt);
    if (!encrypted)
        return refuse(l, error, size, "LoRa encryption setup failed");
    int random = open("/dev/urandom", O_RDONLY | O_CLOEXEC);
    bool seeded = random >= 0 &&
                  read(random, &l->session, sizeof l->session) == (ssize_t)sizeof l->session &&
                  l->session;
    if (random >= 0)
        close(random);
    if (!seeded)
        return refuse(l, error, size, "LoRa session id unavailable");
    l->next_send = ms(CLOCK_MONOTONIC) + lora_slot_wait(rider, ms(CLOCK_REALTIME));
    l->running = true;
    return 0;
}
int lora_link_step(lora_link *l, const gps_data_point *point, int64_t measured) {
    char line[2048];
    if (line_read(l, line, sizeof line, 50))
        received(l, line);
    if (stopping(l) || fatal(l))
        return fatal(l) ? -1 : 0;
    if (l->ack_due.sequence) {
        struct lora_packet ack = l->ack_due;
        l->ack_due.sequence = 0;
        l->failures = send_packet(l, &ack) ? 0 : l->failures + 1;
        /* The peer's module misses a frame that starts right behind another,
         * so a position due now waits a second after the acknowledgment. */
        int64_t after = ms(CLOCK_MONOTONIC) + 1000;
        if (l->next_send < after)
            l->next_send = after;
    }
    if (stopping(l) || fatal(l))
        return fatal(l) ? -1 : 0;
    int64_t mono = ms(CLOCK_MONOTONIC);
    if (mono >= l->next_send) {
        /* Back to this rider's own slot: counting 5 s from a late send would
         * keep every later send right behind the acknowledgment. */
        l->next_send = mono + lora_slot_wait(l->rider, ms(CLOCK_REALTIME));
        struct lora_packet packet = {
            .kind = 'G', .rider = l->rider, .session = l->session, .sequence = ++l->sequence};
        int64_t now = ms(CLOCK_REALTIME);
        if (point && point->position_valid && point->datetime_valid && measured > 0 &&
            mono >= measured && mono - measured < 3000) {
            struct tm utc = {.tm_year = point->year - 1900,
                             .tm_mon = point->month - 1,
                             .tm_mday = point->day,
                             .tm_hour = point->hour,
                             .tm_min = point->minute,
                             .tm_sec = (int)point->second};
            int64_t stamp = (int64_t)timegm(&utc) * 1000 +
                            (int64_t)((point->second - floor(point->second)) * 1000);
            if (stamp > 0 && stamp <= now + 2000 && now - stamp < 3000) {
                packet.fix_ms = stamp;
                packet.lat = point->latitude_deg;
                packet.lng = point->longitude_deg;
            }
        }
        l->pending_at = mono;
        if (send_packet(l, &packet)) {
            l->tx_count++;
            l->failures = 0;
        } else
            l->failures++;
    }
    return fatal(l) ? -1 : 0;
}
cJSON *lora_link_status(const lora_link *l) {
    int64_t now = ms(CLOCK_REALTIME), mono = ms(CLOCK_MONOTONIC);
    bool fresh = lora_peer_fresh(&l->peer, now, mono);
    cJSON *out = cJSON_CreateObject();
    cJSON_AddNumberToObject(out, "schema_version", 1);
    cJSON_AddNumberToObject(out, "rider_id", l->rider);
    cJSON_AddNumberToObject(out, "peer_rider_id", l->peer_rider);
    cJSON_AddNumberToObject(out, "observed_at_ms", (double)now);
    cJSON_AddStringToObject(out, "transport", "lora");
    cJSON_AddBoolToObject(out, "connected", fresh);
    cJSON_AddNumberToObject(out, "sent_count", (double)l->tx_count);
    cJSON_AddNumberToObject(out, "received_count", (double)l->peer.count);
    cJSON_AddNumberToObject(out, "ack_count", (double)l->ack_count);
    cJSON_AddBoolToObject(out, "delivery_confirmed",
                          l->last_ack_ms && now >= l->last_ack_ms &&
                              now - l->last_ack_ms < LORA_FRESH_MS &&
                              mono - l->last_ack_mono < LORA_FRESH_MS);
    cJSON_AddNumberToObject(out, "last_ack_ms", (double)l->last_ack_ms);
    if (l->peer.count) {
        cJSON_AddNumberToObject(out, "received_at_ms", (double)l->peer.received_ms);
        cJSON_AddNumberToObject(out, "age_ms", (double)(mono - l->peer.received_mono));
        cJSON_AddNumberToObject(out, "sent_at_ms", (double)l->peer.packet.sent_ms);
        cJSON_AddNumberToObject(out, "rssi_dbm", l->peer.rssi);
        cJSON_AddNumberToObject(out, "snr_reported", l->peer.snr);
    }
    bool fix = fresh && l->peer.packet.fix_ms > 0 && l->peer.packet.fix_ms <= now + 2000 &&
               now - l->peer.packet.fix_ms < LORA_FRESH_MS;
    cJSON_AddBoolToObject(out, "fix_valid", fix);
    if (fix) {
        cJSON_AddNumberToObject(out, "latitude", l->peer.packet.lat);
        cJSON_AddNumberToObject(out, "longitude", l->peer.packet.lng);
        cJSON_AddNumberToObject(out, "fix_at_ms", (double)l->peer.packet.fix_ms);
    }
    return out;
}
void lora_link_close(lora_link *l) {
    if (l->fd >= 0)
        close(l->fd);
    l->fd = -1;
    l->running = false;
}
