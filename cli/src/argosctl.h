#ifndef ARGOSCTL_H
#define ARGOSCTL_H

#include "cJSON.h"
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define ARGOSCTL_VERSION "0.1.0"
#define CTL_PATH_MAX 4096
#define CTL_OUTPUT_MAX (1024 * 1024)

typedef struct {
    char *text;
    int exit_code;
    bool timed_out, overflow;
} ctl_process;

typedef ctl_process (*ctl_runner)(const char *const *, int, size_t);

typedef struct {
    char root[CTL_PATH_MAX], outbox[CTL_PATH_MAX];
    const char *profile;
    int timeout_ms;
    int64_t deadline_ms;
    ctl_runner run;
    cJSON *errors;
} ctl_context;

int64_t ctl_monotonic_ms(void);
int64_t ctl_wall_ms(void);
ctl_process ctl_run(const char *const *argv, int timeout_ms, size_t max_bytes);
void ctl_error(ctl_context *ctx, const char *component, const char *code, const char *message);
cJSON *ctl_schema(void);
cJSON *ctl_services(ctl_context *ctx);
cJSON *ctl_inventory(ctl_context *ctx);
cJSON *ctl_latest(ctl_context *ctx, const char *sensor);
cJSON *ctl_status(ctl_context *ctx, bool doctor);
cJSON *ctl_logs(ctl_context *ctx, const char *component, int seconds, int limit);
const char *ctl_unit(const char *component);
cJSON *ctl_envelope(const char *command, const char *device, cJSON *data, cJSON *errors);

#endif
