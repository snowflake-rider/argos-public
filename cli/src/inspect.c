#define _POSIX_C_SOURCE 200809L
#include "argosctl.h"
#include "schema.h"
#include <ctype.h>
#include <errno.h>
#include <limits.h>
#include <math.h>
#include <sqlite3.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <unistd.h>

static const struct { const char *name, *unit; bool required; } services[] = {
    {"gpsd", "argos-gpsd.service", true},
    {"gps", "gps-sensor-gpsd.service", true},
    {"publisher", "argos-gps-jetstream.service", true},
    {"radar", "argos-rear-radar.service", true},
    {"lora", "argos-lora.service", false},
};

static const cJSON *item(const cJSON *object, const char *key)
{
    return cJSON_GetObjectItemCaseSensitive(object, key);
}

static const char *string(const cJSON *object, const char *key)
{
    const cJSON *value = item(object, key);
    return cJSON_IsString(value) ? value->valuestring : "";
}

static cJSON *state(const char *value)
{
    cJSON *result = cJSON_CreateObject();
    cJSON_AddStringToObject(result, "state", value);
    return result;
}

void ctl_error(ctl_context *ctx, const char *component, const char *code, const char *message)
{
    cJSON *error = cJSON_CreateObject();
    cJSON_AddStringToObject(error, "component", component);
    cJSON_AddStringToObject(error, "code", code);
    cJSON_AddStringToObject(error, "message", message);
    cJSON_AddItemToArray(ctx->errors, error);
}

cJSON *ctl_envelope(const char *command, const char *device, cJSON *data, cJSON *errors)
{
    cJSON *out = cJSON_CreateObject();
    cJSON_AddNumberToObject(out, "schema_version", 1);
    cJSON_AddStringToObject(out, "version", ARGOSCTL_VERSION);
    cJSON_AddStringToObject(out, "command", command);
    cJSON_AddStringToObject(out, "device", device);
    cJSON_AddNumberToObject(out, "observed_at_ms", (double)ctl_wall_ms());
    cJSON_AddBoolToObject(out, "ok", cJSON_GetArraySize(errors) == 0);
    cJSON_AddItemToObject(out, "data", data ? data : cJSON_CreateNull());
    cJSON_AddItemToObject(out, "errors", errors);
    return out;
}

cJSON *ctl_schema(void)
{
    return cJSON_Parse((const char *)contract_json);
}

const char *ctl_unit(const char *component)
{
    if (!strcmp(component, "uwb")) return "gps-sensor-gpsd.service";
    if (!strcmp(component, "osrm")) return "argos-osrm.service";
    for (size_t i = 0; i < sizeof services / sizeof *services; ++i)
        if (!strcmp(component, services[i].name)) return services[i].unit;
    return NULL;
}

static ctl_process capture(ctl_context *ctx, const char *component,
                           const char *const *argv, int budget, size_t cap,
                           bool allow_nonzero)
{
    int64_t remaining = ctx->deadline_ms - ctl_monotonic_ms();
    if (remaining < budget) budget = remaining > 0 ? (int)remaining : 0;
    ctl_process result = ctx->run(argv, budget, cap);
    if (result.timed_out)
        ctl_error(ctx, component, "TIMEOUT", "Check exceeded its time budget; other results are retained.");
    else if (result.overflow)
        ctl_error(ctx, component, "OUTPUT_LIMIT", "Check exceeded its output limit.");
    else if (result.exit_code < 0 || result.exit_code >= 126)
        ctl_error(ctx, component, "COMMAND_UNAVAILABLE", "Required local executable could not run; check installation.");
    else if (!allow_nonzero && result.exit_code != 0)
        ctl_error(ctx, component, "CHECK_FAILED", "Local check failed; inspect the named component's installation or service.");
    else return result;
    free(result.text); result.text = NULL;
    return result;
}

static cJSON *parse(ctl_context *ctx, const char *component, const char *text)
{
    cJSON *value = text ? cJSON_ParseWithOpts(text, NULL, true) : NULL;
    if (text && !cJSON_IsObject(value)) {
        cJSON_Delete(value); value = NULL;
        ctl_error(ctx, component, "INVALID_RESPONSE", "Expected a JSON object from the local check.");
    }
    return value;
}

/* A persistent mode marker prevents a stopped stream from falling back to old
 * SQLite history. Only the latest diagnostic snapshot lives in volatile /run. */
static bool direct_mode(const ctl_context *ctx)
{
    char path[CTL_PATH_MAX + 64];
    snprintf(path, sizeof path, "%s/config/direct-jetstream", ctx->root);
    return access(path, F_OK) == 0;
}

