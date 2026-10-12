#pragma once
#include <nats.h>

typedef struct {
    int rider;
    natsConnection *connection;
    jsCtx *js;
} gps_bus;
int gps_bus_configure(gps_bus *bus);
int gps_bus_connect(gps_bus *bus, int live);
void gps_bus_close(gps_bus *bus);
