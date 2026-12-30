#ifndef ARGOS_WATCHDOG_POLICY_H
#define ARGOS_WATCHDOG_POLICY_H

#include "cJSON.h"
#include <stdbool.h>
#include <stdint.h>

#define WD_MAX_ACTIONS 8

typedef enum { WD_RESTART, WD_RELOAD } wd_operation;

typedef struct {
    wd_operation operation;
    char unit[128];
    char reason[160];
} wd_action;

/* Pure decision step: reads one `argosctl status` envelope, updates the
 * per-problem counters in `state`, and returns the recovery actions due now.
 * `now_ms` is a monotonic clock; a value below a stored one means a reboot. */
int wd_decide(const cJSON *status, cJSON *state, int64_t now_ms, wd_action *out, int max);

#endif