static cJSON *direct_snapshot(ctl_context *ctx)
{
    char path[CTL_PATH_MAX + 64], fallback[64];
    snprintf(fallback, sizeof fallback, "/run/user/%lu", (unsigned long)getuid());
    const char *runtime = getenv("XDG_RUNTIME_DIR");
    snprintf(path, sizeof path, "%s/argos-stream/status.json", runtime ? runtime : fallback);
    FILE *file = fopen(path, "rb");
    if (!file) {
        ctl_error(ctx, "stream", "STREAM_UNAVAILABLE", "Direct JetStream runtime snapshot is unavailable; old SQLite history is not used.");
        return NULL;
    }
    char bytes[65537]; size_t count = fread(bytes, 1, sizeof bytes - 1, file);
    bool failed = ferror(file) || count == sizeof bytes - 1; fclose(file); bytes[count] = 0;
    cJSON *value = failed ? NULL : parse(ctx, "stream", bytes);
    if (value && (strcmp(string(value, "mode"), "direct-jetstream") ||
                  !cJSON_IsNumber(item(value, "observed_at_ms")))) {
        cJSON_Delete(value); value = NULL;
        ctl_error(ctx, "stream", "INVALID_RESPONSE", "Invalid direct stream snapshot.");
    }
    return value;
}

/* systemctl show exposes machine-readable properties; never parse status's
 * decorative, localized output or read service Environment properties. */
cJSON *ctl_services(ctl_context *ctx)
{
    const char *const argv[] = {"systemctl", "--user", "show", "--no-pager",
        "--property=Id,LoadState,ActiveState,SubState,UnitFileState",
        "argos-gpsd.service", "gps-sensor-gpsd.service", "argos-gps-jetstream.service",
        "argos-rear-radar.service", "argos-lora.service", NULL};
    ctl_process process = capture(ctx, "services", argv, 2000, 32768, true);
    cJSON *result = cJSON_CreateObject(), *blocks = cJSON_CreateArray();
    if (process.text) {
        cJSON *block = cJSON_CreateObject();
        char *cursor = process.text;
        while (*cursor) {
            char *line = cursor, *newline = strchr(cursor, '\n');
            if (newline) { *newline = '\0'; cursor = newline + 1; }
            else cursor += strlen(cursor);
            if (!*line) {
                if (cJSON_GetArraySize(block)) cJSON_AddItemToArray(blocks, block);
                else cJSON_Delete(block);
                block = cJSON_CreateObject();
                continue;
            }
            char *equals = strchr(line, '=');
            if (!equals) continue;
            *equals++ = '\0';
            if (strlen(equals) > 128) continue;
            if (!strcmp(line, "Id") || !strcmp(line, "LoadState") || !strcmp(line, "ActiveState") ||
                !strcmp(line, "SubState") || !strcmp(line, "UnitFileState"))
                cJSON_AddStringToObject(block, line, equals);
        }
        cJSON_AddItemToArray(blocks, block);
    }
    for (size_t i = 0; i < sizeof services / sizeof *services; ++i) {
        cJSON *entry = cJSON_CreateObject();
        const char *unit = direct_mode(ctx) && !strcmp(services[i].name, "gps") ? "argos-gps-jetstream.service" : services[i].unit;
        cJSON_AddStringToObject(entry, "unit", unit);
        cJSON_AddBoolToObject(entry, "required", services[i].required);
        const cJSON *found = NULL, *block;
        cJSON_ArrayForEach(block, blocks) {
            if (!strcmp(string(block, "Id"), unit)) { found = block; break; }
        }
        bool known = found && *string(found, "LoadState") && *string(found, "ActiveState");
        const char *keys[] = {"LoadState", "ActiveState", "SubState", "UnitFileState"};
        const char *names[] = {"load_state", "active_state", "sub_state", "unit_file_state"};
        for (size_t k = 0; k < 4; ++k)
            cJSON_AddStringToObject(entry, names[k], known ? string(found, keys[k]) : "unknown");
        if (process.text && !known)
            ctl_error(ctx, services[i].name, "SERVICE_STATE_UNAVAILABLE", "User service manager returned no complete properties for this unit.");
        cJSON_AddItemToObject(result, services[i].name, entry);
    }
    free(process.text); cJSON_Delete(blocks);
    return result;
}

