/* GPSD -> JetStream, in one process with UWB, rear radar and LoRa. No disk
 * state. Each sensor has a thread; they share the latest readings in memory.
 * Only GPS goes to JetStream, retried until acknowledged. Map matching is done
 * on the Mac from the raw GPS it stores; this program only sends. The latest
 * reading of every sensor is pushed to the configured phone as UDP datagrams.
 * The configured phone may send a one-byte keepalive to the fixed source
 * port to select its return port. Its IP address never changes. UWB, radar
 * and LoRa go to the phone only.
 *
 * Only GPS is required. UWB, LoRa and the radar are optional: each opens its
 * own device, keeps retrying on its own and never stops the stream. No GPS fix
 * is not a failure. */
#define _GNU_SOURCE
#include "gps_bus.h"
#include "gpsd_reader.h"
#include "gps_protobuf.h"
#include "gps_session.h"
#include "uwb_sensor.h"
#include "lora_link.h"
#include "radar_receiver.h"
#include "cJSON.h"
#include <pthread.h>
#include <stdatomic.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <math.h>
#include <errno.h>
#include <arpa/inet.h>
#include <sys/socket.h>
#include <sys/time.h>

#ifdef ARGOS_STREAM_TEST
#define SYNTHETIC    1
#define SUBJECT_ROOT "sim.direct"
#define RAW_STREAM   "SIM_DIRECT_RIDER%d_GPS"
#else
#define SYNTHETIC    0
#define SUBJECT_ROOT "argos"
#define RAW_STREAM   "ARGOS_RIDER%d_GPS"
#endif
/* Each rider's UWB module ranges to the other's. */
#define UWB_ADDRESS_RIDER1 0xAA01
#define UWB_ADDRESS_RIDER2 0xAA02
#define QUEUE_CAP          2048
#define QUEUE_BYTES        (4 * 1024 * 1024)
#define PHONE_PUSH_PORT    8771
#define PHONE_DRAIN_LIMIT  16
typedef struct {
    char *bytes;
    size_t length;
    char id[192];
} message;
typedef struct {
    pthread_mutex_t mutex;
    message queue[QUEUE_CAP];
    size_t head, count, bytes;
    uint64_t acknowledged, dropped;
    int64_t last_ack_ms;
    bool connected;
    cJSON *gps, *uwb, *lora;
    gps_data_point gps_point;
    int64_t gps_mono;
    int rider;
    uint16_t peer;
    char session[33], identity[37];
    const char *device, *gpsd_port, *uwb_port, *status_path, *radar_address;
    const char *lora_port, *lora_key;
    uwb_sensor uwb_device;
    lora_link radio;
    int push_fd;
    struct sockaddr_in push_to;
    atomic_uint_fast16_t push_port;
    char host[64];
    atomic_uint_fast64_t push_seq, push_sent, push_failed;
} stream_state;
static atomic_bool stopping;
static atomic_int exit_status;
static void stop_stream(int sig) {
    (void)sig;
    atomic_store(&stopping, true);
}
/* A fault the stream cannot work around stops it; systemd restarts it. */
static void fail_fast(const char *sensor, const char *why) {
    fprintf(stderr, "%s failed: %s; exiting for restart\n", sensor, why);
    atomic_store(&exit_status, 1);
    atomic_store(&stopping, true);
}
static int64_t milliseconds(void) {
    struct timespec now;
    clock_gettime(CLOCK_REALTIME, &now);
    return now.tv_sec * 1000LL + now.tv_nsec / 1000000;
}
static int64_t monotonic_ms(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return now.tv_sec * 1000LL + now.tv_nsec / 1000000;
}
static void pause_ms(long ms) {
    struct timespec t = {ms / 1000, (ms % 1000) * 1000000};
    nanosleep(&t, NULL);
}
static int64_t point_time(const gps_data_point *p) {
    if (!p->datetime_valid)
        return 0;
    struct tm t = {.tm_year = p->year - 1900,
                   .tm_mon = p->month - 1,
                   .tm_mday = p->day,
                   .tm_hour = p->hour,
                   .tm_min = p->minute,
                   .tm_sec = (int)p->second};
    return (int64_t)timegm(&t) * 1000 + (int64_t)llround((p->second - floor(p->second)) * 1000);
}
/* On overflow retain the earlier unacknowledged messages and report new drops.
 * The publisher owns the head until ACK; producers never overwrite it. */
