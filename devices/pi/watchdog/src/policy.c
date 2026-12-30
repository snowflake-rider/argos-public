#include "policy.h"
#include <math.h>
#include <stdio.h>
#include <string.h>

static const char *text(const cJSON *object, const char *key) {
    const cJSON *value = cJSON_GetObjectItemCaseSensitive(object, key);
    return cJSON_IsString(value) ? value->valuestring : "";
}

static double number(const cJSON *object, const char *key) {
    const cJSON *value = cJSON_GetObjectItemCaseSensitive(object, key);
    return cJSON_IsNumber(value) ? value->valuedouble : 0;
}

static void set(cJSON *object, const char *key, double value) {
    cJSON *replacement = cJSON_CreateNumber(value);
    if (cJSON_HasObjectItem(object, key))
        cJSON_ReplaceItemInObjectCaseSensitive(object, key, replacement);
    else
        cJSON_AddItemToObject(object, key, replacement);
}

/* A problem must be seen on two consecutive checks before the first action,
 * then waits 5, 15 and finally 60 minutes between further attempts. Returns
 * the attempt number when an action is due, otherwise 0. */
static int due(cJSON *state, const char *key, bool bad, int64_t now_ms) {
    if (!bad) {
        cJSON_DeleteItemFromObjectCaseSensitive(state, key);
        return 0;
    }
    cJSON *entry = cJSON_GetObjectItemCaseSensitive(state, key);
    if (!cJSON_IsObject(entry)) {
        entry = cJSON_CreateObject();
        cJSON_AddItemToObject(state, key, entry);
    }
    int seen = (int)number(entry, "seen") + 1, attempts = (int)number(entry, "attempts");
    double last = number(entry, "last_ms");
    set(entry, "seen", seen);
    if (seen < 2)
        return 0;
    double wait = attempts == 0 ? 0 : attempts == 1 ? 300000 : attempts == 2 ? 900000 : 3600000;
    if (attempts && (double)now_ms >= last && (double)now_ms - last < wait)
        return 0;
    set(entry, "attempts", attempts + 1);
    set(entry, "last_ms", (double)now_ms);
    return attempts + 1;
}

static bool safe_unit(const char *unit) {
    size_t length = strlen(unit);
    if (length < 9 || length >= sizeof((wd_action *)0)->unit ||
        strcmp(unit + length - 8, ".service"))
        return false;
    return strspn(unit, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789@._-") ==
           length;
}

static void add(wd_action *out, int max, int *count, wd_operation operation, const char *unit,
                const char *why, int attempt) {
    if (!safe_unit(unit))
        return;
    for (int i = 0; i < *count; i++)
        if (!strcmp(out[i].unit, unit))
            return;
    if (*count >= max)
        return;
    wd_action *action = &out[(*count)++];
    action->operation = operation;
    snprintf(action->unit, sizeof action->unit, "%s", unit);
    snprintf(action->reason, sizeof action->reason, "%s (attempt %d)", why, attempt);
}

int wd_decide(const cJSON *status, cJSON *state, int64_t now_ms, wd_action *out, int max) {
    const cJSON *data = cJSON_GetObjectItemCaseSensitive(status, "data");
    const cJSON *services = cJSON_GetObjectItemCaseSensitive(data, "services");
    const cJSON *sensors = cJSON_GetObjectItemCaseSensitive(data, "sensors");
    if (!cJSON_IsObject(services) || !cJSON_IsObject(sensors) || !cJSON_IsObject(state))
        return -1;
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

    /* A stalled stream and a live stream reporting a silent receiver need
     * different actions. Restarting either unit can lose the stream's RAM queue. */
#define OWNER(name)   cJSON_GetObjectItemCaseSensitive(services, name)
#define ACTIVE(name)  (!strcmp(text(OWNER(name), "active_state"), "active"))
    const cJSON *gps = cJSON_GetObjectItemCaseSensitive(sensors, "gps");
    const cJSON *publishing = cJSON_GetObjectItemCaseSensitive(data, "publishing");
    bool pending =
        number(publishing, "queued_messages") > 0 || number(publishing, "queued_bytes") > 0;
    bool stalled = ACTIVE("gps") && !strcmp(text(gps, "freshness"), "stale") && !pending;
    if ((attempt = due(state, "sensor:gps", stalled, now_ms)))
        add(out, max, &count, WD_RESTART,
            text(OWNER(attempt > 1 && ACTIVE("gpsd") ? "gpsd" : "gps"), "unit"),
            "GPS samples are stale", attempt);

    /* An indoor no-fix TPV is still a real report. For a known last TPV,
     * allow a full timer interval before counting consecutive silent checks.
     * Before the first report and on older streams, rely on those checks alone. */
    const cJSON *sample = cJSON_GetObjectItemCaseSensitive(gps, "sample");
    const cJSON *age = cJSON_GetObjectItemCaseSensitive(sample, "receiver_age_ms");
    bool past_grace = !age || cJSON_IsNull(age) ||
                      (cJSON_IsNumber(age) && isfinite(age->valuedouble) && age->valuedouble >= 60000);
    bool silent = ACTIVE("gps") && ACTIVE("gpsd") && past_grace &&
                  !strcmp(text(gps, "freshness"), "fresh") &&
                  !strcmp(text(gps, "state"), "receiver_silent") &&
                  cJSON_IsFalse(cJSON_GetObjectItemCaseSensitive(sample, "receiver_reporting"));
    if ((attempt = due(state, "receiver:gps", silent, now_ms)))
        add(out, max, &count, WD_RELOAD, text(OWNER("gpsd"), "unit"), "GPS receiver is silent",
            attempt);

    return count;
}
