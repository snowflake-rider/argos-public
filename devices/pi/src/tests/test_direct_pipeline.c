/* Native test harness: fake GPSD, PTY UWB and PTY LoRa module, disposable JetStream.
 * The test runtime is compiled for sim.direct.* and synthetic=true only. */
#define _GNU_SOURCE
#include <nats.h>
#include "cJSON.h"
#include <assert.h>
#include <fcntl.h>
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
static void delay(int ms) {
    struct timespec t = {ms / 1000, (ms % 1000) * 1000000};
    nanosleep(&t, NULL);
}
static void cleanup(void) {
    if (child > 0) {
        kill(child, SIGTERM);
        waitpid(child, NULL, 0);
        child = -1;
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
/* Answers the UWB start check: "+++" enters AT mode, "AT+EXIT" resumes ranging. */
static void *fake_uwb(void *arg) {
    int fd = *(int *)arg;
    char seen[64];
    size_t used = 0;
    while (!atomic_load(&radio_done)) {
        char c;
        ssize_t n = read(fd, &c, 1);
        if (n != 1) {
            delay(5);
            continue;
        }
        if (used == sizeof seen - 1)
            used = 0;
        seen[used++] = c;
        seen[used] = 0;
        if (strstr(seen, "+++")) {
            dprintf(fd, "AT_MODE\r\n");
            used = 0;
        } else if (strstr(seen, "AT+EXIT")) {
            dprintf(fd, "OK\r\n");
            used = 0;
        }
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
    atexit(cleanup);
    signal(SIGPIPE, SIG_IGN);
    setenv("NATS_URL", url, 1);
    setenv("NATS_USER", "", 1);
    setenv("NATS_PASSWORD", "", 1);
    setenv("ARGOS_RIDER_ID", "2", 1);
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
    char key[] = "/tmp/argos-pipeline-key.XXXXXX";
    int kf = mkstemp(key);
    assert(kf >= 0 && write(kf, "0123456789ABCDEF0123456789ABCDEF", 32) == 32);
    close(kf);
    setenv("LORA_KEY_FILE", key, 1);
    pthread_t module;
    assert(!pthread_create(&module, NULL, fake_lora, &radio));
    pthread_t ranger;
    assert(!pthread_create(&ranger, NULL, fake_uwb, &uart));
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
    while (fgets(line, sizeof line, input)) {
        cJSON *event = cJSON_Parse(line);
        assert(event);
        cJSON *data = cJSON_GetObjectItem(event, "data");
        assert(cJSON_IsTrue(cJSON_GetObjectItem(data, "synthetic")));
        const char *sensor = cJSON_GetObjectItem(event, "sensor")->valuestring;
        if (!strcmp(sensor, "gps")) {
            time_t sec = (time_t)(cJSON_GetObjectItem(data, "ts_ms")->valuedouble / 1000);
            struct tm utc;
            gmtime_r(&sec, &utc);
            char stamp[64], tpv[512];
            strftime(stamp, sizeof stamp, "%Y-%m-%dT%H:%M:%S.000Z", &utc);
            snprintf(tpv, sizeof tpv,
                     "{\"class\":\"TPV\",\"device\":\"/dev/"
                     "test\",\"mode\":3,\"time\":\"%s\",\"lat\":%.9f,\"lon\":%.9f}\n",
                     stamp, cJSON_GetObjectItem(data, "latitude")->valuedouble,
                     cJSON_GetObjectItem(data, "longitude")->valuedouble);
            send_line(fd, tpv);
            fixes++;
            delay(1100);
            if (fixes == 3)
                stream(js, "SIM_DIRECT_RIDER2_GPS", "sim.direct.rider2.gps.batch");
        } else if (!strcmp(sensor, "uwb")) {
            char range[128];
            snprintf(range, sizeof range, "P,01AA,%.2fcm\r\n",
                     cJSON_GetObjectItem(data, "distance_m")->valuedouble * 100);
            assert(write(uart, range, strlen(range)) == (ssize_t)strlen(range));
            ranges++;
        }
        cJSON_Delete(event);
    }
    fclose(input);
    delay(3000);
    assert(messages(js, "SIM_DIRECT_RIDER2_GPS") >= (uint64_t)fixes);
    /* Only GPS is published: the stream that accepts any telemetry stays empty. */
    assert(ranges > 0 && messages(js, "SIM_DIRECT_EVENTS") == 0);
    printf("PASS direct pipeline: GPS=%llu, no telemetry on JetStream; retry survived missing raw "
           "stream\n",
           (unsigned long long)messages(js, "SIM_DIRECT_RIDER2_GPS"));
    cleanup();
    close(fd);
    close(uart);
    atomic_store(&radio_done, true);
    pthread_join(module, NULL);
    pthread_join(ranger, NULL);
    close(radio);
    unlink(key);
    FILE *f = fopen(status, "r");
    assert(f);
    size_t bytes = fread(line, 1, sizeof line - 1, f);
    fclose(f);
    line[bytes] = 0;
    cJSON *event = cJSON_Parse(line);
    assert(event);
    cJSON *publishing = cJSON_GetObjectItem(event, "publishing");
    assert(!strcmp(cJSON_GetObjectItem(publishing, "uwb_forwarding")->valuestring, "phone_only"));
    assert(!strcmp(cJSON_GetObjectItem(publishing, "lora_forwarding")->valuestring, "phone_only"));
    assert(!strcmp(cJSON_GetObjectItem(publishing, "radar_forwarding")->valuestring, "phone_only"));
    /* The GPS reading in the snapshot: a boolean fix flag, the test build's
     * synthetic label, and none of the retired fields. */
    cJSON *gps = cJSON_GetObjectItem(event, "gps");
    assert(cJSON_IsBool(cJSON_GetObjectItem(gps, "fix_valid")) &&
           cJSON_IsTrue(cJSON_GetObjectItem(gps, "synthetic")));
    assert(!cJSON_GetObjectItem(gps, "row_id") && !cJSON_GetObjectItem(gps, "type") &&
           !cJSON_GetObjectItem(gps, "recorded_at_ms"));
    cJSON *uwb = cJSON_GetObjectItem(event, "uwb");
    assert(cJSON_GetObjectItem(uwb, "sequence")->valueint == ranges);
    assert(!strcmp(cJSON_GetObjectItem(uwb, "peer_address")->valuestring, "AA01"));
    assert(cJSON_GetObjectItem(publishing, "dropped_messages")->valuedouble == 0);
    assert(cJSON_GetObjectItem(publishing, "queued_messages")->valuedouble == 0);
    /* LoRa and radar now share this snapshot; no radar is configured here. */
    cJSON *lora = cJSON_GetObjectItem(event, "lora");
    assert(cJSON_GetObjectItem(lora, "rider_id")->valueint == 2 &&
           cJSON_GetObjectItem(lora, "sent_count")->valueint > 0);
    assert(!strcmp(cJSON_GetObjectItem(cJSON_GetObjectItem(event, "radar"), "status")->valuestring,
                   "disabled"));
    cJSON_Delete(event);
    const char *names[] = {"SIM_DIRECT_RIDER2_GPS", "SIM_DIRECT_EVENTS"};
    for (int i = 0; i < 2; i++)
        assert(js_DeleteStream(js, names[i], NULL, &error) == NATS_OK);
    jsCtx_Destroy(js);
    natsConnection_Destroy(nc);
    nats_Close();
    unlink(status);
    return 0;
}