static int enqueue(stream_state *s, const char *id, char *bytes, size_t length) {
    if (!bytes)
        return -1;
    pthread_mutex_lock(&s->mutex);
    if (s->count == QUEUE_CAP || length > QUEUE_BYTES - s->bytes) {
        s->dropped++;
        if (s->dropped == 1 || s->dropped % 60 == 0)
            fprintf(stderr, "RAM publish queue full; dropped=%llu\n",
                    (unsigned long long)s->dropped);
        pthread_mutex_unlock(&s->mutex);
        free(bytes);
        return -1;
    }
    message *m = &s->queue[(s->head + s->count) % QUEUE_CAP];
    *m = (message){.bytes = bytes, .length = length};
    snprintf(m->id, sizeof m->id, "%s", id);
    s->count++;
    s->bytes += length;
    pthread_mutex_unlock(&s->mutex);
    return 0;
}
/* The phone feed is unauthenticated plaintext, so it may only leave through
 * Tailscale (100.64.0.0/10), which encrypts it and restricts who receives it.
 * Loopback is accepted for tests. */
/* Production always uses PHONE_PUSH_PORT. Tests choose an isolated local port
 * so they can run while the real stream is using 8771. */
static int push_configure(stream_state *s, const char *target, uint16_t source_port) {
    s->push_fd = -1;
    if (!target || !*target)
        return 0;
    char host[32];
    unsigned port = 0;
    int used = 0;
    if (sscanf(target, "%31[0-9.]:%5u%n", host, &port, &used) != 2 || target[used] || !port ||
        port > 65535 || inet_pton(AF_INET, host, &s->push_to.sin_addr) != 1)
        return -1;
    uint32_t address = ntohl(s->push_to.sin_addr.s_addr);
    if ((address >> 22) != (0x64400000u >> 22) && (address >> 24) != 127)
        return -1;
    s->push_to.sin_family = AF_INET;
    s->push_to.sin_port = htons((uint16_t)port);
    atomic_init(&s->push_port, s->push_to.sin_port);
    s->push_fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    if (s->push_fd < 0)
        return -2;
    struct sockaddr_in local = {.sin_family = AF_INET,
                                 .sin_addr.s_addr = htonl(INADDR_ANY),
                                 .sin_port = htons(source_port)};
    int receive_bytes = 16 * 1024;
    if (setsockopt(s->push_fd, SOL_SOCKET, SO_RCVBUF, &receive_bytes, sizeof receive_bytes) ||
        bind(s->push_fd, (struct sockaddr *)&local, sizeof local)) {
        int error = errno;
        close(s->push_fd);
        s->push_fd = -1;
        errno = error;
        return -2;
    }
    return 0;
}
/* Shared Tailscale devices may reply to a phone-initiated UDP flow. Only an
 * exact one-byte zero from the configured phone IP selects its return port;
 * no inbound packet can change the IP, identity or sensor state. The port is
 * atomic because the sensor threads send concurrently. Bound work per tick. */
static void receive_phone_keepalives(stream_state *s) {
    if (s->push_fd < 0)
        return;
    for (unsigned n = 0; n < PHONE_DRAIN_LIMIT; n++) {
        unsigned char bytes[2];
        struct sockaddr_in sender;
        socklen_t size = sizeof sender;
        ssize_t length = recvfrom(s->push_fd, bytes, sizeof bytes, MSG_DONTWAIT | MSG_TRUNC,
                                  (struct sockaddr *)&sender, &size);
        if (length < 0)
            break;
        if (length != 1 || bytes[0] != 0 || size != sizeof sender ||
            sender.sin_family != AF_INET || !sender.sin_port ||
            sender.sin_addr.s_addr != s->push_to.sin_addr.s_addr)
            continue;
        uint_fast16_t previous =
            atomic_exchange_explicit(&s->push_port, sender.sin_port, memory_order_relaxed);
        if (previous != sender.sin_port)
            fprintf(stderr, "Phone UDP return port: %u\n", ntohs(sender.sin_port));
    }
}
/* One datagram per sensor reading. A lost or late datagram is superseded by
 * the next one; the sequence and send time let the phone detect a silent feed. */
