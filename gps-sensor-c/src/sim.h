#pragma once
#include "gps_data.h"

// Reset the simulated ride. NULL selects a generated circle; otherwise load a
// finite JSON array of fixes from path. No GPS device or daemon is accessed.
// Returns 0 on success, -1 on error. All fixture rows are validated up front.
int prepare_sim(const char *path);

// Generate a valid fix at approximately 1 Hz on a repeating 250 m radius
// circle near Jamsil, traveling at 18 km/h. UTC comes from the system clock.
// With a fixture, preserve its values/timestamps and replay one row per second.
// Call prepare_sim first. Returns 0 on success, 1 at fixture EOF, -1 on error
// (including EINTR when a signal interrupts the wait). Not thread-safe.
int read_sim(gps_data_point *point);
void close_sim(void);
