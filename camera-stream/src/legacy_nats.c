/* Optional Core NATS compatibility publisher; never linked by default. */
#ifdef ARGOS_ENABLE_LEGACY_NATS
#define _POSIX_C_SOURCE 200809L
#include "transport.h"
#include "nats.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
static natsConnection *connection;
static char subject[160];
static uint64_t clock_ns(void) {
    struct timespec now; clock_gettime(CLOCK_MONOTONIC, &now);
    return (uint64_t)now.tv_sec * 1000000000 + (uint64_t)now.tv_nsec;
}
static int64_t offset;
int legacy_nats_open(const char *url, const char *run) {
    if (natsConnection_ConnectTo(&connection, url) != NATS_OK) return -1;
    snprintf(subject, sizeof(subject), "argos.camera.test.%s.clock", run);
    natsMsg *reply = NULL;
    uint64_t before = clock_ns();
    if (natsConnection_Request(&reply, connection, subject, NULL, 0, 3000) != NATS_OK) {
        legacy_nats_close(); return -1;
    }
    char stamp[64]; int size = natsMsg_GetDataLength(reply);
    if (size < 1 || size >= (int)sizeof(stamp)) { natsMsg_Destroy(reply); legacy_nats_close(); return -1; }
    memcpy(stamp, natsMsg_GetData(reply), (size_t)size); stamp[size] = 0;
    char *end; long long remote = strtoll(stamp, &end, 10);
    natsMsg_Destroy(reply);
    if (*end) { legacy_nats_close(); return -1; }
    offset = remote - (int64_t)(before + (clock_ns()-before)/2);
    snprintf(subject, sizeof(subject), "argos.camera.test.%s.frame", run);
    return 0;
}
int legacy_nats_frame(const unsigned char *jpeg, size_t length, uint64_t sequence) {
    if (length + 24 > (size_t)natsConnection_GetMaxPayload(connection)) return -1;
    unsigned char *payload = malloc(length+24);
    if (!payload) return -1;
    uint64_t values[] = {sequence, clock_ns(), (uint64_t)offset};
    for (int n=0; n<3; ++n) for (int i=0; i<8; ++i)
        payload[n*8+i] = (unsigned char)(values[n] >> (56-8*i));
    memcpy(payload+24, jpeg, length);
    natsStatus result = natsConnection_Publish(connection, subject, payload, (int)(length+24));
    free(payload);
    if (result == NATS_OK) result = natsConnection_FlushTimeout(connection, 2000);
    return result == NATS_OK ? 0 : -1;
}
int legacy_nats_close(void) { natsConnection_Destroy(connection); connection = NULL; nats_Close(); return 0; }
#endif
