#define _POSIX_C_SOURCE 200809L
#include "argosctl.h"
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static long integer(const char *value, long min, long max) {
    if (!value || !*value)
        return -1;
    char *end;
    errno = 0;
    long number = strtol(value, &end, 10);
    return errno || *end || number < min || number > max ? -1 : number;
}

static int duration(const char *value) {
    char *end;
    errno = 0;
    long n = strtol(value, &end, 10);
    if (errno || n < 1 || n > 604800 || end == value || !*end || end[1])
        return -1;
    long multiplier = *end == 's'   ? 1
                      : *end == 'm' ? 60
                      : *end == 'h' ? 3600
                      : *end == 'd' ? 86400
                                    : 0;
    return multiplier && n * multiplier <= 604800 ? (int)(n * multiplier) : -1;
}

static bool path(char *dest, const char *source) {
    if (!source || source[0] != '/' || strlen(source) >= CTL_PATH_MAX - 128)
        return false;
    strcpy(dest, source);
    return true;
}

int main(int argc, char **argv) {
    ctl_context ctx = {.timeout_ms = 10000, .run = ctl_run, .errors = cJSON_CreateArray()};
    char device[256] = "unknown", command[128] = "";
    if (gethostname(device, sizeof device - 1) != 0)
        strcpy(device, "unknown");
    const char *home = getenv("HOME");
    bool valid_home = home && *home == '/' && strlen(home) < CTL_PATH_MAX - 128;
    if (valid_home)
        snprintf(ctx.root, sizeof ctx.root, "%s/argos-pi", home);
    const char *positionals[4] = {0};
    int count = 0, seconds = 300, limit = 50;
    bool log_option = false, help = false, version = false;
    const char *error = NULL;
    for (int i = 1; i < argc && !error; i++) {
        const char *arg = argv[i];
        if (!strcmp(arg, "--json"))
            continue;
        if (!strcmp(arg, "--help") || !strcmp(arg, "-h")) {
            help = true;
            continue;
        }
        if (!strcmp(arg, "--version")) {
            version = true;
            continue;
        }
        if (arg[0] == '-') {
            bool known = !strcmp(arg, "--timeout-ms") || !strcmp(arg, "--root") ||
                         !strcmp(arg, "--profile") || !strcmp(arg, "--since") ||
                         !strcmp(arg, "--limit");
            if (!known || i + 1 == argc) {
                error = "Unknown option or missing option value. Run argosctl --help.";
                break;
            }
            const char *value = argv[++i];
            if (!strcmp(arg, "--root")) {
                if (!path(ctx.root, value))
                    error = "--root must be an absolute path shorter than 3968 bytes.";
            } else if (!strcmp(arg, "--profile")) {
                if (strcmp(value, "pi0805") && strcmp(value, "pi2304") && strcmp(value, "pi2305"))
                    error = "--profile must be pi0805, pi2304 or pi2305.";
                else
                    ctx.profile = value;
            } else if (!strcmp(arg, "--timeout-ms")) {
                long n = integer(value, 100, 60000);
                if (n < 0)
                    error = "--timeout-ms must be an integer from 100 through 60000.";
                else
                    ctx.timeout_ms = (int)n;
            } else if (!strcmp(arg, "--since")) {
                seconds = duration(value);
                log_option = true;
                if (seconds < 0)
                    error = "--since must be a positive s/m/h/d duration of at most 7 days.";
            } else {
                long n = integer(value, 1, 1000);
                log_option = true;
                if (n < 0)
                    error = "--limit must be an integer from 1 through 1000.";
                else
                    limit = (int)n;
            }
        } else if (count < 4)
            positionals[count++] = arg;
        else
            error = "Too many command arguments.";
    }
    if (!error && help) {
        puts("argosctl 0.1.0 — read-only Argos Pi inspection (JSON by default)\n"
             "Commands:\n  status\n  doctor\n  sensors list\n  sensors latest gps|uwb|radar|lora\n"
             "  logs gpsd|gps|uwb|publisher|radar|lora [--since 5m] [--limit 50]\n  schema\n"
             "Options: --json --timeout-ms 10000 --root /path/to/argos-pi\n"
             "         --profile pi0805|pi2304|pi2305\n"
             "Exit: 0 collected (health may be degraded); 1 incomplete; 2 invalid arguments.\n"
             "Use the Mac launcher with --host for SSH over Tailscale.");
        cJSON_Delete(ctx.errors);
        return 0;
    }
    if (!error && version) {
        puts(ARGOSCTL_VERSION);
        cJSON_Delete(ctx.errors);
        return 0;
    }
    if (!error && !count)
        error = "A command is required. Run argosctl --help.";
    const char *first = count ? positionals[0] : "";
    bool is_schema = !strcmp(first, "schema") && count == 1;
    bool is_status = (!strcmp(first, "status") || !strcmp(first, "doctor")) && count == 1;
    bool is_list = !strcmp(first, "sensors") && count == 2 && !strcmp(positionals[1], "list");
    bool is_latest = !strcmp(first, "sensors") && count == 3 && !strcmp(positionals[1], "latest") &&
                     (!strcmp(positionals[2], "gps") || !strcmp(positionals[2], "uwb") ||
                      !strcmp(positionals[2], "radar") || !strcmp(positionals[2], "lora"));
    bool is_logs = !strcmp(first, "logs") && count == 2 && ctl_unit(positionals[1]);
    if (!error && !(is_schema || is_status || is_list || is_latest || is_logs))
        error = "Unknown command or invalid command arguments. Run argosctl schema --json.";
    if (!error && log_option && !is_logs)
        error = "--since and --limit are only valid for logs.";
    if (!error && !is_schema && !*ctx.root)
        error = "Set HOME to an absolute directory or supply --root.";
    snprintf(command, sizeof command, "%s",
             is_list     ? "sensors list"
             : is_latest ? "sensors latest"
                         : first);
    cJSON *data = NULL;
    int exit_code = 0;
    if (error) {
        ctl_error(&ctx, "arguments", "INVALID_ARGUMENT", error);
        exit_code = 2;
    } else {
        ctx.deadline_ms = ctl_monotonic_ms() + ctx.timeout_ms;
        if (is_schema)
            data = ctl_schema();
        else if (is_status)
            data = ctl_status(&ctx, !strcmp(first, "doctor"));
        else if (is_latest)
            data = ctl_latest(&ctx, positionals[2]);
        else if (is_logs)
            data = ctl_logs(&ctx, positionals[1], seconds, limit);
        else {
            data = ctl_inventory(&ctx);
            cJSON_AddItemToObject(data, "radar", ctl_latest(&ctx, "radar"));
        }
        if (cJSON_GetArraySize(ctx.errors))
            exit_code = 1;
    }
    cJSON *out = ctl_envelope(command, device, data, ctx.errors);
    char *json = cJSON_PrintUnformatted(out);
    if (!json) {
        cJSON_Delete(out);
        return 1;
    }
    puts(json);
    free(json);
    cJSON_Delete(out);
    return exit_code;
}