static cJSON *radar(ctl_context *ctx)
{
    const char *const argv[] = {"curl", "--disable", "--silent", "--show-error", "--fail",
        "--noproxy", "*", "--connect-timeout", "1", "--max-time", "2",
        "--max-filesize", "65536", "http://127.0.0.1:8768/latest", NULL};
    ctl_process process = capture(ctx, "radar", argv, 2200, 65536, false);
    cJSON *raw = parse(ctx, "radar", process.text);
    free(process.text);
    if (!raw) return state("unavailable");
    const char *status = string(raw, "status");
    bool valid_status = !strcmp(status, "ok") || !strcmp(status, "stale") ||
        !strcmp(status, "waiting") || !strcmp(status, "disconnected") || !strcmp(status, "radar_missing");
    const cJSON *age = item(raw, "age_seconds"), *received = item(raw, "received_at_ms");
    bool valid_age = cJSON_IsNull(age) || (cJSON_IsNumber(age) && isfinite(age->valuedouble) &&
        age->valuedouble >= 0 && age->valuedouble < 1e12);
    bool valid_time = cJSON_IsNull(received) || (cJSON_IsNumber(received) &&
        received->valuedouble > 0 && received->valuedouble < 1e15);
    if (!valid_status || !valid_age || !valid_time || !cJSON_IsBool(item(raw, "connected")) ||
        !cJSON_IsBool(item(raw, "stale")) ||
        (!strcmp(status, "ok") && (!cJSON_IsTrue(item(raw, "connected")) ||
         !cJSON_IsFalse(item(raw, "stale")) || !cJSON_IsTrue(item(raw, "radar_present")) ||
         !cJSON_IsNumber(age) || !cJSON_IsNumber(received)))) {
        ctl_error(ctx, "radar", "INVALID_RESPONSE", "Radar response is missing or contradicts its availability fields.");
        cJSON_Delete(raw); return state("unavailable");
    }
    cJSON *result = state(status);
    const char *keys[] = {"connected", "stale", "radar_present", "received_at_ms", "age_seconds", "target_count"};
    for (size_t i = 0; i < sizeof keys / sizeof *keys; i++) {
        const cJSON *value = item(raw, keys[i]);
        if (cJSON_IsNumber(value) || cJSON_IsBool(value) || cJSON_IsNull(value))
            cJSON_AddItemToObject(result, keys[i], cJSON_Duplicate(value, true));
    }
    /* Only numerical target fields enter our output; never forward arbitrary
     * API strings such as last_error or server-supplied instructions. */
    cJSON *targets = cJSON_AddArrayToObject(result, "targets");
    const cJSON *target;
    int count = 0;
    cJSON_ArrayForEach(target, item(raw, "targets")) {
        if (++count > 64) break;
        cJSON *out = cJSON_CreateObject();
        const char *fields[] = {"distance_m", "speed_kmh", "angle_deg", "direction", "snr", "ttc_seconds"};
        for (size_t i = 0; i < sizeof fields / sizeof *fields; i++) {
            const cJSON *value = item(target, fields[i]);
            if (cJSON_IsNumber(value) || cJSON_IsNull(value))
                cJSON_AddItemToObject(out, fields[i], cJSON_Duplicate(value, true));
        }
        cJSON_AddItemToArray(targets, out);
    }
    cJSON_Delete(raw);
    return result;
}

cJSON *ctl_inventory(ctl_context *ctx)
{
    char executable[CTL_PATH_MAX];
    int n = snprintf(executable, sizeof executable, "%s/cli/build/find-modules", ctx->root);
    cJSON *result = cJSON_CreateObject();
    cJSON_AddStringToObject(result, "profile", ctx->profile ? ctx->profile : "unknown");
    cJSON *raw = NULL;
    if (n < 0 || n >= (int)sizeof executable) {
        ctl_error(ctx, "inventory", "INVALID_PATH", "Project root is too long.");
    } else {
        const char *const argv[] = {executable, "--json", ctx->profile ? "--profile" : NULL, ctx->profile, NULL};
        ctl_process process = capture(ctx, "inventory", argv, 2200, 16384, false);
        raw = parse(ctx, "inventory", process.text);
        free(process.text);
    }
    if (raw && (!cJSON_IsNumber(item(raw, "schema_version")) ||
        item(raw, "schema_version")->valuedouble != 1 || !cJSON_IsObject(item(raw, "sensors")))) {
        ctl_error(ctx, "inventory", "INVALID_RESPONSE", "Rebuild find-modules with JSON support from the same release.");
        cJSON_Delete(raw); raw = NULL;
    }
    if (raw) cJSON_ReplaceItemInObjectCaseSensitive(result, "profile", cJSON_CreateString(string(raw, "profile")));
    const char *names[] = {"gps", "uwb", "lora"};
    for (size_t i = 0; i < 3; i++) {
        const cJSON *entry = item(item(raw, "sensors"), names[i]);
        const char *s = string(entry, "state");
        bool valid = !strcmp(s, "found") || !strcmp(s, "configured") || !strcmp(s, "missing") ||
            !strcmp(s, "not-expected") || !strcmp(s, "ambiguous") || !strcmp(s, "error");
        if (raw && !valid) ctl_error(ctx, names[i], "INVALID_RESPONSE", "Discovery returned an invalid module state.");
        cJSON *out = state(valid ? s : "unknown");
        if (valid) {
            const char *keys[] = {"path", "detail"};
            for (size_t k = 0; k < 2; k++) {
                const cJSON *v = item(entry, keys[k]);
                if (cJSON_IsString(v) || cJSON_IsNull(v))
                    cJSON_AddItemToObject(out, keys[k], cJSON_Duplicate(v, true));
            }
            if (cJSON_IsNumber(item(entry, "baud")))
                cJSON_AddNumberToObject(out, "baud", item(entry, "baud")->valuedouble);
        }
        cJSON_AddBoolToObject(out, "measurement_verified", false);
        cJSON_AddItemToObject(result, names[i], out);
    }
    cJSON_Delete(raw);
    return result;
}

static int expired(void *arg)
{
    const ctl_context *ctx = arg;
    return ctl_monotonic_ms() >= ctx->deadline_ms;
}