static void push(stream_state *s, const char *kind, const cJSON *body) {
    if (s->push_fd < 0 || !body)
        return;
    cJSON *j = cJSON_CreateObject();
    cJSON_AddNumberToObject(j, "v", 1);
    cJSON_AddStringToObject(j, "kind", kind);
    cJSON_AddStringToObject(j, "device", s->host);
    cJSON_AddNumberToObject(j, "rider_id", s->rider);
    cJSON_AddStringToObject(j, "session", s->session);
    cJSON_AddNumberToObject(j, "seq", (double)(atomic_fetch_add(&s->push_seq, 1) + 1));
    cJSON_AddNumberToObject(j, "sent_at_ms", (double)milliseconds());
    cJSON_AddItemToObject(j, "body", cJSON_Duplicate(body, 1));
    char *bytes = cJSON_PrintUnformatted(j);
    cJSON_Delete(j);
    size_t length = bytes ? strlen(bytes) : 0;
    struct sockaddr_in destination = s->push_to;
    destination.sin_port = (in_port_t)atomic_load_explicit(&s->push_port, memory_order_relaxed);
    if (length &&
        sendto(s->push_fd, bytes, length, MSG_DONTWAIT | MSG_NOSIGNAL,
               (const struct sockaddr *)&destination, sizeof destination) == (ssize_t)length)
        atomic_fetch_add(&s->push_sent, 1);
    else
        atomic_fetch_add(&s->push_failed, 1);
    free(bytes);
}
/* One argos.GpsBatch holding one point. The sequence travels only in the
 * message ID, which is what the broker uses to discard a resend. */
static char *raw_payload(const stream_state *s, const gps_data_point *p, size_t *length) {
    uint8_t *bytes = malloc(GPS_PROTOBUF_MAX_SIZE);
    if (!bytes)
        return NULL;
    if (encode_gps_protobuf(s->identity, s->rider, p, 1, bytes, GPS_PROTOBUF_MAX_SIZE, length)) {
        free(bytes);
        return NULL;
    }
    return (char *)bytes;
}
/* One GPS reading as JSON: the body of the phone's "gps" datagram and the
 * "gps" member of the status snapshot, identical in both. event_id is also the
 * JetStream message ID. */
static cJSON *gps_payload(const stream_state *s, const gps_data_point *p, uint64_t seq,
                          int64_t received) {
    cJSON *j = cJSON_CreateObject();
    char id[128];
    snprintf(id, sizeof id, "r%d:%s:gps:%llu", s->rider, s->session, (unsigned long long)seq);
    cJSON_AddStringToObject(j, "event_id", id);
    cJSON_AddNumberToObject(j, "rider_id", s->rider);
    cJSON_AddStringToObject(j, "device", s->device);
    cJSON_AddStringToObject(j, "session", s->session);
    cJSON_AddNumberToObject(j, "sequence", (double)seq);
    cJSON_AddBoolToObject(j, "synthetic", SYNTHETIC);
    cJSON_AddBoolToObject(j, "fix_valid", p->position_valid);
    cJSON_AddNumberToObject(j, "received_at_ms", (double)received);
    int64_t ts = point_time(p);
    if (ts > 0)
        cJSON_AddNumberToObject(j, "ts_ms", (double)ts);
    else
        cJSON_AddNullToObject(j, "ts_ms");
    if (p->position_valid) {
        cJSON_AddNumberToObject(j, "latitude", p->latitude_deg);
        cJSON_AddNumberToObject(j, "longitude", p->longitude_deg);
    } else {
        cJSON_AddNullToObject(j, "latitude");
        cJSON_AddNullToObject(j, "longitude");
    }
    if (p->speed_valid)
        cJSON_AddNumberToObject(j, "speed_kmh", p->speed_kmh);
    if (p->course_valid)
        cJSON_AddNumberToObject(j, "course_deg", p->course_deg);
    if (p->altitude_valid)
        cJSON_AddNumberToObject(j, "altitude_m", p->altitude_m);
    cJSON_AddNumberToObject(j, "satellites_used", p->satellites_used);
    cJSON_AddNumberToObject(j, "fix_quality", p->fix_quality);
    if (p->hdop > 0)
        cJSON_AddNumberToObject(j, "hdop", p->hdop);
    /* Fresh reports from this device prove the receiver without needing a fix. */
    cJSON_AddBoolToObject(j, "receiver_reporting", p->receiver_reporting);
    if (p->receiver_age_valid)
        cJSON_AddNumberToObject(j, "receiver_age_ms", (double)p->receiver_age_ms);
    else
        cJSON_AddNullToObject(j, "receiver_age_ms");
    return j;
}
static void *read_gps(void *arg) {
    stream_state *s = arg;
    uint64_t seq = 0;
    if (prepare_gpsd_reader(s->gpsd_port, s->device)) {
        fail_fast("GPS", "GPSD reader could not be set up");
        return NULL;
    }
    while (!atomic_load(&stopping)) {
        gps_data_point p;
        if (read_gpsd(&p)) {
            pause_ms(1000);
            continue;
        }
        if (atomic_load(&stopping))
            break;
        ++seq;
        cJSON *j = gps_payload(s, &p, seq, milliseconds());
        const char *id = cJSON_GetObjectItemCaseSensitive(j, "event_id")->valuestring;
        size_t length = 0;
        char *bytes = raw_payload(s, &p, &length);
        if (!bytes)
            fprintf(stderr, "GPS reading %llu could not be encoded; not sent to the Mac\n",
                    (unsigned long long)seq);
        enqueue(s, id, bytes, length);
        push(s, "gps", j);
        pthread_mutex_lock(&s->mutex);
        cJSON_Delete(s->gps);
        s->gps = j;
        s->gps_point = p;
        s->gps_mono = monotonic_ms();
        pthread_mutex_unlock(&s->mutex);
    }
    close_gpsd_reader();
    return NULL;
}
/* The phone's datagram envelope already names the rider and session. */
static cJSON *uwb_payload(const uwb_reading *r) {
    cJSON *j = cJSON_CreateObject();
    char peer[8];
    snprintf(peer, sizeof peer, "%04X", r->peer_address);
    cJSON_AddStringToObject(j, "peer_address", peer);
    cJSON_AddNumberToObject(j, "received_at_ms", (double)milliseconds());
    cJSON_AddNumberToObject(j, "distance_m", r->distance_cm / 100.0);
    return j;
}
/* UWB is optional: a range is shown when one arrives. A port that does not
 * open, or stops answering, is retried every second and never stops the
 * stream. The module's settings are left as they are. */
