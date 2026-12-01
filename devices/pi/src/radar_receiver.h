#ifndef ARGOS_RADAR_RECEIVER_H
#define ARGOS_RADAR_RECEIVER_H
/* Address-pinned BlueZ NUS receiver for the LD2451 rear radar, run on one
 * thread of the sensor stream. The radar is optional: it reconnects on its
 * own and never stops the stream. */
#include "cJSON.h"
#include <stdatomic.h>
#include <stdbool.h>

/* XX:XX:XX:XX:XX:XX, hexadecimal. */
bool radar_address_valid(const char *address);
/* Runs on the calling thread until *stop is set. BlueZ that is unavailable at
 * start is retried every 5 s. */
void radar_receiver_run(const char *address, const atomic_bool *stop);
/* Thread-safe snapshot. status is "disabled" until radar_receiver_run starts. */
cJSON *radar_receiver_snapshot(void);

#endif