static sqlite3 *open_readonly(ctl_context *ctx, const char *component, const char *path)
{
    struct stat info;
    if (stat(path, &info) != 0 || !S_ISREG(info.st_mode)) {
        ctl_error(ctx, component, "DATABASE_UNAVAILABLE", "Database is missing, inaccessible, or not a regular file; no file was created.");
        return NULL;
    }
    if (expired(ctx)) { ctl_error(ctx, component, "TIMEOUT", "Collection budget exhausted before database read."); return NULL; }
    sqlite3 *db = NULL;
    if (sqlite3_open_v2(path, &db, SQLITE_OPEN_READONLY | SQLITE_OPEN_NOMUTEX, NULL) != SQLITE_OK) {
        ctl_error(ctx, component, "DATABASE_UNAVAILABLE", "Could not open database read-only.");
        if (db) sqlite3_close(db);
        return NULL;
    }
    int64_t remaining = ctx->deadline_ms - ctl_monotonic_ms();
    sqlite3_busy_timeout(db, remaining > 200 ? 200 : remaining > 0 ? (int)remaining : 1);
    sqlite3_progress_handler(db, 1000, expired, ctx);
    sqlite3_limit(db, SQLITE_LIMIT_LENGTH, 65536);
    return db;
}

static cJSON *query_one(ctl_context *ctx, const char *component, const char *path, const char *sql)
{
    sqlite3 *db = open_readonly(ctx, component, path);
    if (!db) return NULL;
    sqlite3_stmt *stmt = NULL;
    cJSON *result = NULL;
    int rc = sqlite3_prepare_v2(db, sql, -1, &stmt, NULL);
    if (rc == SQLITE_OK) rc = sqlite3_step(stmt);
    if (rc == SQLITE_ROW) {
        result = cJSON_CreateObject();
        for (int i = 0; i < sqlite3_column_count(stmt); i++) {
            const char *name = sqlite3_column_name(stmt, i);
            int type = sqlite3_column_type(stmt, i);
            if (type == SQLITE_NULL) cJSON_AddNullToObject(result, name);
            else if (!strcmp(name, "row_id") || !strcmp(name, "last_row") || !strcmp(name, "pending_row"))
                cJSON_AddStringToObject(result, name, (const char *)sqlite3_column_text(stmt, i));
            else if (type == SQLITE_INTEGER || type == SQLITE_FLOAT)
                cJSON_AddNumberToObject(result, name, sqlite3_column_double(stmt, i));
            else if (type == SQLITE_TEXT)
                cJSON_AddStringToObject(result, name, (const char *)sqlite3_column_text(stmt, i));
        }
    } else if (rc == SQLITE_DONE) {
        result = cJSON_CreateObject();
    } else {
        ctl_error(ctx, component, rc == SQLITE_INTERRUPT ? "TIMEOUT" : "DATABASE_QUERY_FAILED",
                  "Could not read the expected database schema; no data was changed.");
    }
    sqlite3_finalize(stmt); sqlite3_close(db);
    return result;
}

static void add_freshness(cJSON *out, const cJSON *timestamp, double threshold)
{
    cJSON_AddNumberToObject(out, "stale_after_ms", threshold);
    const char *freshness = "unknown";
    if (cJSON_IsNumber(timestamp) && isfinite(timestamp->valuedouble) && timestamp->valuedouble > 0) {
        double age = (double)ctl_wall_ms() - timestamp->valuedouble;
        cJSON_AddNumberToObject(out, "age_ms", age);
        freshness = age < -5000 ? "clock_skew" : age > threshold ? "stale" : "fresh";
    } else cJSON_AddNullToObject(out, "age_ms");
    cJSON_AddStringToObject(out, "freshness", freshness);
}

