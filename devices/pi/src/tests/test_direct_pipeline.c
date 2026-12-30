/* Native test harness: fake GPSD, PTY UWB and PTY LoRa module, disposable JetStream.
 * The test runtime is compiled for sim.direct.* and synthetic=true only. */
#define _GNU_SOURCE
#include <nats.h>
#include "cJSON.h"
#include "lora_protocol.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <pthread.h>
#include <stdatomic.h>
#include <termios.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/wait.h>
#include <arpa/inet.h>
#include <time.h>

static pid_t child = -1;
static char key[] = "/tmp/argos-pipeline-key.XXXXXX";
static bool created_key, stream_stopped;
static int64_t milliseconds(void) {
    struct timespec now;
    clock_gettime(CLOCK_REALTIME, &now);
    return now.tv_sec * 1000LL + now.tv_nsec / 1000000;
}
static void delay(int ms) {
    struct timespec t = {ms / 1000, (ms % 1000) * 1000000};
    nanosleep(&t, NULL);
}
static void cleanup(void) {
    if (child > 0) {
        kill(child, SIGTERM);
        int status;
        pid_t pid;
        do {
            pid = waitpid(child, &status, 0);
        } while (pid < 0 && errno == EINTR);
        stream_stopped = pid == child && WIFEXITED(status) && WEXITSTATUS(status) == 0;
        child = -1;
    }
    if (created_key) {
        unlink(key);
        created_key = false;
    }
}
#undef assert
#define assert(condition)                                                                          \
    do {                                                                                           \
        if (!(condition)) {                                                                        \
            fprintf(stderr, "Failed line %d: %s\n", __LINE__, #condition);                         \
            cleanup();                                                                             \
            exit(1);                                                                               \
        }                                                                                          \
    } while (0)

static const cJSON *field(const cJSON *object, const char *name) {
    const cJSON *value = cJSON_GetObjectItemCaseSensitive(object, name);
    if (!value)
        fprintf(stderr, "Missing required field %s\n", name);
    assert(value);
    return value;
}
static const char *string(const cJSON *object, const char *name) {
    const cJSON *value = field(object, name);
    assert(cJSON_IsString(value));
    return value->valuestring;
}
static double number(const cJSON *object, const char *name) {
    const cJSON *value = field(object, name);
    assert(cJSON_IsNumber(value) && isfinite(value->valuedouble));
    return value->valuedouble;
}
static cJSON *snapshot(const char *path) {
    FILE *f = fopen(path, "r");
    assert(f);
    char bytes[8192];
    size_t length = fread(bytes, 1, sizeof bytes - 1, f);
    assert(feof(f) && !ferror(f));
    fclose(f);
    bytes[length] = 0;
    cJSON *event = cJSON_Parse(bytes);
    assert(cJSON_IsObject(event));
    return event;
}
/* The same healthy stream first sees a real no-fix TPV, then live heartbeats
 * with no new reports from its receiver. Wait for the snapshot, not a fixed delay. */
static void wait_for_no_fix(const char *path, bool reporting) {
    for (int i = 0; i < 70; i++) {
        cJSON *event = snapshot(path);
        const cJSON *gps = field(event, "gps");
        const cJSON *flag = field(gps, "receiver_reporting");
        double age = number(gps, "receiver_age_ms");
        bool ready = cJSON_IsFalse(field(gps, "fix_valid")) &&
                     (reporting ? cJSON_IsTrue(flag) && age >= 0 && age < 3000
                                : cJSON_IsFalse(flag) && age >= 3000) &&
                     number(field(event, "publishing"), "queued_messages") == 0;
        cJSON_Delete(event);
        if (ready)
            return;
        delay(100);
    }
    assert(!"timed out waiting for GPS no-fix status");
}
static void stream(jsCtx *js, const char *name, const char *subject) {
    jsStreamInfo *info = NULL;
    jsErrCode error = 0;
    assert(js_GetStreamInfo(&info, js, name, NULL, &error) != NATS_OK &&
           error == JSStreamNotFoundErr);
    jsStreamConfig cfg;
    jsStreamConfig_Init(&cfg);
    cfg.Name = name;
    cfg.Subjects = &subject;
    cfg.SubjectsLen = 1;
    cfg.Storage = js_MemoryStorage;
    cfg.MaxMsgs = 1000;
    cfg.Duplicates = 120000000000LL;
    assert(js_AddStream(&info, js, &cfg, NULL, &error) == NATS_OK);
    jsStreamInfo_Destroy(info);
}
static uint64_t messages(jsCtx *js, const char *name) {
    jsStreamInfo *info = NULL;
    jsErrCode error = 0;
    assert(js_GetStreamInfo(&info, js, name, NULL, &error) == NATS_OK);
    uint64_t n = info->State.Msgs;
    jsStreamInfo_Destroy(info);
    return n;
}
/* Answers the paired-configuration AT queries so the stream can start. */
static atomic_bool radio_done;
static bool send_requested;
static void *fake_lora(void *arg) {
    int fd = *(int *)arg;
    char line[512];
    size_t used = 0;
    while (!atomic_load(&radio_done)) {
        char c;
        ssize_t n = read(fd, &c, 1);
        if (n != 1) {
            delay(5);
            continue;
        }
        if (c == '\r')
            continue;
        if (c != '\n') {
            if (used < sizeof line - 1)
                line[used++] = c;
            continue;
        }
        line[used] = 0;
        used = 0;
        if (!strncmp(line, "AT+SEND=", 8))
            send_requested = true;
        const char *r =
            !strcmp(line, "AT") || !strncmp(line, "AT+CPIN=", 8) || !strncmp(line, "AT+SEND=", 8)
                ? "+OK"
            : !strcmp(line, "AT+ADDRESS?")   ? "+ADDRESS=202"
            : !strcmp(line, "AT+NETWORKID?") ? "+NETWORKID=6"
            : !strcmp(line, "AT+BAND?")      ? "+BAND=920900000"
            : !strcmp(line, "AT+PARAMETER?") ? "+PARAMETER=9,7,1,4"
            : !strcmp(line, "AT+MODE?")      ? "+MODE=0"
                                             : "+ERR=4";
        dprintf(fd, "%s\r\n", r);
    }
    return NULL;
}
static void send_line(int fd, const char *line) {
    assert(send(fd, line, strlen(line), 0) == (ssize_t)strlen(line));
}
int main(void) {
    const char *url = getenv("NATS_TEST_URL"), *fixture = getenv("DIRECT_TEST_FIXTURE"),
               *status = getenv("ARGOS_STREAM_STATUS");
    assert(url && fixture && status && strstr(url, "127.0.0.1:") && !strstr(url, ":14222") &&
           !strstr(url, ":4222"));
    assert(access(status, F_OK) < 0 && errno == ENOENT);
    atexit(cleanup);
    signal(SIGPIPE, SIG_IGN);
    setenv("NATS_URL", url, 1);
    setenv("NATS_USER", "", 1);
    setenv("NATS_PASSWORD", "", 1);
    setenv("ARGOS_RIDER_ID", "2", 1);
    unsetenv("LORA_RIDER");
    unsetenv("RADAR_ADDRESS");
    unsetenv("ARGOS_PHONE_UDP");
    natsConnection *nc = NULL;
    jsCtx *js = NULL;
    jsErrCode error = 0;
    assert(natsConnection_ConnectTo(&nc, url) == NATS_OK);
    assert(natsConnection_JetStream(&js, nc, NULL) == NATS_OK);
    /* Raw GPS stream deliberately absent initially: verify buffering before ACK. */
    stream(js, "SIM_DIRECT_EVENTS", "sim.direct.rider2.telemetry.*");
    int listener = socket(AF_INET, SOCK_STREAM, 0);
    assert(listener >= 0);
    struct sockaddr_in addr = {.sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    assert(!bind(listener, (struct sockaddr *)&addr, sizeof addr));
    assert(!listen(listener, 1));
    socklen_t len = sizeof addr;
    assert(!getsockname(listener, (struct sockaddr *)&addr, &len));
    char port[16];
    snprintf(port, sizeof port, "%u", ntohs(addr.sin_port));
    setenv("GPSD_PORT", port, 1);
    setenv("GPSD_DEVICE", "/dev/test", 1);
    int uart = posix_openpt(O_RDWR | O_NOCTTY | O_NONBLOCK);
    assert(uart >= 0 && !grantpt(uart) && !unlockpt(uart));
    setenv("UWB_DEVICE", ptsname(uart), 1);
    int radio = posix_openpt(O_RDWR | O_NOCTTY | O_NONBLOCK);
    assert(radio >= 0 && !grantpt(radio) && !unlockpt(radio));
    struct termios raw;
    assert(!tcgetattr(radio, &raw));
    cfmakeraw(&raw);
    assert(!tcsetattr(radio, TCSANOW, &raw));
    setenv("LORA_PORT", ptsname(radio), 1);
    int kf = mkstemp(key);
    assert(kf >= 0);
    created_key = true;
    /* Generate the deterministic 32-byte test key from two hex alphabets. */
    char digits[33];
    for (unsigned i = 0; i < 32; ++i)
        assert(snprintf(digits + i, 2, "%X", i % 16) == 1);
    assert(write(kf, digits, 32) == 32);
    close(kf);
    setenv("LORA_KEY_FILE", key, 1);
    pthread_t module;
    assert(!pthread_create(&module, NULL, fake_lora, &radio));
    child = fork();
    assert(child >= 0);
    if (!child) {
        close(listener);
        close(uart);
        close(radio);
        execl("./build/test-direct-runtime", "test-direct-runtime", (char *)NULL);
        _exit(127);
    }
    struct timeval timeout = {10, 0};
    setsockopt(listener, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof timeout);
    int fd = accept(listener, NULL, NULL);
    assert(fd >= 0);
    close(listener);
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof timeout);
    send_line(
        fd, "{\"class\":\"VERSION\",\"release\":\"3.25\",\"proto_major\":3,\"proto_minor\":15}\n");
    char watch[1024];
    assert(recv(fd, watch, sizeof watch, 0) > 0);
    FILE *input = fopen(fixture, "r");
    assert(input);
    char line[8192];
    int fixes = 0, ranges = 0;
    double sent_cm = 0;
    int64_t range_at = 0;
    while (fgets(line, sizeof line, input)) {
        cJSON *event = cJSON_Parse(line);
        assert(event);
        const cJSON *data = field(event, "data");
        assert(cJSON_IsTrue(field(data, "synthetic")));
        const char *sensor = string(event, "sensor");
        if (!strcmp(sensor, "gps")) {
            time_t sec = (time_t)(number(data, "ts_ms") / 1000);
            struct tm utc;
            gmtime_r(&sec, &utc);
            char stamp[64], tpv[512];
            strftime(stamp, sizeof stamp, "%Y-%m-%dT%H:%M:%S.000Z", &utc);
            snprintf(tpv, sizeof tpv,
                     "{\"class\":\"TPV\",\"device\":\"/dev/"
                     "test\",\"mode\":3,\"time\":\"%s\",\"lat\":%.9f,\"lon\":%.9f}\n",
                     stamp, number(data, "latitude"), number(data, "longitude"));
            send_line(fd, tpv);
            fixes++;
            delay(1100);
            if (fixes == 3) {
                cJSON *pending = snapshot(status);
                const cJSON *publishing = field(pending, "publishing");
                assert(number(publishing, "queued_messages") > 0 &&
                       number(publishing, "gps_acked") == 0);
                assert(cJSON_IsTrue(field(field(pending, "gps"), "fix_valid")));
                cJSON_Delete(pending);
                stream(js, "SIM_DIRECT_RIDER2_GPS", "sim.direct.rider2.gps.batch");
            }
        } else if (!strcmp(sensor, "uwb")) {
            char range[128];
            snprintf(range, sizeof range, "P,01AA,%.2fcm\r\n", number(data, "distance_m") * 100);
            assert(sscanf(range, "P,01AA,%lfcm", &sent_cm) == 1);
            range_at = milliseconds();
            assert(write(uart, range, strlen(range)) == (ssize_t)strlen(range));
            ranges++;
        }
        cJSON_Delete(event);
    }
    fclose(input);
    assert(fixes >= 3 && ranges > 0);
    struct lora_packet packet = {
        .rider = 1, .session = 0x1234, .sequence = 1, .sent_ms = milliseconds()};
    char payload[LORA_PAYLOAD_MAX + 1];
    int length = lora_encode(payload, sizeof payload, &packet);
    assert(length > 0 && dprintf(radio, "+RCV=201,%d,%s,-40,10\r\n", length, payload) > 0);
    send_line(fd, "{\"class\":\"TPV\",\"device\":\"/dev/test\",\"mode\":1}\n");
    wait_for_no_fix(status, true);
    send_line(fd, "{\"class\":\"TPV\",\"device\":\"/dev/other\",\"mode\":1}\n");
    wait_for_no_fix(status, false);
    cleanup();
    assert(stream_stopped);
    close(fd);
    close(uart);
    atomic_store(&radio_done, true);
    pthread_join(module, NULL);
    close(radio);
    uint64_t delivered = messages(js, "SIM_DIRECT_RIDER2_GPS");
    assert(delivered >= (uint64_t)fixes && messages(js, "SIM_DIRECT_EVENTS") == 0);
    cJSON *event = snapshot(status);
    const cJSON *publishing = field(event, "publishing");
    assert(!strcmp(string(publishing, "uwb_forwarding"), "phone_only"));
    assert(!strcmp(string(publishing, "lora_forwarding"), "phone_only"));
    assert(!strcmp(string(publishing, "radar_forwarding"), "phone_only"));
    /* The GPS reading in the snapshot: a boolean fix flag, the test build's
     * synthetic label, and none of the retired fields. */
    const cJSON *gps = field(event, "gps");
    assert(cJSON_IsBool(field(gps, "fix_valid")) && cJSON_IsTrue(field(gps, "synthetic")));
    assert(!cJSON_GetObjectItem(gps, "row_id") && !cJSON_GetObjectItem(gps, "type") &&
           !cJSON_GetObjectItem(gps, "recorded_at_ms"));
    const cJSON *uwb = field(event, "uwb");
    assert(!strcmp(string(uwb, "peer_address"), "AA01"));
    assert(fabs(number(uwb, "distance_m") - sent_cm / 100.0) < 1e-9);
    assert(number(uwb, "received_at_ms") >= range_at &&
           number(uwb, "received_at_ms") <= number(event, "observed_at_ms"));
    assert(number(publishing, "dropped_messages") == 0 &&
           number(publishing, "queued_messages") == 0);
    assert(number(publishing, "gps_acked") == delivered);
    const cJSON *lora = field(event, "lora");
    assert(number(lora, "rider_id") == 2 && number(lora, "peer_rider_id") == 1);
    assert(!send_requested && number(lora, "sent_count") == 0 &&
           !cJSON_GetObjectItem(lora, "transmitted_at_ms"));
    assert(number(lora, "received_count") == 1 && cJSON_IsTrue(field(lora, "connected")));
    assert(number(lora, "sent_at_ms") == packet.sent_ms &&
           number(lora, "received_at_ms") >= packet.sent_ms);
    assert(!strcmp(string(field(event, "radar"), "status"), "disabled"));
    cJSON_Delete(event);
    const char *names[] = {"SIM_DIRECT_RIDER2_GPS", "SIM_DIRECT_EVENTS"};
    for (int i = 0; i < 2; i++)
        assert(js_DeleteStream(js, names[i], NULL, &error) == NATS_OK);
    jsCtx_Destroy(js);
    natsConnection_Destroy(nc);
    nats_Close();
    unlink(status);
    printf("PASS direct pipeline: %llu GPS messages after retry, no broker telemetry, UWB range, "
           "receive-only LoRa and disabled radar\n", (unsigned long long)delivered);
    return 0;
}