static void *read_uwb(void *arg) {
    stream_state *s = arg;
    bool open = false, reported = false;
    while (!atomic_load(&stopping)) {
        if (!open) {
            open = !uwb_open(&s->uwb_device, s->uwb_port);
            if (!open) {
                if (!reported)
                    fprintf(stderr, "UWB unavailable: %s; retrying\n", strerror(errno));
                reported = true;
                pause_ms(1000);
                continue;
            }
            fprintf(stderr, "UWB opened\n");
            reported = false;
        }
        char line[1024];
        int rc = uwb_read_line(&s->uwb_device, line, sizeof line, 200);
        if (rc < 0) {
            fprintf(stderr, "UWB read error: %s; reopening\n", strerror(errno));
            uwb_close(&s->uwb_device);
            open = false;
            continue;
        }
        uwb_reading r;
        if (rc != 1 || !uwb_parse(line, &r) || r.peer_address != s->peer)
            continue;
        cJSON *j = uwb_payload(&r);
        push(s, "uwb", j);
        pthread_mutex_lock(&s->mutex);
        cJSON_Delete(s->uwb);
        s->uwb = j;
        pthread_mutex_unlock(&s->mutex);
    }
    if (open)
        uwb_close(&s->uwb_device);
    return NULL;
}
/* LoRa is optional, like UWB. The radio is configured here, and again after a
 * module reset or repeated command failures, which clear its key; none of that
 * stops the stream. Each step hands the radio the latest GPS point. */