static cJSON *lora_snapshot(ctl_context *ctx)
{
    char path[CTL_PATH_MAX + 64], fallback[64];
    snprintf(fallback, sizeof fallback, "/run/user/%lu", (unsigned long)getuid());
    const char *runtime = getenv("XDG_RUNTIME_DIR");
    snprintf(path, sizeof path, "%s/argos-lora/status.json", runtime ? runtime : fallback);
    cJSON *out = cJSON_CreateObject();
    cJSON_AddStringToObject(out, "sensor", "lora");
    cJSON_AddStringToObject(out, "source", "lora:runtime-memory");
    cJSON_AddStringToObject(out, "state", "unavailable");
    cJSON_AddStringToObject(out, "freshness", "unknown");
    cJSON_AddNumberToObject(out, "stale_after_ms", 15000);
    cJSON_AddNullToObject(out, "age_ms");
    cJSON_AddNullToObject(out, "sample");
    FILE *file = fopen(path, "rb");
    if (!file) return out;
    char bytes[8193]; size_t count = fread(bytes, 1, sizeof bytes - 1, file);
    bool failed = ferror(file) || count == sizeof bytes - 1; fclose(file); bytes[count] = 0;
    cJSON *raw = failed ? NULL : cJSON_ParseWithOpts(bytes, NULL, true);
    const cJSON *observed = item(raw, "observed_at_ms"), *id = item(raw, "rider_id");
    double now = (double)ctl_wall_ms();
    char host[256] = "";
    (void)gethostname(host, sizeof host - 1);
    char *dot = strchr(host, '.'); if (dot) *dot = 0;
    const char *profile = ctx->profile ? ctx->profile : host;
    int expected = !strcmp(profile, "pi2304") ? 2 : !strcmp(profile, "pi0805") ? 1 : 0;
    if (!cJSON_IsObject(raw) || !cJSON_IsNumber(observed) || !isfinite(observed->valuedouble) ||
        now < observed->valuedouble || now - observed->valuedouble >= 2000 ||
        !cJSON_IsNumber(id) || id->valuedouble != expected || strcmp(string(raw, "transport"), "lora")) {
        cJSON_Delete(raw); return out;
    }
    cJSON *safe = cJSON_CreateObject();
    const char *keys[] = {"rider_id", "peer_rider_id", "connected", "delivery_confirmed", "last_ack_ms",
        "sent_count", "received_count", "ack_count", "received_at_ms", "sent_at_ms", "fix_valid",
        "fix_at_ms", "latitude", "longitude", "rssi_dbm", "snr_reported"};
    for (size_t i = 0; i < sizeof keys / sizeof *keys; i++) {
        const cJSON *value = item(raw, keys[i]);
        if ((cJSON_IsNumber(value) && isfinite(value->valuedouble)) || cJSON_IsBool(value))
            cJSON_AddItemToObject(safe, keys[i], cJSON_Duplicate(value, true));
    }
    const cJSON *received = item(raw, "received_at_ms"), *age = item(raw, "age_ms"), *sent = item(raw, "sent_at_ms");
    bool fresh = false;
    if (cJSON_IsNumber(received) && cJSON_IsNumber(age) && cJSON_IsNumber(sent)) {
        double elapsed = fmax(now - received->valuedouble, fmax(now - sent->valuedouble,
            age->valuedouble + now - observed->valuedouble));
        fresh = cJSON_IsTrue(item(raw, "connected")) && elapsed >= 0 && elapsed < 15000;
        cJSON_ReplaceItemInObjectCaseSensitive(out, "age_ms", cJSON_CreateNumber(elapsed));
        cJSON_ReplaceItemInObjectCaseSensitive(out, "freshness", cJSON_CreateString(fresh ? "fresh" : "stale"));
    }
    cJSON_ReplaceItemInObjectCaseSensitive(out, "state", cJSON_CreateString(fresh ? "available" : "waiting"));
    cJSON_ReplaceItemInObjectCaseSensitive(out, "sample", safe);
    cJSON_Delete(raw); return out;
}

cJSON *ctl_latest(ctl_context *ctx, const char *sensor)
{
    if (!strcmp(sensor, "lora")) return lora_snapshot(ctx);
    cJSON *out = cJSON_CreateObject(), *sample;
    cJSON_AddStringToObject(out, "sensor", sensor);
    if (!strcmp(sensor, "radar")) {
        sample = radar(ctx);
        cJSON_AddStringToObject(out, "source", "http://127.0.0.1:8768/latest");
        cJSON_AddStringToObject(out, "state", string(sample, "state"));
        add_freshness(out, item(sample, "received_at_ms"), 2000);
        /* The receiver's monotonic age also guards against wall-clock jumps. */
        const cJSON *age = item(sample, "age_seconds");
        if (cJSON_IsNumber(age) && strcmp(string(out, "freshness"), "clock_skew")) {
            cJSON_ReplaceItemInObjectCaseSensitive(out, "age_ms", cJSON_CreateNumber(age->valuedouble * 1000));
            cJSON_ReplaceItemInObjectCaseSensitive(out, "freshness", cJSON_CreateString(
                age->valuedouble >= 2 || cJSON_IsTrue(item(sample, "stale")) ? "stale" : "fresh"));
        }
    } else if (direct_mode(ctx)) {
        cJSON *snapshot = direct_snapshot(ctx);
        const cJSON *latest = item(snapshot, sensor);
        sample = cJSON_IsObject(latest) ? cJSON_Duplicate(latest, true) : NULL;
        cJSON_AddStringToObject(out, "source", "direct-jetstream:runtime-memory");
        cJSON_AddStringToObject(out, "state", !snapshot ? "unavailable" : !sample ? "no_data" :
            !strcmp(sensor, "gps") ? (cJSON_IsNumber(item(sample, "fix_valid")) &&
            item(sample, "fix_valid")->valueint == 1 ? "fix" : "no_fix") : "available");
        add_freshness(out, item(sample, "received_at_ms"), !strcmp(sensor, "gps") ? 5000 : 15000);
        cJSON_Delete(snapshot);
    } else {
        char path[CTL_PATH_MAX + 16];
        snprintf(path, sizeof path, "%s/src/gps.db", ctx->root);
        cJSON_AddStringToObject(out, "source", path);
        const char *sql = !strcmp(sensor, "gps") ?
            "SELECT rowid AS row_id,session,source,ts_ms,recorded_at_ms,fix_valid,latitude,longitude,altitude_m,speed_kmh,course_deg,satellites_used,hdop,fix_quality FROM fix ORDER BY rowid DESC LIMIT 1" :
            "SELECT rowid AS row_id,session,port,received_at_ms,peer_address,distance_m,snr_db FROM uwb_range ORDER BY rowid DESC LIMIT 1";
        /* An absent optional UWB table means no ranges have been recorded. */
        if (!strcmp(sensor, "uwb")) {
            cJSON *exists = query_one(ctx, sensor, path, "SELECT name FROM sqlite_master WHERE type='table' AND name='uwb_range'");
            if (exists && !cJSON_GetArraySize(exists)) sample = cJSON_CreateObject();
            else if (exists) sample = query_one(ctx, sensor, path, sql);
            else sample = NULL;
            cJSON_Delete(exists);
        } else sample = query_one(ctx, sensor, path, sql);
        const char *s = !sample ? "unavailable" : !cJSON_GetArraySize(sample) ? "no_data" : "available";
        if (!strcmp(sensor, "gps") && sample && cJSON_GetArraySize(sample)) {
            const cJSON *fix = item(sample, "fix_valid");
            s = cJSON_IsNumber(fix) && fix->valuedouble == 1 ? "fix" : "no_fix";
        }
        cJSON_AddStringToObject(out, "state", s);
        add_freshness(out, item(sample, !strcmp(sensor, "gps") ? "recorded_at_ms" : "received_at_ms"),
                      !strcmp(sensor, "gps") ? 120000 : 15000);
    }
    cJSON_AddItemToObject(out, "sample", sample ? sample : cJSON_CreateNull());
    return out;
}

