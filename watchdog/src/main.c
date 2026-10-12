/* One recovery pass, meant to be started by argos-watchdog.timer. It reads
 * the read-only `argosctl status` snapshot and restarts stopped services or
 * sensors that stopped producing data. argosctl itself stays observational. */
#define _POSIX_C_SOURCE 200809L
#include "argosctl.h"
#include "policy.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static cJSON *load_state(const char *path) {
    char bytes[16385];
    FILE *file = fopen(path, "rb");
    size_t count = file ? fread(bytes, 1, sizeof bytes - 1, file) : 0;
    if (file)
        fclose(file);
    bytes[count] = 0;
    cJSON *state = cJSON_Parse(bytes);
    if (cJSON_IsObject(state))
        return state;
    cJSON_Delete(state);
    return cJSON_CreateObject();
}

static int save_state(const char *path, const cJSON *state) {
    char temporary[CTL_PATH_MAX + 8], *json = cJSON_PrintUnformatted(state);
    snprintf(temporary, sizeof temporary, "%s.tmp", path);
    FILE *file = json ? fopen(temporary, "wb") : NULL;
    bool ok = file && fputs(json, file) >= 0;
    if (file && fclose(file) != 0)
        ok = false;
    free(json);
    return ok && rename(temporary, path) == 0 ? 0 : -1;
}

static int run(const char *const *argv, int timeout_ms) {
    ctl_process process = ctl_run(argv, timeout_ms, 4096);
    free(process.text);
    return process.timed_out ? -1 : process.exit_code;
}

int main(int argc, char **argv) {
    const char *argosctl = NULL, *state_path = NULL;
    char *usb = getenv("ARGOS_USB_POWER_CYCLE");
    bool dry_run = false;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--dry-run"))
            dry_run = true;
        else if (!strcmp(argv[i], "--argosctl") && i + 1 < argc)
            argosctl = argv[++i];
        else if (!strcmp(argv[i], "--state") && i + 1 < argc)
            state_path = argv[++i];
        else
            argosctl = NULL, i = argc;
    }
    if (!argosctl || !state_path || strlen(state_path) >= CTL_PATH_MAX) {
        fputs("Usage: argos-watchdog --argosctl PATH --state FILE [--dry-run]\n"
              "       ARGOS_USB_POWER_CYCLE='sudo -n /usr/local/sbin/argos-usb-power-cycle' "
              "enables UWB recovery\n",
              stderr);
        return 2;
    }
    const char *usb_argv[8] = {0};
    int usb_argc = 0;
    for (char *word = usb ? strtok(usb, " ") : NULL; word && usb_argc < 7; word = strtok(NULL, " "))
        usb_argv[usb_argc++] = word;

    const char *status_argv[] = {argosctl, "status", "--json", NULL};
    ctl_process snapshot = ctl_run(status_argv, 30000, CTL_OUTPUT_MAX);
    cJSON *status = snapshot.text ? cJSON_Parse(snapshot.text) : NULL;
    free(snapshot.text);
    cJSON *state = load_state(state_path);
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    wd_action actions[WD_MAX_ACTIONS];
    int count = status ? wd_decide(status, state, (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000,
                                   usb_argc > 0, actions, WD_MAX_ACTIONS)
                       : -1;
    cJSON_Delete(status);
    if (count < 0) {
        fputs("argos-watchdog: no usable argosctl status; nothing done\n", stderr);
        cJSON_Delete(state);
        return 1;
    }
    int failures = 0;
    for (int i = 0; i < count; i++) {
        const char *restart_argv[] = {"systemctl", "--user", "restart", actions[i].unit, NULL};
        bool power = actions[i].kind == WD_USB_POWER;
        fprintf(stderr, "argos-watchdog: %s: %s%s%s\n", actions[i].reason,
                power ? "USB power cycle" : "restart ", actions[i].unit,
                dry_run ? " [dry run]" : "");
        if (dry_run)
            continue;
        int code = run(power ? usb_argv : restart_argv, power ? 30000 : 90000);
        if (code != 0) {
            failures++;
            fprintf(stderr, "argos-watchdog: action failed (exit %d)\n", code);
        }
    }
    if (!dry_run && save_state(state_path, state) != 0) {
        failures++;
        perror("argos-watchdog: state");
    }
    cJSON_Delete(state);
    return failures ? 1 : 0;
}