static void *read_lora(void *arg) {
    stream_state *s = arg;
    bool open = false, reported = false;
    int64_t saved = 0;
    while (!atomic_load(&stopping)) {
        if (!open) {
            char reason[128];
            open = !lora_link_open(&s->radio, s->lora_port, (unsigned)s->rider, s->lora_key,
                                   &stopping, reason, sizeof reason);
            if (open) {
                fprintf(stderr, "LoRa opened\n");
                reported = false;
            } else if (!atomic_load(&stopping)) {
                if (!reported)
                    fprintf(stderr, "LoRa unavailable: %s; retrying\n", reason);
                reported = true;
                pause_ms(1000);
            }
        } else {
            pthread_mutex_lock(&s->mutex);
            gps_data_point point = s->gps_point;
            int64_t measured = s->gps_mono;
            pthread_mutex_unlock(&s->mutex);
            if (lora_link_step(&s->radio, &point, measured)) {
                fprintf(stderr, "LoRa module reset or repeated command failures; reopening\n");
                lora_link_close(&s->radio);
                open = false;
            }
        }
        int64_t now = monotonic_ms();
        if (now - saved >= 1000) {
            cJSON *status = lora_link_status(&s->radio);
            saved = now;
            pthread_mutex_lock(&s->mutex);
            cJSON_Delete(s->lora);
            s->lora = status;
            pthread_mutex_unlock(&s->mutex);
        }
    }
    if (open)
        lora_link_close(&s->radio);
    return NULL;
}
static void *read_radar(void *arg) {
    stream_state *s = arg;
    radar_receiver_run(s->radar_address, &stopping);
    return NULL;
}
/* Receiver diagnostics the phone does not use; dropping them keeps a typical
 * ten-target frame under Tailscale's 1252-byte datagram payload. */
static void push_radar(stream_state *s, const cJSON *radar) {
    if (s->push_fd < 0 || !cJSON_IsObject(radar))
        return;
    cJSON *body = cJSON_Duplicate(radar, 1);
    const char *unused[] = {"sensor",         "device_address", "alarm",     "frames_received",
                            "invalid_frames", "connections",    "last_error"};
    for (size_t i = 0; i < sizeof unused / sizeof *unused; i++)
        cJSON_DeleteItemFromObjectCaseSensitive(body, unused[i]);
    push(s, "radar", body);
    cJSON_Delete(body);
}
/* The phone needs only whether the peer is reachable and where it is (rider
 * 2, the listener) or when this Pi last sent (rider 1, the sender); the link
 * counters stay in the status snapshot for argosctl. */