static cJSON *publishing(ctl_context *ctx, const cJSON *gps)
{
    if (direct_mode(ctx)) {
        cJSON *snapshot = direct_snapshot(ctx);
        cJSON *out = cJSON_IsObject(item(snapshot, "publishing")) ?
            cJSON_Duplicate(item(snapshot, "publishing"), true) : state("unavailable");
        cJSON_AddStringToObject(out, "source", "direct-jetstream:runtime-memory");
        if (snapshot && ctl_wall_ms() - item(snapshot, "observed_at_ms")->valuedouble > 5000)
            cJSON_ReplaceItemInObjectCaseSensitive(out, "state", cJSON_CreateString("stale"));
        cJSON_Delete(snapshot); return out;
    }
    cJSON *checkpoint = query_one(ctx, "publisher", ctx->outbox,
        "SELECT last_row,pending_row FROM checkpoint WHERE id=1");
    cJSON *out = state(!checkpoint ? "unavailable" : !cJSON_GetArraySize(checkpoint) ? "uninitialized" : "available");
    cJSON_AddItemToObject(out, "checkpoint", checkpoint ? checkpoint : cJSON_CreateNull());
    cJSON_AddStringToObject(out, "source", ctx->outbox);
    cJSON_AddStringToObject(out, "downstream_commit", "not_checked");
    cJSON_AddBoolToObject(out, "delivery_verified", false);
    const char *tail = string(item(gps, "sample"), "row_id"), *last = string(checkpoint, "last_row");
    if (*tail && *last) {
        long long source = strtoll(tail, NULL, 10), cursor = strtoll(last, NULL, 10);
        cJSON_AddStringToObject(out, "source_row_id", tail);
        if (source >= 0 && cursor >= 0) {
            char gap[32]; snprintf(gap, sizeof gap, "%lld", source >= cursor ? source - cursor : cursor - source);
            cJSON_AddStringToObject(out, "row_id_gap", gap);
            cJSON_AddBoolToObject(out, "source_behind_checkpoint", source < cursor);
        }
    }
    return out;
}

static void check(cJSON *checks, const char *code, const char *severity, const char *evidence,
                  const char *message, const char *action)
{
    cJSON *out = cJSON_CreateObject();
    cJSON_AddStringToObject(out, "code", code);
    cJSON_AddStringToObject(out, "severity", severity);
    cJSON_AddStringToObject(out, "evidence", evidence);
    cJSON_AddStringToObject(out, "message", message);
    cJSON_AddStringToObject(out, "suggested_action", action);
    cJSON_AddItemToArray(checks, out);
}

