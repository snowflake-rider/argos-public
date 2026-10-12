/* GPSD -> JetStream, in one process with UWB, rear radar and LoRa. No disk
 * state. Each sensor has a thread; they share the latest readings in memory.
 * Only GPS goes to JetStream, retried until acknowledged. Map matching is done
 * on the Mac from the raw GPS it stores; this program only sends. The latest
 * reading of every sensor is pushed to the rider's phone as UDP datagrams;
 * nothing is received on that socket. UWB, radar and LoRa go to the phone
 * only.
 *
 * Fail-fast: UWB and LoRa must answer at start. Later, a LoRa module reset
 * exits with status 1 so systemd restarts the whole stream; a UWB read error
 * is retried by reopening the port, and only a port gone for 30 s exits. The
 * radar is optional and reconnects on its own. No GPS fix is not a failure. */
#define _GNU_SOURCE
#include "gps_bus.h"
#include "gpsd_reader.h"
#include "gps_protobuf.h"
#include "gps_session.h"
#include "uwb_sensor.h"
#include "lora_link.h"
#include "radar_receiver.h"
#include "cJSON.h"
#include <pb_encode.h>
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
    uwb_sensor uwb_device;
    lora_link radio;
    int push_fd;
    struct sockaddr_in push_to;
    char host[64];
    atomic_uint_fast64_t push_seq, push_sent, push_failed;
} stream_state;
static atomic_bool stopping;
static atomic_int exit_status;
static void stop_stream(int sig) {
    (void)sig;
    atomic_store(&stopping, true);
}
/* A sensor that needs reinitialisation stops the stream; systemd restarts it. */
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
static int push_configure(stream_state *s, const char *target) {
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
    s->push_fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    return s->push_fd < 0 ? -1 : 0;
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
    if (length &&
        sendto(s->push_fd, bytes, length, MSG_DONTWAIT | MSG_NOSIGNAL,
               (const struct sockaddr *)&s->push_to, sizeof s->push_to) == (ssize_t)length)
        atomic_fetch_add(&s->push_sent, 1);
    else
        atomic_fetch_add(&s->push_failed, 1);
    free(bytes);
}
static char *raw_payload(const stream_state *s, const gps_data_point *p, uint64_t seq,
                         size_t *length) {
    uint8_t *bytes = malloc(GPS_PROTOBUF_MAX_SIZE + 16);
    if (!bytes)
        return NULL;
    if (encode_gps_protobuf(s->identity, s->rider, p, 1, bytes, GPS_PROTOBUF_MAX_SIZE, length)) {
        free(bytes);
        return NULL;
    }
    /* This optional legacy field now carries the session's source sequence. */
    pb_ostream_t extra = pb_ostream_from_buffer(bytes + *length, 16);
    if (!pb_encode_tag(&extra, PB_WT_VARINT, 5) || !pb_encode_varint(&extra, seq)) {
        free(bytes);
        return NULL;
    }
    *length += extra.bytes_written;
    return (char *)bytes;
}
static cJSON *gps_payload(const stream_state *s, const gps_data_point *p, uint64_t seq,
                          int64_t received) {
    cJSON *j = cJSON_CreateObject();
    char id[128], row[32];
    snprintf(id, sizeof id, "r%d:%s:gps:%llu", s->rider, s->session, (unsigned long long)seq);
    snprintf(row, sizeof row, "%llu", (unsigned long long)seq);
    cJSON_AddNumberToObject(j, "schema_version", 1);
    cJSON_AddStringToObject(j, "type", "gps.live");
    cJSON_AddStringToObject(j, "event_id", id);
    cJSON_AddNumberToObject(j, "rider_id", s->rider);
    cJSON_AddStringToObject(j, "device", s->device);
    cJSON_AddStringToObject(j, "source", "gpsd-direct");
    cJSON_AddStringToObject(j, "session", s->session);
    cJSON_AddStringToObject(j, "row_id", row);
    cJSON_AddNumberToObject(j, "sequence", (double)seq);
    cJSON_AddBoolToObject(j, "synthetic", SYNTHETIC);
    cJSON_AddBoolToObject(j, "inferred", false);
    cJSON_AddBoolToObject(j, "fix_valid", p->position_valid);
    cJSON_AddNumberToObject(j, "received_at_ms", (double)received);
    cJSON_AddNumberToObject(j, "recorded_at_ms", (double)received);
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
        char *bytes = raw_payload(s, &p, seq, &length);
        if (!bytes)
            fprintf(stderr, "GPS reading %llu could not be encoded; not sent to the Mac\n",
                    (unsigned long long)seq);
        enqueue(s, id, bytes, length);
        push(s, "gps", j);
        cJSON_ReplaceItemInObjectCaseSensitive(j, "fix_valid",
                                               cJSON_CreateNumber(p.position_valid));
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
static cJSON *uwb_payload(const uwb_reading *r, uint64_t seq) {
    cJSON *j = cJSON_CreateObject();
    char peer[8];
    snprintf(peer, sizeof peer, "%04X", r->peer_address);
    cJSON_AddNumberToObject(j, "sequence", (double)seq);
    cJSON_AddStringToObject(j, "peer_address", peer);
    cJSON_AddNumberToObject(j, "received_at_ms", (double)milliseconds());
    cJSON_AddNumberToObject(j, "distance_m", r->distance_cm / 100.0);
    return j;
}
static int64_t uwb_reopen_limit_ms = 30000;
/* An open port only proves the USB serial adapter. The module itself must
 * answer AT mode and return to ranging. Commands carry no CR/LF. */
static int uwb_check(uwb_sensor *u) {
    char reply[8192];
    if (uwb_command(u, "+++", reply, sizeof reply, 1000) || !strstr(reply, "AT_MODE"))
        return -1;
    return uwb_command(u, "AT+EXIT", reply, sizeof reply, 1000);
}
/* Main confirmed the module works. A read error after that is not fatal:
 * reopen and keep reading. Only a port that stays unopenable for
 * uwb_reopen_limit_ms means the sensor is gone, and the stream restarts. */
static bool uwb_reopen(stream_state *s) {
    uwb_close(&s->uwb_device);
    int64_t since = monotonic_ms();
    while (!atomic_load(&stopping)) {
        if (!uwb_open(&s->uwb_device, s->uwb_port)) {
            fprintf(stderr, "UWB reopened\n");
            return true;
        }
        if (monotonic_ms() - since >= uwb_reopen_limit_ms)
            return false;
        pause_ms(1000);
    }
    return false;
}
static void *read_uwb(void *arg) {
    stream_state *s = arg;
    uint64_t seq = 0;
    while (!atomic_load(&stopping)) {
        char line[1024];
        int rc = uwb_read_line(&s->uwb_device, line, sizeof line, 200);
        if (rc < 0) {
            fprintf(stderr, "UWB read error: %s; reopening\n", strerror(errno));
            if (uwb_reopen(s))
                continue;
            char why[64];
            snprintf(why, sizeof why, "port not available for %.1f s",
                     uwb_reopen_limit_ms / 1000.0);
            if (!atomic_load(&stopping))
                fail_fast("UWB", why);
            break;
        }
        uwb_reading r;
        if (rc != 1 || !uwb_parse(line, &r) || r.peer_address != s->peer)
            continue;
        cJSON *j = uwb_payload(&r, ++seq);
        push(s, "uwb", j);
        pthread_mutex_lock(&s->mutex);
        cJSON_Delete(s->uwb);
        s->uwb = j;
        pthread_mutex_unlock(&s->mutex);
    }
    uwb_close(&s->uwb_device);
    return NULL;
}
/* The radio was configured by main. Each step hands it the latest GPS point. */
static void *read_lora(void *arg) {
    stream_state *s = arg;
    int64_t saved = 0;
    while (!atomic_load(&stopping)) {
        pthread_mutex_lock(&s->mutex);
        gps_data_point point = s->gps_point;
        int64_t measured = s->gps_mono;
        pthread_mutex_unlock(&s->mutex);
        if (lora_link_step(&s->radio, &point, measured)) {
            fail_fast("LoRa", "module reset or repeated command failures");
            break;
        }
        int64_t now = monotonic_ms();
        if (now - saved >= 250) {
            cJSON *status = lora_link_status(&s->radio);
            saved = now;
            pthread_mutex_lock(&s->mutex);
            cJSON_Delete(s->lora);
            s->lora = status;
            pthread_mutex_unlock(&s->mutex);
        }
    }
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
/* The phone needs only whether the peer is reachable and where it is; the
 * link counters stay in the status snapshot for argosctl. */
static void push_lora(stream_state *s) {
    if (s->push_fd < 0)
        return;
    cJSON *body = cJSON_CreateObject();
    const char *used[] = {"connected", "received_at_ms", "fix_valid",
                          "latitude",  "longitude",      "fix_at_ms"};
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
    if (push_configure(&s, getenv("ARGOS_PHONE_UDP"))) {
        fprintf(
            stderr,
            "ARGOS_PHONE_UDP must be a Tailscale IPv4 address and port, e.g. 100.64.0.1:8770\n");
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
    const char *lora_port = getenv("LORA_PORT"), *lora_key = getenv("LORA_KEY_FILE"),
               *lora_rider = getenv("LORA_RIDER");
    s.radar_address = getenv("RADAR_ADDRESS");
    if (s.radar_address && !*s.radar_address)
        s.radar_address = NULL;
    if (!s.device || !s.uwb_port || !s.status_path || !lora_port || !lora_key) {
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
    /* Required hardware is opened before anything is published. */
    char reason[128];
    if (uwb_open(&s.uwb_device, s.uwb_port)) {
        fail_fast("UWB", strerror(errno));
        return 1;
    }
    if (uwb_check(&s.uwb_device)) {
        uwb_close(&s.uwb_device);
        fail_fast("UWB", "module did not answer AT mode");
        return 1;
    }
    if (lora_link_open(&s.radio, lora_port, (unsigned)s.rider, lora_key, &stopping, reason,
                       sizeof reason)) {
        uwb_close(&s.uwb_device);
        if (atomic_load(&stopping))
            return 0; /* stopped by a signal during setup */
        fail_fast("LoRa", reason);
        return 1;
    }
    void *(*workers[])(void *) = {read_gps, read_uwb, read_lora, push_phone_feed, read_radar};
    size_t wanted = s.radar_address ? 5 : 4, started = 0;
    pthread_t threads[5];
    while (started < wanted && !pthread_create(&threads[started], NULL, workers[started], &s))
        started++;
    if (started < wanted) {
        fail_fast("stream", "thread creation failed");
        for (size_t i = 0; i < started; i++)
            pthread_join(threads[i], NULL);
        if (started < 2)
            uwb_close(&s.uwb_device);
        if (started < 3)
            lora_link_close(&s.radio);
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
        int64_t now = milliseconds();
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
