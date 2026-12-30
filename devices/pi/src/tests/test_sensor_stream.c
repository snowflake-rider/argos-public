#define main direct_main
#include "../sensor_stream.c"
#undef main
#include <assert.h>
#include <fcntl.h>
#include <pb_encode.h>

/* A fake REYAX module on a PTY: answers AT queries from a settings table and
 * records the last AT+SEND payload. */
static struct {
    int fd;
    char address[16], last_send[300];
    int sends;
    atomic_int opens; /* "AT" probes: one per lora_link_open */
    atomic_bool done;
} module;
static void reply(const char *text) {
    dprintf(module.fd, "%s\r\n", text);
}
static void *fake_module(void *unused) {
    (void)unused;
    char line[512];
    size_t used = 0;
    while (!atomic_load(&module.done)) {
        char c;
        ssize_t n = read(module.fd, &c, 1);
        if (n != 1) {
            if (n < 0 && errno != EAGAIN && errno != EIO)
                break;
            pause_ms(5);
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
        if (!strcmp(line, "AT"))
            atomic_fetch_add(&module.opens, 1);
        if (!strcmp(line, "AT") || !strncmp(line, "AT+CPIN=", 8))
            reply("+OK");
        else if (!strncmp(line, "AT+SEND=", 8)) {
            snprintf(module.last_send, sizeof module.last_send, "%.299s", line + 8);
            module.sends++;
            reply("+OK");
        } else if (!strcmp(line, "AT+ADDRESS?")) {
            char r[48];
            snprintf(r, sizeof r, "+ADDRESS=%s", module.address);
            reply(r);
        } else if (!strncmp(line, "AT+ADDRESS=", 11)) {
            snprintf(module.address, sizeof module.address, "%.15s", line + 11);
            reply("+OK");
        } else if (!strcmp(line, "AT+NETWORKID?"))
            reply("+NETWORKID=6");
        else if (!strcmp(line, "AT+BAND?"))
            reply("+BAND=920900000");
        else if (!strcmp(line, "AT+PARAMETER?"))
            reply("+PARAMETER=9,7,1,4");
        else if (!strcmp(line, "AT+MODE?"))
            reply("+MODE=0");
        else
            reply("+ERR=4");
    }
    return NULL;
}
static int pty(char *slave, size_t size) {
    int fd = posix_openpt(O_RDWR | O_NOCTTY);
    assert(fd >= 0 && !grantpt(fd) && !unlockpt(fd));
    snprintf(slave, size, "%s", ptsname(fd));
    struct termios t;
    assert(!tcgetattr(fd, &t));
    cfmakeraw(&t);
    assert(!tcsetattr(fd, TCSANOW, &t));
    return fd;
}

int main(void) {
    static stream_state s = {.mutex = PTHREAD_MUTEX_INITIALIZER,
                             .rider = 2,
                             .push_fd = -1,
                             .device = "/dev/test",
                             .uwb_port = "/dev/uwb-test",
                             .host = "pi2304"};
    strcpy(s.session, "0123456789abcdef0123456789abcdef");
    snprintf(s.identity, sizeof s.identity, "r2-%s", s.session);
    gps_data_point point = {0};
    size_t a = 0, b = 0;
    /* The payload is the declared GpsBatch and nothing else: the same reading
     * encodes to the same bytes, and re-encoding the decoded batch gives them back. */
    char *first = raw_payload(&s, &point, &a), *next = raw_payload(&s, &point, &b);
    assert(first && next && a == b && !memcmp(first, next, a));
    argos_GpsBatch decoded;
    assert(!decode_gps_protobuf((uint8_t *)first, a, &decoded));
    uint8_t again[GPS_PROTOBUF_MAX_SIZE];
    pb_ostream_t out = pb_ostream_from_buffer(again, sizeof again);
    assert(pb_encode(&out, argos_GpsBatch_fields, &decoded));
    assert(out.bytes_written == a && !memcmp(again, first, a));
    assert(decoded.user_id == 2 && !strcmp(decoded.session_id, s.identity));
    assert(decoded.points_count == 1 && !decoded.points[0].has_position);
    free(first);
    free(next);
    cJSON *json = gps_payload(&s, &point, 1, 12345);
    assert(cJSON_IsNull(cJSON_GetObjectItem(json, "latitude")));
    assert(cJSON_IsNull(cJSON_GetObjectItem(json, "ts_ms")));
    assert(cJSON_IsFalse(cJSON_GetObjectItem(json, "synthetic")));
    assert(!strcmp(cJSON_GetObjectItem(json, "event_id")->valuestring,
                   "r2:0123456789abcdef0123456789abcdef:gps:1") &&
           cJSON_GetObjectItem(json, "sequence")->valueint == 1 &&
           cJSON_GetObjectItem(json, "received_at_ms")->valuedouble == 12345);
    /* Fields of retired designs are no longer sent. */
    const char *retired[] = {"schema_version", "type",     "source",
                             "row_id",         "inferred", "recorded_at_ms"};
    for (size_t i = 0; i < sizeof retired / sizeof *retired; i++)
        assert(!cJSON_GetObjectItem(json, retired[i]));
    cJSON_Delete(json);
    point = (gps_data_point){.position_valid = true,
                             .latitude_deg = 37.65,
                             .longitude_deg = 126.77,
                             .datetime_valid = true,
                             .year = 2026,
                             .month = 10,
                             .day = 11,
                             .hour = 10,
                             .minute = 0,
                             .second = 1.25};
    assert(point_time(&point) == 1791712801250LL);
    first = raw_payload(&s, &point, &a);
    assert(first);
    assert(!decode_gps_protobuf((uint8_t *)first, a, &decoded));
    assert(decoded.points[0].has_position && decoded.points[0].position.latitude_deg == 37.65);
    assert(decoded.points[0].has_datetime_utc && decoded.points[0].datetime_utc.second == 1.25);
    free(first);
    uwb_reading reading = {.peer_address = 0xAA01, .wire_address = 0x01AA, .distance_cm = 0};
    json = uwb_payload(&reading);
    assert(cJSON_GetArraySize(json) == 3 && !cJSON_GetObjectItem(json, "sequence"));
    assert(cJSON_GetObjectItem(json, "distance_m")->valuedouble == 0);
    assert(!strcmp(cJSON_GetObjectItem(json, "peer_address")->valuestring, "AA01"));
    cJSON_Delete(json);
    /* An unconfigured radar is reported as disabled, not as a lost link. */
    cJSON *rear = radar_receiver_snapshot();
    assert(!strcmp(cJSON_GetObjectItem(rear, "status")->valuestring, "disabled") &&
           cJSON_IsFalse(cJSON_GetObjectItem(rear, "connected")));
    cJSON_Delete(rear);
    assert(radar_address_valid("7C:E8:B1:D3:8B:4E") && !radar_address_valid("7C:E8:B1:D3:8B") &&
           !radar_address_valid("7C-E8-B1-D3-8B-4E"));
    /* A full queue keeps what is pending and counts what it refuses. */
    assert(!enqueue(&s, "first", strdup("original"), 8));
    for (int i = 1; i < QUEUE_CAP; i++)
        assert(!enqueue(&s, "gps", strdup("point"), 5));
    assert(enqueue(&s, "overflow", strdup("later"), 5) == -1);
    assert(s.dropped == 1 && s.count == QUEUE_CAP && !strcmp(s.queue[s.head].bytes, "original"));
    for (size_t i = 0; i < s.count; i++)
        free(s.queue[i].bytes);
    s.count = s.head = s.bytes = 0;
    assert(!enqueue(&s, "large", calloc(1, QUEUE_BYTES), QUEUE_BYTES));
    assert(enqueue(&s, "bytes-overflow", strdup("x"), 1) == -1);
    assert(s.count == 1 && s.bytes == QUEUE_BYTES);
    free(s.queue[0].bytes);
    /* Phone feed: only Tailscale or loopback targets, one self-describing datagram per reading. */
    static stream_state none = {.push_fd = -1};
    assert(!push_configure(&none, NULL, 0) && none.push_fd < 0);
    receive_phone_keepalives(&none);
    push(&none, "gps", NULL);
    push_radar(&none, NULL);
    push_lora(&none);
    assert(push_configure(&none, "192.168.1.20:8770", 0) == -1 &&
           push_configure(&none, "8.8.8.8:8770", 0) == -1);
    assert(push_configure(&none, "100.64.10.5", 0) == -1 &&
           push_configure(&none, "100.64.10.5:0", 0) == -1);
    assert(push_configure(&none, "100.128.0.1:8770", 0) == -1 &&
           push_configure(&none, "phone.ts.net:8770", 0) == -1);
    assert(!push_configure(&none, "100.64.10.5:8770", 0) && none.push_fd >= 0);
    close(none.push_fd);
    int receiver = socket(AF_INET, SOCK_DGRAM, 0);
    assert(receiver >= 0);
    struct sockaddr_in local = {.sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    socklen_t size = sizeof local;
    assert(!bind(receiver, (struct sockaddr *)&local, sizeof local) &&
           !getsockname(receiver, (struct sockaddr *)&local, &size));
    struct timeval wait = {.tv_sec = 2};
    setsockopt(receiver, SOL_SOCKET, SO_RCVTIMEO, &wait, sizeof wait);
    char target[32], datagram[2048];
    snprintf(target, sizeof target, "127.0.0.1:%u", ntohs(local.sin_port));
    assert(!push_configure(&s, target, 0));
    struct sockaddr_in source;
    socklen_t source_size = sizeof source;
    assert(!getsockname(s.push_fd, (struct sockaddr *)&source, &source_size));
    uint16_t source_port = ntohs(source.sin_port);
    assert(source_port != 0);
    static stream_state occupied;
    assert(push_configure(&occupied, "127.0.0.1:8770", source_port) == -2 &&
           occupied.push_fd == -1 && errno == EADDRINUSE);
    source.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    /* A phone connection may use a different local port than the old listener. */
    int phone = socket(AF_INET, SOCK_DGRAM, 0);
    assert(phone >= 0);
    struct sockaddr_in phone_address = {.sin_family = AF_INET,
                                         .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    size = sizeof phone_address;
    assert(!bind(phone, (struct sockaddr *)&phone_address, sizeof phone_address) &&
           !getsockname(phone, (struct sockaddr *)&phone_address, &size));
    setsockopt(phone, SOL_SOCKET, SO_RCVTIMEO, &wait, sizeof wait);
    int foreign = socket(AF_INET, SOCK_DGRAM, 0);
    assert(foreign >= 0);
    struct sockaddr_in foreign_address = {.sin_family = AF_INET};
    assert(inet_pton(AF_INET, "127.0.0.2", &foreign_address.sin_addr) == 1 &&
           !bind(foreign, (struct sockaddr *)&foreign_address, sizeof foreign_address));
    /* Empty, nonzero, overlong and unknown-IP packets cannot select a port,
     * redirect the IP, alter identity, or cause an application response. */
    assert(sendto(phone, "", 0, 0, (struct sockaddr *)&source, sizeof source) == 0);
    assert(sendto(phone, "k", 1, 0, (struct sockaddr *)&source, sizeof source) == 1);
    assert(sendto(phone, "\0\0", 2, 0, (struct sockaddr *)&source, sizeof source) == 2);
    char untrusted[4096] = "{\"device\":\"foreign\",\"rider_id\":1,\"target\":\"8.8.8.8:8770\"}";
    assert(sendto(phone, untrusted, sizeof untrusted, 0,
                  (struct sockaddr *)&source, sizeof source) == sizeof untrusted);
    assert(sendto(foreign, "\0", 1, 0, (struct sockaddr *)&source, sizeof source) == 1);
    struct sockaddr_in destination = s.push_to;
    receive_phone_keepalives(&s);
    assert(atomic_load(&s.push_port) == local.sin_port &&
           !memcmp(&s.push_to, &destination, sizeof destination) && s.rider == 2 &&
           !strcmp(s.host, "pi2304") && !atomic_load(&s.push_sent));
    assert(recv(phone, datagram, sizeof datagram, MSG_DONTWAIT) < 0 &&
           (errno == EAGAIN || errno == EWOULDBLOCK));
    assert(recv(s.push_fd, datagram, sizeof datagram, MSG_DONTWAIT) < 0 &&
           (errno == EAGAIN || errno == EWOULDBLOCK));
    /* A single drain cannot spend unbounded work on inbound traffic. */
    for (unsigned n = 0; n <= PHONE_DRAIN_LIMIT; n++)
        assert(sendto(receiver, "k", 1, 0, (struct sockaddr *)&source, sizeof source) == 1);
    receive_phone_keepalives(&s);
    assert(recv(s.push_fd, datagram, sizeof datagram, MSG_DONTWAIT) == 1);
    assert(recv(s.push_fd, datagram, sizeof datagram, MSG_DONTWAIT) < 0 &&
           (errno == EAGAIN || errno == EWOULDBLOCK));
    cJSON *frame = cJSON_Parse(
        "{\"schema_version\":1,\"source\":\"rear-radar\",\"status\":\"ok\",\"connected\":true,"
        "\"stale\":false,\"radar_present\":true,\"age_seconds\":0.1,\"sequence\":9,\"warning\":"
        "\"SAFE\",\"target_count\":0,"
        "\"targets\":[],\"device_address\":\"AA:BB\",\"last_error\":\"private\",\"frames_"
        "received\":3}");
    cJSON *targets = cJSON_GetObjectItem(frame, "targets");
    for (int i = 0; i < 10; i++)
        cJSON_AddItemToArray(targets,
                             cJSON_Parse("{\"distance_m\":42,\"speed_kmh\":35,\"angle_deg\":-12,"
                                         "\"direction\":1,\"snr\":120,\"ttc_seconds\":4.32}"));
    push_radar(&s, frame);
    cJSON_Delete(frame);
    struct sockaddr_in sender;
    socklen_t sender_size = sizeof sender;
    ssize_t got = recvfrom(receiver, datagram, sizeof datagram - 1, 0,
                           (struct sockaddr *)&sender, &sender_size);
    assert(got > 0 && got <= 1252);
    assert(sender.sin_addr.s_addr == htonl(INADDR_LOOPBACK) &&
           ntohs(sender.sin_port) == source_port);
    char unused[16];
    assert(recv(foreign, unused, sizeof unused, MSG_DONTWAIT) < 0 &&
           (errno == EAGAIN || errno == EWOULDBLOCK));
    assert(recv(phone, unused, sizeof unused, MSG_DONTWAIT) < 0 &&
           (errno == EAGAIN || errno == EWOULDBLOCK));
    datagram[got] = 0;
    assert(!strstr(datagram, "private") && !strstr(datagram, "AA:BB"));
    json = cJSON_Parse(datagram);
    assert(cJSON_GetObjectItem(json, "v")->valueint == 1 &&
           !strcmp(cJSON_GetObjectItem(json, "kind")->valuestring, "radar"));
    assert(!strcmp(cJSON_GetObjectItem(json, "device")->valuestring, "pi2304") &&
           cJSON_GetObjectItem(json, "rider_id")->valueint == 2);
    assert(cJSON_GetObjectItem(json, "seq")->valueint == 1 &&
           cJSON_GetObjectItem(json, "sent_at_ms")->valuedouble > 0);
    assert(cJSON_GetArraySize(cJSON_GetObjectItem(cJSON_GetObjectItem(json, "body"), "targets")) ==
           10);
    cJSON_Delete(json);
    /* Before a keepalive, legacy listeners still get the configured port.
     * A valid keepalive changes only the return port to this phone's socket. */
    assert(sendto(phone, "\0", 1, 0, (struct sockaddr *)&source, sizeof source) == 1);
    receive_phone_keepalives(&s);
    assert(atomic_load(&s.push_port) == phone_address.sin_port &&
           !memcmp(&s.push_to, &destination, sizeof destination) && s.rider == 2 &&
           !strcmp(s.host, "pi2304") && atomic_load(&s.push_sent) == 1);
    /* Neither a different IP nor an overlong zero-prefix packet can steal it. */
    assert(sendto(foreign, "\0", 1, 0, (struct sockaddr *)&source, sizeof source) == 1);
    assert(sendto(receiver, "\0\0", 2, 0, (struct sockaddr *)&source, sizeof source) == 2);
    receive_phone_keepalives(&s);
    assert(atomic_load(&s.push_port) == phone_address.sin_port);
    json = gps_payload(&s, &point, 4, 12345);
    push(&s, "gps", json);
    cJSON_Delete(json);
    got = recvfrom(phone, datagram, sizeof datagram - 1, 0,
                    (struct sockaddr *)&sender, &sender_size);
    assert(got > 0 && got <= 1200);
    assert(sender.sin_addr.s_addr == htonl(INADDR_LOOPBACK) &&
           ntohs(sender.sin_port) == source_port);
    assert(recv(receiver, unused, sizeof unused, MSG_DONTWAIT) < 0 &&
           (errno == EAGAIN || errno == EWOULDBLOCK));
    assert(recv(foreign, unused, sizeof unused, MSG_DONTWAIT) < 0 &&
           (errno == EAGAIN || errno == EWOULDBLOCK));
    datagram[got] = 0;
    json = cJSON_Parse(datagram);
    assert(cJSON_GetObjectItem(json, "seq")->valueint == 2 &&
           cJSON_IsTrue(cJSON_GetObjectItem(cJSON_GetObjectItem(json, "body"), "fix_valid")));
    /* The status snapshot holds the same reading as the datagram body, with
     * fix_valid as a boolean in both. */
    char status_file[] = "/tmp/argos-stream-status.XXXXXX", status_text[8192];
    int status_fd = mkstemp(status_file);
    assert(status_fd >= 0);
    close(status_fd);
    s.status_path = status_file;
    s.gps = gps_payload(&s, &point, 4, 12345);
    write_status(&s);
    status_fd = open(status_file, O_RDONLY);
    assert(status_fd >= 0);
    ssize_t status_bytes = read(status_fd, status_text, sizeof status_text - 1);
    close(status_fd);
    unlink(status_file);
    assert(status_bytes > 0);
    status_text[status_bytes] = 0;
    cJSON *written = cJSON_Parse(status_text);
    assert(cJSON_IsTrue(cJSON_GetObjectItem(cJSON_GetObjectItem(written, "gps"), "fix_valid")) &&
           cJSON_Compare(cJSON_GetObjectItem(written, "gps"), cJSON_GetObjectItem(json, "body"),
                         true));
    cJSON_Delete(written);
    cJSON_Delete(s.gps);
    s.gps = NULL;
    cJSON_Delete(json);
    /* A receiver that reports without a fix is still shown to the phone as present. */
    gps_data_point indoors = {
        .receiver_reporting = true, .receiver_age_valid = true, .receiver_age_ms = 123};
    json = gps_payload(&s, &indoors, 5, 12345);
    assert(cJSON_IsFalse(cJSON_GetObjectItem(json, "fix_valid")) &&
           cJSON_IsTrue(cJSON_GetObjectItem(json, "receiver_reporting")) &&
           cJSON_GetNumberValue(cJSON_GetObjectItem(json, "receiver_age_ms")) == 123);
    cJSON_Delete(json);
    indoors.receiver_reporting = false;
    indoors.receiver_age_ms = 65000;
    json = gps_payload(&s, &indoors, 6, 12345);
    assert(cJSON_IsFalse(cJSON_GetObjectItem(json, "receiver_reporting")) &&
           cJSON_GetNumberValue(cJSON_GetObjectItem(json, "receiver_age_ms")) == 65000);
    cJSON_Delete(json);
    gps_data_point unseen = {0};
    json = gps_payload(&s, &unseen, 7, 12345);
    assert(cJSON_IsFalse(cJSON_GetObjectItem(json, "receiver_reporting")) &&
           cJSON_IsNull(cJSON_GetObjectItem(json, "receiver_age_ms")));
    cJSON_Delete(json);
    /* The phone's LoRa body keeps the peer's reachability and position only. */
    s.lora = cJSON_Parse("{\"schema_version\":1,\"rider_id\":2,\"transport\":\"lora\","
                         "\"connected\":true,\"sent_count\":9,"
                         "\"received_at_ms\":5,\"sent_at_ms\":4,\"rssi_dbm\":-40,\"snr_reported\":"
                         "10,\"fix_valid\":true,"
                         "\"latitude\":37.65,\"longitude\":126.77,\"fix_at_ms\":3}");
    push_lora(&s);
    cJSON_Delete(s.lora);
    s.lora = NULL;
    push_lora(&s);
    got = recv(phone, datagram, sizeof datagram - 1, 0);
    assert(got > 0);
    datagram[got] = 0;
    json = cJSON_Parse(datagram);
    cJSON *link = cJSON_GetObjectItem(json, "body");
    assert(!strcmp(cJSON_GetObjectItem(json, "kind")->valuestring, "lora") &&
           cJSON_GetArraySize(link) == 6);
    assert(cJSON_IsTrue(cJSON_GetObjectItem(link, "connected")) &&
           cJSON_GetObjectItem(link, "latitude")->valuedouble == 37.65);
    assert(!cJSON_GetObjectItem(link, "sent_count") && !cJSON_GetObjectItem(link, "rssi_dbm"));
    cJSON_Delete(json);
    close(foreign);
    close(phone);
    close(receiver);
    close(s.push_fd);
    assert(atomic_load(&s.push_sent) == 3 && !atomic_load(&s.push_failed));
    /* LoRa in-process against a fake module. The link is one-way: rider 1
     * configures the radio and sends its report; rider 2 configures it and only
     * listens. Nothing is acknowledged, and a module reset is reported. */
    char slave[64], keyfile[] = "/tmp/argos-lora-key.XXXXXX";
    module.fd = pty(slave, sizeof slave);
    strcpy(module.address, "999");
    int key = mkstemp(keyfile);
    assert(key >= 0);
    /* Generate the deterministic 32-byte test key from two hex alphabets. */
    char digits[33];
    for (unsigned i = 0; i < 32; ++i)
        assert(snprintf(digits + i, 2, "%X", i % 16) == 1);
    assert(write(key, digits, 32) == 32);
    close(key);
    pthread_t radio;
    assert(!pthread_create(&radio, NULL, fake_module, NULL));
    lora_link radio_link;
    char reason[128];
    assert(lora_link_open(&radio_link, "/nonexistent-lora", 1, keyfile, &stopping, reason,
                          sizeof reason) == -1 &&
           strstr(reason, "busy"));
    assert(!lora_link_open(&radio_link, slave, 1, keyfile, &stopping, reason, sizeof reason));
    assert(!strcmp(module.address, "201") && radio_link.peer_address == 202);
    for (int i = 0; i < 40 && !module.sends; i++)
        assert(!lora_link_step(&radio_link, NULL, 0));
    assert(module.sends == 1 && strstr(module.last_send, "202,") &&
           strstr(module.last_send, "AG1,G,1,") && strstr(module.last_send, ",0,-,-"));
    cJSON *sender_status = lora_link_status(&radio_link);
    assert(cJSON_GetObjectItem(sender_status, "transmitted_at_ms")->valuedouble > 0 &&
           cJSON_IsFalse(cJSON_GetObjectItem(sender_status, "connected")));
    cJSON_Delete(sender_status);
    reply("+RESET");
    int step = 0;
    for (int i = 0; i < 40 && !step; i++)
        step = lora_link_step(&radio_link, NULL, 0);
    assert(step == -1);
    lora_link_close(&radio_link);
    /* Rider 2 takes in rider 1's report and never sends anything itself. */
    assert(!lora_link_open(&radio_link, slave, 2, keyfile, &stopping, reason, sizeof reason));
    assert(!strcmp(module.address, "202") && radio_link.peer_address == 201);
    struct lora_packet report = {
        .rider = 1, .session = 0x1234, .sequence = 1, .sent_ms = milliseconds()};
    char payload[LORA_PAYLOAD_MAX + 1], frame_line[400];
    int length = lora_encode(payload, sizeof payload, &report);
    assert(length > 0);
    snprintf(frame_line, sizeof frame_line, "+RCV=201,%d,%s,-40,10", length, payload);
    reply(frame_line);
    for (int i = 0; i < 30; i++)
        assert(!lora_link_step(&radio_link, NULL, 0));
    cJSON *radio_status = lora_link_status(&radio_link);
    assert(cJSON_IsTrue(cJSON_GetObjectItem(radio_status, "connected")) &&
           cJSON_GetObjectItem(radio_status, "received_count")->valueint == 1 &&
           cJSON_GetObjectItem(radio_status, "sent_count")->valueint == 0 &&
           !cJSON_GetObjectItem(radio_status, "transmitted_at_ms"));
    assert(cJSON_GetObjectItem(radio_status, "rssi_dbm")->valueint == -40 &&
           cJSON_IsFalse(cJSON_GetObjectItem(radio_status, "fix_valid")));
    assert(!cJSON_GetObjectItem(radio_status, "ack_count") &&
           !cJSON_GetObjectItem(radio_status, "delivery_confirmed"));
    cJSON_Delete(radio_status);
    assert(module.sends == 1);
    lora_link_close(&radio_link);
    /* In the stream LoRa is optional: its thread configures the radio itself,
     * and a module reset reconfigures it instead of stopping the stream. */
    s.lora_port = slave;
    s.lora_key = keyfile;
    s.rider = 1;
    atomic_store(&module.opens, 0);
    pthread_t lora_thread;
    assert(!pthread_create(&lora_thread, NULL, read_lora, &s));
    for (int i = 0; i < 500 && atomic_load(&module.opens) < 1; i++)
        pause_ms(10);
    pause_ms(1500);
    reply("+RESET");
    for (int i = 0; i < 1000 && atomic_load(&module.opens) < 2; i++)
        pause_ms(10);
    assert(atomic_load(&module.opens) == 2 && !atomic_load(&exit_status) &&
           !atomic_load(&stopping));
    atomic_store(&stopping, true);
    pthread_join(lora_thread, NULL);
    atomic_store(&stopping, false);
    pthread_mutex_lock(&s.mutex);
    assert(s.lora && cJSON_GetObjectItem(s.lora, "rider_id")->valueint == 1);
    cJSON_Delete(s.lora);
    s.lora = NULL;
    pthread_mutex_unlock(&s.mutex);
    atomic_store(&module.done, true);
    pthread_join(radio, NULL);
    close(module.fd);
    unlink(keyfile);

    /* UWB is optional. The reader opens the port itself; a read error reopens
     * it and reading continues. Two PTYs stand in for the adapter before and
     * after it re-enumerates. Opening flushes the port, so each line is
     * written until the reader has taken it. */
    char second[64];
    int before = pty(slave, sizeof slave), after = pty(second, sizeof second);
    s.uwb_port = slave;
    s.peer = 0xAA01;
    pthread_t uwb;
    assert(!pthread_create(&uwb, NULL, read_uwb, &s));
    double distance = 0;
    for (int i = 0; i < 300 && distance != 2.5; i++) {
        assert(write(before, "P0,01AA,250cm\n", 14) == 14);
        pause_ms(10);
        pthread_mutex_lock(&s.mutex);
        if (s.uwb)
            distance = cJSON_GetObjectItem(s.uwb, "distance_m")->valuedouble;
        pthread_mutex_unlock(&s.mutex);
    }
    assert(distance == 2.5 && !cJSON_GetObjectItem(s.uwb, "sequence"));
    s.uwb_port = second;
    close(before);
    for (int i = 0; i < 300 && distance != 3.1; i++) {
        (void)!write(after, "P0,01AA,310cm\n", 14);
        pause_ms(10);
        pthread_mutex_lock(&s.mutex);
        distance = cJSON_GetObjectItem(s.uwb, "distance_m")->valuedouble;
        pthread_mutex_unlock(&s.mutex);
    }
    assert(distance == 3.1);
    /* A port that stays gone is retried for as long as the stream runs; it
     * never stops the stream. */
    close(after);
    pause_ms(1500);
    assert(!atomic_load(&exit_status) && !atomic_load(&stopping));
    atomic_store(&stopping, true);
    pthread_join(uwb, NULL);
    cJSON_Delete(s.uwb);

    puts(
        "PASS direct stream: protobuf contracts, payload is only the declared GpsBatch, real GPS "
        "time, UWB zero "
        "range, phone-only LoRa body, bounded RAM overflow preserves pending bytes, Tailscale-only "
        "phone datagrams, disabled radar, one-way LoRa (rider 1 sends, rider 2 listens, no ACK), LoRa reopen after module reset, UWB "
        "without sequence, UWB reopen after read error, a missing UWB port never stops the stream");
    return 0;
}
