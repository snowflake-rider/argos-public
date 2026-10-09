#pragma once
#include "gps_data.h"

/* Primary GPS reader (requires libgps). Reads only localhost GPSD; it never opens the USB device.
 * read_gpsd emits one sample per second, with invalid flags during outages.
 * GPSD reconnects automatically. Device is the exact GPSD source path. */
int prepare_gpsd_reader(const char *port, const char *device);
int read_gpsd(gps_data_point *point);
void close_gpsd_reader(void);

struct gps_data_t;
/* Converts a TPV update using libgps validity masks and finite-value checks. */
void gpsd_point_from_report(const struct gps_data_t *report, gps_data_point *point);
