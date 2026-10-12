#include "gps_bus.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void live_ack(jsCtx *js, natsMsg *msg, jsPubAck *ack, jsPubAckErr *error, void *closure) {
    (void)js;
    (void)ack;
    (void)closure;
    if (error)
        fprintf(stderr, "Live PubAck failed\n");
    natsMsg_Destroy(msg);
}
int gps_bus_configure(gps_bus *bus) {
    const char *rider = getenv("ARGOS_RIDER_ID");
    if (rider && strcmp(rider, "1") && strcmp(rider, "2"))
        return -1;
    bus->rider = rider && !strcmp(rider, "2") ? 2 : 1;
    return 0;
}
int gps_bus_connect(gps_bus *bus, int live) {
    if (bus->connection)
        return natsConnection_Status(bus->connection) == NATS_CONN_STATUS_CONNECTED ? 0 : -1;
    const char *url = getenv("NATS_URL"), *user = getenv("NATS_USER"),
               *password = getenv("NATS_PASSWORD");
    if (!url || !user || !password)
        return -1;
    natsOptions *options = NULL;
    char inbox[32], name[64];
    snprintf(inbox, sizeof inbox, "_INBOX.rider%d", bus->rider);
    snprintf(name, sizeof name, "argos-rider%d-gps-%s", bus->rider, live ? "live" : "matcher");
    jsOptions jsopts;
    jsOptions_Init(&jsopts);
    jsopts.Wait = 2000;
    jsopts.PublishAsync.MaxPending = 8;
    jsopts.PublishAsync.StallWait = 1;
    jsopts.PublishAsync.AckHandler = live_ack;
    int ok =
        natsOptions_Create(&options) == NATS_OK && natsOptions_SetURL(options, url) == NATS_OK &&
        natsOptions_SetUserInfo(options, user, password) == NATS_OK &&
        natsOptions_SetCustomInboxPrefix(options, inbox) == NATS_OK &&
        natsOptions_SetName(options, getenv("NATS_CONNECTION_NAME") ? getenv("NATS_CONNECTION_NAME")
                                                                    : name) == NATS_OK &&
        natsOptions_SetTimeout(options, 1000) == NATS_OK &&
        natsOptions_SetMaxReconnect(options, -1) == NATS_OK &&
        natsOptions_SetReconnectBufSize(options, 0) == NATS_OK &&
        natsConnection_Connect(&bus->connection, options) == NATS_OK &&
        natsConnection_JetStream(&bus->js, bus->connection, &jsopts) == NATS_OK;
    natsOptions_Destroy(options);
    if (!ok)
        gps_bus_close(bus);
    return ok ? 0 : -1;
}
void gps_bus_close(gps_bus *bus) {
    jsCtx_Destroy(bus->js);
    natsConnection_Destroy(bus->connection);
    bus->js = NULL;
    bus->connection = NULL;
}