cJSON *ctl_status(ctl_context *ctx, bool doctor)
{
    cJSON *out = cJSON_CreateObject();
    cJSON *units = ctl_services(ctx);
    cJSON_AddItemToObject(out, "services", units);
    cJSON *inventory = ctl_inventory(ctx);
    cJSON_AddItemToObject(out, "inventory", inventory);
    cJSON *sensors = cJSON_AddObjectToObject(out, "sensors");
    cJSON *gps = ctl_latest(ctx, "gps"), *uwb = ctl_latest(ctx, "uwb"), *rear = ctl_latest(ctx, "radar");
    cJSON_AddItemToObject(sensors, "gps", gps);
    cJSON_AddItemToObject(sensors, "uwb", uwb);
    cJSON_AddItemToObject(sensors, "radar", rear);
    cJSON_AddItemToObject(sensors, "lora", ctl_latest(ctx, "lora"));
    cJSON *publisher = publishing(ctx, gps);
    cJSON_AddItemToObject(out, "publishing", publisher);
    struct statvfs fs;
    bool storage_ok = statvfs(ctx->root, &fs) == 0;
    cJSON *storage = state(storage_ok ? "available" : "unavailable");
    double free_bytes = storage_ok ? (double)fs.f_bavail * fs.f_frsize : 0;
    if (storage_ok) cJSON_AddNumberToObject(storage, "available_bytes", free_bytes);
    else ctl_error(ctx, "storage", "STORAGE_UNAVAILABLE", "Could not inspect free space at the project root.");
    cJSON_AddItemToObject(out, "storage", storage);

    cJSON *checks = cJSON_CreateArray();
    for (size_t i = 0; i < sizeof services / sizeof *services; i++) {
        const cJSON *unit = item(units, services[i].name);
        const char *active = string(unit, "active_state");
        if (strcmp(active, "active") && strcmp(active, "unknown")) {
            char path[80]; snprintf(path, sizeof path, "data.services.%s", services[i].name);
            check(checks, services[i].required ? "SERVICE_INACTIVE" : "LORA_OBSERVE_ONLY",
                  services[i].required ? "warning" : "info", path,
                  services[i].required ? "Expected service is not active." : "LoRa is not active; the existing profile permits this.",
                  services[i].required ? "Inspect this component's logs and effective unit configuration." : "Leave activation unchanged unless explicitly requested.");
        }
    }
    const char *names[] = {"gps", "uwb", "lora"};
    for (size_t i = 0; i < 3; i++) {
        const char *s = string(item(inventory, names[i]), "state");
        if (!strcmp(s, "missing") || !strcmp(s, "ambiguous") || !strcmp(s, "error")) {
            char path[80]; snprintf(path, sizeof path, "data.inventory.%s", names[i]);
            check(checks, "HARDWARE_UNAVAILABLE", i == 2 ? "info" : "warning", path,
                "Discovery did not identify the expected hardware unambiguously.",
                "Check the registered device and wiring; do not open a serial port owned by a recorder.");
        }
    }
    for (size_t i = 0; i < 3; i++) {
        const char *name = i == 0 ? "gps" : i == 1 ? "uwb" : "radar";
        const cJSON *sample = item(sensors, name);
        const char *fresh = string(sample, "freshness"), *s = string(sample, "state");
        char path[80]; snprintf(path, sizeof path, "data.sensors.%s", name);
        if (!strcmp(fresh, "stale") || !strcmp(fresh, "clock_skew"))
            check(checks, !strcmp(fresh, "stale") ? "DATA_STALE" : "CLOCK_SKEW", "warning", path,
                  "Latest measurement cannot be treated as current.", "Inspect timestamps, sensor power and component logs.");
        else if (!strcmp(fresh, "unknown") && strcmp(s, "unavailable"))
            check(checks, "FRESHNESS_UNKNOWN", "warning", path, "No usable measurement timestamp is available.",
                  "Inspect this sensor's data source and power; do not infer that old measurements are current.");
        if (!strcmp(s, "no_fix"))
            check(checks, "GPS_NO_FIX", "warning", path, "GPS observations exist, but the latest has no position fix.",
                  "Check antenna and sky visibility. An active recorder does not imply a valid GPS fix.");
        else if (!strcmp(s, "no_data"))
            check(checks, "NO_MEASUREMENT", "warning", path, "No measurement has been recorded.",
                  "Check the sensor and peer power. Hardware discovery alone does not verify measurements.");
        else if (i == 2 && strcmp(s, "ok") && strcmp(s, "unavailable"))
            check(checks, "RADAR_UNAVAILABLE", "warning", path, "Radar API reports that measurements are unavailable.",
                  "Check the ESP32 and radar power, then inspect radar logs.");
    }
    if (!strcmp(string(publisher, "state"), "uninitialized"))
        check(checks, "PUBLISHER_UNINITIALIZED", "warning", "data.publishing", "No publisher checkpoint exists.", "Inspect publisher logs; preserve both databases.");
    if (cJSON_IsTrue(item(publisher, "source_behind_checkpoint")))
        check(checks, "SOURCE_BEHIND_CHECKPOINT", "warning", "data.publishing", "Source row IDs are behind the saved checkpoint.", "Review source/outbox consistency; never reset the checkpoint to hide this.");
    else if (*string(publisher, "row_id_gap") && strcmp(string(publisher, "row_id_gap"), "0"))
        check(checks, "PUBLISHING_PENDING", "info", "data.publishing", "The local checkpoint has not reached the source tail.", "Repeat after a batch interval; inspect publisher and Tailscale tunnel if the gap persists.");
    if (direct_mode(ctx)) {
        if (strcmp(string(publisher, "state"), "available"))
            check(checks, "STREAM_DISCONNECTED", "warning", "data.publishing", "Direct stream is disconnected or stale.", "Inspect publisher and Mac tunnel logs; queued data is memory-only.");
        if ((cJSON_IsNumber(item(publisher, "dropped_messages")) && item(publisher, "dropped_messages")->valuedouble > 0) ||
            (cJSON_IsNumber(item(publisher, "match_dropped")) && item(publisher, "match_dropped")->valuedouble > 0))
            check(checks, "STREAM_DROPPED", "warning", "data.publishing", "A bounded RAM queue overflowed during this run.", "Inspect connectivity and processing delays; counts are cumulative for this run.");
    }
    if (storage_ok && free_bytes < 100 * 1024 * 1024)
        check(checks, "LOW_STORAGE", "warning", "data.storage", "Less than 100 MiB is available.", "Review disk use while preserving recordings and outbox state.");
    check(checks, "DOWNSTREAM_NOT_CHECKED", "info", "data.publishing.downstream_commit",
          "Local publishing state does not verify a PostgreSQL commit.", "Use master-side ingestion checks when end-to-end delivery must be verified.");
    bool degraded = false;
    const cJSON *entry;
    cJSON_ArrayForEach(entry, checks) if (!strcmp(string(entry, "severity"), "warning")) degraded = true;
    bool partial = cJSON_GetArraySize(ctx->errors) > 0;
    cJSON_AddBoolToObject(out, "partial", partial);
    cJSON_AddStringToObject(out, "health", degraded ? "degraded" : partial ? "unknown" : "healthy");
    if (doctor) cJSON_AddItemToObject(out, "checks", checks);
    else cJSON_Delete(checks);
    return out;
}