static void push_lora(stream_state *s) {
    if (s->push_fd < 0)
        return;
    cJSON *body = cJSON_CreateObject();
    const char *used[] = {"connected", "received_at_ms", "fix_valid",        "latitude",
                          "longitude", "fix_at_ms",      "transmitted_at_ms"};
    pthread_mutex_lock(&s->mutex);
    for (size_t i = 0; i < sizeof used / sizeof *used; i++) {
        const cJSON *value = cJSON_GetObjectItemCaseSensitive(s->lora, used[i]);
        if (value)
            cJSON_AddItemToObject(body, used[i], cJSON_Duplicate(value, 1));
    }
    pthread_mutex_unlock(&s->mutex);
    if (body->child)
        push(s, "lora", body);
    cJSON_Delete(body);
}
/* The phone gets the radar twice a second and LoRa once a second. */
static void *push_phone_feed(void *arg) {
    stream_state *s = arg;
    for (unsigned tick = 0; !atomic_load(&stopping); tick++) {
        receive_phone_keepalives(s);
        cJSON *radar = s->radar_address ? radar_receiver_snapshot() : NULL;
        push_radar(s, radar);
        cJSON_Delete(radar);
        if (tick % 2 == 0)
            push_lora(s);
        pause_ms(500);
    }
    return NULL;
}
/* This is a single overwritten status snapshot on /run (tmpfs), not history. */
static void write_status(stream_state *s) {
    cJSON *j = cJSON_CreateObject();
    cJSON_AddNumberToObject(j, "schema_version", 1);
    cJSON_AddStringToObject(j, "mode", "direct-jetstream");
    cJSON_AddStringToObject(j, "session", s->session);
    cJSON_AddNumberToObject(j, "observed_at_ms", (double)milliseconds());
    pthread_mutex_lock(&s->mutex);
    cJSON_AddItemToObject(j, "gps", s->gps ? cJSON_Duplicate(s->gps, 1) : cJSON_CreateNull());
    cJSON_AddItemToObject(j, "uwb", s->uwb ? cJSON_Duplicate(s->uwb, 1) : cJSON_CreateNull());
    cJSON_AddItemToObject(j, "lora", s->lora ? cJSON_Duplicate(s->lora, 1) : cJSON_CreateNull());
    cJSON *p = cJSON_AddObjectToObject(j, "publishing");
    cJSON_AddStringToObject(p, "state", s->connected ? "available" : "disconnected");
    cJSON_AddStringToObject(p, "mode", "direct-jetstream");
    cJSON_AddStringToObject(p, "buffer", "memory");
    cJSON_AddNumberToObject(p, "queued_messages", s->count);
    cJSON_AddNumberToObject(p, "queued_bytes", s->bytes);
    cJSON_AddNumberToObject(p, "dropped_messages", (double)s->dropped);
    cJSON_AddNumberToObject(p, "gps_acked", (double)s->acknowledged);
    cJSON_AddStringToObject(p, "uwb_forwarding", "phone_only");
    cJSON_AddStringToObject(p, "radar_forwarding", "phone_only");
    cJSON_AddStringToObject(p, "lora_forwarding", "phone_only");
    cJSON_AddNumberToObject(p, "last_ack_ms", (double)s->last_ack_ms);
    cJSON_AddStringToObject(p, "downstream_commit", "not_checked");
    cJSON_AddBoolToObject(p, "delivery_verified", false);
    cJSON_AddStringToObject(p, "phone_push", s->push_fd < 0 ? "disabled" : "enabled");
    cJSON_AddNumberToObject(p, "phone_push_sent", (double)atomic_load(&s->push_sent));
    cJSON_AddNumberToObject(p, "phone_push_failed", (double)atomic_load(&s->push_failed));
    pthread_mutex_unlock(&s->mutex);
    /* An unconfigured radar reports "disabled", which argosctl distinguishes from a lost link. */
    cJSON_AddItemToObject(j, "radar", radar_receiver_snapshot());
    char *bytes = cJSON_PrintUnformatted(j);
    cJSON_Delete(j);
    if (!bytes)
        return;
    char tmp[4096];
    snprintf(tmp, sizeof tmp, "%s.tmp", s->status_path);
    FILE *f = fopen(tmp, "w");
    if (f) {
        bool ok = fputs(bytes, f) >= 0;
        if (fclose(f))
            ok = false;
        if (ok)
            rename(tmp, s->status_path);
    }
    free(bytes);
}
int main(void) {
#ifdef ARGOS_STREAM_TEST
    const char *test_url = getenv("NATS_URL");
    if (!test_url || !strstr(test_url, "127.0.0.1:") || strstr(test_url, ":14222") ||
        strstr(test_url, ":4222"))
        return 2;
#endif
    gps_bus bus = {0};
    if (gps_bus_configure(&bus))
        return 2;
    static stream_state s = {.mutex = PTHREAD_MUTEX_INITIALIZER};
    int push_result = push_configure(&s, getenv("ARGOS_PHONE_UDP"), PHONE_PUSH_PORT);
    if (push_result) {
        if (push_result == -1)
            fprintf(stderr,
                    "ARGOS_PHONE_UDP must be a Tailscale IPv4 address and port, e.g. 100.64.0.1:8770\n");
        else
            fprintf(stderr, "Phone UDP socket on port %d failed: %s\n", PHONE_PUSH_PORT,
                    strerror(errno));
        return 2;
    }
    if (gethostname(s.host, sizeof s.host - 1))
        strcpy(s.host, "unknown");
    s.host[strcspn(s.host, ".")] = 0;
    s.rider = bus.rider;
    s.peer = s.rider == 1 ? UWB_ADDRESS_RIDER2 : UWB_ADDRESS_RIDER1;
    s.device = getenv("GPSD_DEVICE");
    s.uwb_port = getenv("UWB_DEVICE");
    s.gpsd_port = getenv("GPSD_PORT");
    if (!s.gpsd_port)
        s.gpsd_port = "2947";
    s.status_path = getenv("ARGOS_STREAM_STATUS");
    s.lora_port = getenv("LORA_PORT");
    s.lora_key = getenv("LORA_KEY_FILE");
    const char *lora_rider = getenv("LORA_RIDER");
    s.radar_address = getenv("RADAR_ADDRESS");
    if (s.radar_address && !*s.radar_address)
        s.radar_address = NULL;
    if (!s.device || !s.uwb_port || !s.status_path || !s.lora_port || !s.lora_key) {
        fprintf(
            stderr,
            "GPSD_DEVICE, UWB_DEVICE, LORA_PORT, LORA_KEY_FILE and ARGOS_STREAM_STATUS required\n");
        return 2;
    }
    if (lora_rider && atoi(lora_rider) != s.rider) {
        fprintf(stderr, "LORA_RIDER differs from ARGOS_RIDER_ID\n");
        return 2;
    }
    if (s.radar_address && !radar_address_valid(s.radar_address)) {
        fprintf(stderr, "RADAR_ADDRESS must be XX:XX:XX:XX:XX:XX\n");
        return 2;
    }
    char uuid[37];
    if (create_gps_session_id(uuid))
        return 1;
    for (size_t i = 0, j = 0; i < 36; i++)
        if (uuid[i] != '-')
            s.session[j++] = uuid[i];
#ifdef ARGOS_STREAM_TEST
    memcpy(s.session, "sim-", 4);
#endif
    snprintf(s.identity, sizeof s.identity, "r%d-%s", s.rider, s.session);
    signal(SIGTERM, stop_stream);
    signal(SIGINT, stop_stream);
    signal(SIGPIPE, SIG_IGN);
    s.radio.fd = -1; /* closed until its thread opens it */
    void *(*workers[])(void *) = {read_gps, read_uwb, read_lora, push_phone_feed, read_radar};
    size_t wanted = s.radar_address ? 5 : 4, started = 0;
    pthread_t threads[5];
    while (started < wanted && !pthread_create(&threads[started], NULL, workers[started], &s))
        started++;
    if (started < wanted) {
        fail_fast("stream", "thread creation failed");
        for (size_t i = 0; i < started; i++)
            pthread_join(threads[i], NULL);
        return 1;
    }
    printf("Direct JetStream started rider=%d session=%s; RAM only; radar %s; phone push %s\n",
           s.rider, s.session, s.radar_address ? s.radar_address : "disabled",
           s.push_fd < 0 ? "disabled" : "enabled");
    fflush(stdout);
    int64_t retry = 0, status_at = 0;
    char subject[64], stream[64];
    snprintf(subject, sizeof subject, SUBJECT_ROOT ".rider%d.gps.batch", s.rider);
    snprintf(stream, sizeof stream, RAW_STREAM, s.rider);
    while (!atomic_load(&stopping)) {
        /* GPS or NTP can move the wall clock while the broker is unavailable. */
        int64_t now = monotonic_ms();
        if (!bus.connection && now >= retry) {
            gps_bus_connect(&bus);
            retry = now + 2000;
        }
        pthread_mutex_lock(&s.mutex);
        s.connected =
            bus.connection && natsConnection_Status(bus.connection) == NATS_CONN_STATUS_CONNECTED;
        bool connected = s.connected;
        message m = {0};
        if (s.count)
            m = s.queue[s.head];
        pthread_mutex_unlock(&s.mutex);
        if (connected && m.bytes) {
            jsPubOptions options;
            jsPubOptions_Init(&options);
            options.ExpectStream = stream;
            options.MsgId = m.id;
            options.MaxWait = 2000;
            jsPubAck *ack = NULL;
            jsErrCode error = 0;
            natsStatus result =
                js_Publish(&ack, bus.js, subject, m.bytes, (int)m.length, &options, &error);
            jsPubAck_Destroy(ack);
            if (result == NATS_OK) {
                pthread_mutex_lock(&s.mutex);
                s.head = (s.head + 1) % QUEUE_CAP;
                s.count--;
                s.bytes -= m.length;
                s.acknowledged++;
                s.last_ack_ms = milliseconds();
                pthread_mutex_unlock(&s.mutex);
                free(m.bytes);
            } else {
                fprintf(stderr, "JetStream retry status=%s code=%d; retained in RAM\n",
                        natsStatus_GetText(result), error);
                pause_ms(1000);
            }
        } else
            pause_ms(20);
        if (now >= status_at) {
            write_status(&s);
            status_at = now + 1000;
        }
    }
    for (size_t i = 0; i < started; i++)
        pthread_join(threads[i], NULL);
    write_status(&s);
    fprintf(stderr, "Stopped; unpublished RAM messages=%zu\n", s.count);
    for (size_t i = 0; i < s.count; i++)
        free(s.queue[(s.head + i) % QUEUE_CAP].bytes);
    cJSON_Delete(s.gps);
    cJSON_Delete(s.uwb);
    cJSON_Delete(s.lora);
    if (s.push_fd >= 0)
        close(s.push_fd);
    gps_bus_close(&bus);
    nats_Close();
    return atomic_load(&exit_status);
}
