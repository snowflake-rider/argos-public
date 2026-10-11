#include "policy.h"
#include <stdio.h>
#include <string.h>

static const char *text(const cJSON *object, const char *key)
{
    const cJSON *value = cJSON_GetObjectItemCaseSensitive(object, key);
    return cJSON_IsString(value) ? value->valuestring : "";
}

static double number(const cJSON *object, const char *key)
{
    const cJSON *value = cJSON_GetObjectItemCaseSensitive(object, key);
    return cJSON_IsNumber(value) ? value->valuedouble : 0;
}

static void set(cJSON *object, const char *key, double value)
{
    cJSON *replacement = cJSON_CreateNumber(value);
    if (cJSON_HasObjectItem(object, key)) cJSON_ReplaceItemInObjectCaseSensitive(object, key, replacement);
    else cJSON_AddItemToObject(object, key, replacement);
}

/* A problem must be seen on two consecutive checks before the first action,
 * then waits 5, 15 and finally 60 minutes between further attempts. Returns
 * the attempt number when an action is due, otherwise 0. */
static int due(cJSON *state, const char *key, bool bad, int64_t now_ms)
{
    if (!bad) { cJSON_DeleteItemFromObjectCaseSensitive(state, key); return 0; }
    cJSON *entry = cJSON_GetObjectItemCaseSensitive(state, key);
    if (!cJSON_IsObject(entry)) { entry = cJSON_CreateObject(); cJSON_AddItemToObject(state, key, entry); }
    int seen = (int)number(entry, "seen") + 1, attempts = (int)number(entry, "attempts");
    double last = number(entry, "last_ms");
    set(entry, "seen", seen);
    if (seen < 2) return 0;
    double wait = attempts == 0 ? 0 : attempts == 1 ? 300000 : attempts == 2 ? 900000 : 3600000;
    if (attempts && (double)now_ms >= last && (double)now_ms - last < wait) return 0;
    set(entry, "attempts", attempts + 1);
    set(entry, "last_ms", (double)now_ms);
    return attempts + 1;
}

static bool safe_unit(const char *unit)
{
    size_t length = strlen(unit);
    if (length < 9 || length >= sizeof ((wd_action *)0)->unit || strcmp(unit + length - 8, ".service")) return false;
    return strspn(unit, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789@._-") == length;
}

static void add(wd_action *out, int max, int *count, wd_kind kind, const char *unit, const char *why, int attempt)
{
    if (kind == WD_RESTART && !safe_unit(unit)) return;
    for (int i = 0; i < *count; i++)
        if (out[i].kind == kind && !strcmp(out[i].unit, unit)) return;
    if (*count >= max) return;
    wd_action *action = &out[(*count)++];
    action->kind = kind;
    snprintf(action->unit, sizeof action->unit, "%s", kind == WD_RESTART ? unit : "");
    snprintf(action->reason, sizeof action->reason, "%s (attempt %d)", why, attempt);
}

int wd_decide(const cJSON *status, cJSON *state, int64_t now_ms, bool usb_power, wd_action *out, int max)
{
    const cJSON *data = cJSON_GetObjectItemCaseSensitive(status, "data");
    const cJSON *services = cJSON_GetObjectItemCaseSensitive(data, "services");
    const cJSON *sensors = cJSON_GetObjectItemCaseSensitive(data, "sensors");
    if (!cJSON_IsObject(services) || !cJSON_IsObject(sensors) || !cJSON_IsObject(state)) return -1;
    int count = 0, attempt;
    char key[96], why[128];

    /* Stopped or failed services that this device is meant to run. */
    const cJSON *service;
    cJSON_ArrayForEach(service, services) {
        const char *active = text(service, "active_state");
        bool wanted = cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(service, "required")) ||
                      !strcmp(text(service, "unit_file_state"), "enabled");
        bool bad = !strcmp(active, "failed") || (wanted && !strcmp(active, "inactive"));
        snprintf(key, sizeof key, "service:%s", service->string);
        if ((attempt = due(state, key, bad, now_ms))) {
            snprintf(why, sizeof why, "%s service is %s", service->string, active);
            add(out, max, &count, WD_RESTART, text(service, "unit"), why, attempt);
        }
    }

    /* Running services whose sensor stopped producing data. A sensor is only
     * judged while its owning service is active; no_fix GPS is not a fault. */
#define OWNER(name) cJSON_GetObjectItemCaseSensitive(services, name)
#define ACTIVE(name) (!strcmp(text(OWNER(name), "active_state"), "active"))
#define STALE(sensor) (!strcmp(text(sensor, "freshness"), "stale"))
    const cJSON *gps = cJSON_GetObjectItemCaseSensitive(sensors, "gps");
    const cJSON *uwb = cJSON_GetObjectItemCaseSensitive(sensors, "uwb");
    const cJSON *radar = cJSON_GetObjectItemCaseSensitive(sensors, "radar");
    const cJSON *lora = cJSON_GetObjectItemCaseSensitive(sensors, "lora");

    if ((attempt = due(state, "sensor:gps", ACTIVE("gps") && STALE(gps), now_ms)))
        add(out, max, &count, WD_RESTART, text(OWNER(attempt > 1 && ACTIVE("gpsd") ? "gpsd" : "gps"), "unit"),
            "GPS samples are stale", attempt);

    /* A frozen UWB module only recovers from a USB power cycle, which also
     * drops every other USB device. Require a live LoRa peer so that a peer
     * that is simply switched off does not trigger it. The owning service is
     * restarted afterwards in case its reader, not the module, stopped. */
    bool peer_alive = !strcmp(text(lora, "freshness"), "fresh");
    if ((attempt = due(state, "sensor:uwb", usb_power && ACTIVE("gps") && STALE(uwb) && peer_alive, now_ms))) {
        add(out, max, &count, WD_USB_POWER, "", "UWB ranges are stale while the LoRa peer is alive", attempt);
        add(out, max, &count, WD_RESTART, text(OWNER("gps"), "unit"), "UWB reader restart after USB power cycle", attempt);
    }

    const char *radar_state = text(radar, "state");
    bool radar_bad = STALE(radar) || !strcmp(radar_state, "disconnected") || !strcmp(radar_state, "unavailable");
    if ((attempt = due(state, "sensor:radar", ACTIVE("radar") && radar_bad, now_ms))) {
        snprintf(why, sizeof why, "radar is %s", STALE(radar) ? "stale" : radar_state);
        add(out, max, &count, WD_RESTART, text(OWNER("radar"), "unit"), why, attempt);
    }

    bool lora_bad = STALE(lora) || !strcmp(text(lora, "state"), "unavailable");
    if ((attempt = due(state, "sensor:lora", ACTIVE("lora") && lora_bad, now_ms)))
        add(out, max, &count, WD_RESTART, text(OWNER("lora"), "unit"),
            STALE(lora) ? "LoRa peer reports are stale" : "LoRa status is unavailable", attempt);
    return count;
}