static bool contains_insensitive(const char *text, const char *needle)
{
    for (; *text; text++) {
        size_t i = 0;
        while (text[i] && needle[i] && tolower((unsigned char)text[i]) == (unsigned char)needle[i]) i++;
        if (!needle[i]) return true;
    }
    return false;
}

static bool sensitive(const char *text)
{
    const char *patterns[] = {"password", "passwd", "token", "secret", "credential", "authorization", "bearer ", "nats_url", "api_key", "api-key", "private key"};
    for (size_t i = 0; i < sizeof patterns / sizeof *patterns; i++)
        if (contains_insensitive(text, patterns[i])) return true;
    return strstr(text, "://") && strchr(text, '@');
}

cJSON *ctl_logs(ctl_context *ctx, const char *component, int seconds, int limit)
{
    const char *unit = direct_mode(ctx) && (!strcmp(component, "gps") || !strcmp(component, "uwb") || !strcmp(component, "osrm")) ?
        "argos-gps-jetstream.service" : ctl_unit(component);
    if (!unit) { ctl_error(ctx, "arguments", "INVALID_ARGUMENT", "Unknown log component."); return NULL; }
    char since[40], lines[32];
    snprintf(since, sizeof since, "--since=-%ds", seconds);
    snprintf(lines, sizeof lines, "--lines=%d", limit);
    /* --user restricts journal files to persistent per-user journals. A Pi
     * using volatile/shared journals can then silently return no records.
     * --user-unit matches this user's unit across accessible journal files. */
    const char *const argv[] = {"journalctl", "--no-pager", "--output=json",
        "--output-fields=__REALTIME_TIMESTAMP,_SYSTEMD_USER_UNIT,PRIORITY,MESSAGE",
        "--user-unit", unit, since, lines, NULL};
    ctl_process process = capture(ctx, "logs", argv, 3000, CTL_OUTPUT_MAX, false);
    cJSON *out = cJSON_CreateObject(), *entries = cJSON_AddArrayToObject(out, "entries");
    cJSON_AddStringToObject(out, "component", component);
    cJSON_AddStringToObject(out, "unit", unit);
    cJSON_AddNumberToObject(out, "limit", limit);
    cJSON_AddNumberToObject(out, "since_seconds", seconds);
    cJSON_AddBoolToObject(out, "truncated", process.overflow);
    if (process.text) {
        char *save = NULL;
        for (char *line = strtok_r(process.text, "\n", &save); line; line = strtok_r(NULL, "\n", &save)) {
            if (cJSON_GetArraySize(entries) >= limit) {
                cJSON_ReplaceItemInObjectCaseSensitive(out, "truncated", cJSON_CreateTrue()); break;
            }
            cJSON *raw = parse(ctx, "logs", line);
            if (!raw) break;
            cJSON *entry = cJSON_CreateObject();
            cJSON_AddStringToObject(entry, "timestamp_us", string(raw, "__REALTIME_TIMESTAMP"));
            cJSON_AddStringToObject(entry, "unit", unit);
            cJSON_AddStringToObject(entry, "priority", string(raw, "PRIORITY"));
            const cJSON *message = item(raw, "MESSAGE");
            bool redacted = !cJSON_IsString(message) || sensitive(message->valuestring);
            cJSON_AddStringToObject(entry, "message", redacted ? "[redacted or non-text message]" : message->valuestring);
            cJSON_AddBoolToObject(entry, "redacted", redacted);
            cJSON_AddItemToArray(entries, entry);
            cJSON_Delete(raw);
        }
    }
    free(process.text);
    return out;
}
