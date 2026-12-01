/* Rear radar: LD2451 -> ESP32-C3 (BLE Nordic UART) -> this thread -> stream.
 *
 * tick() runs every 2 s and moves the link one step forward:
 *   no device with the pinned address  -> StartDiscovery
 *   device found but not connected     -> Connect
 *   connected                          -> StopDiscovery, then StartNotify
 * Each notification is fed to radar_protocol.c, which yields whole frames.
 * Only one BlueZ call is in flight at a time; its reply arrives in done().
 *
 * Everything below runs on this thread's GLib context. `shared` is the only
 * state other threads read, through radar_receiver_snapshot(). */
#include "radar_receiver.h"
#include "radar_protocol.h"
#include <gio/gio.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

#define NUS_SERVICE "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
#define NUS_TX      "6e400003-b5a3-f393-e0a9-e50e24dcca9e" /* radar -> Pi notifications */
#define STALE_US    2000000

static struct {
    GMutex lock;
    bool configured, connected, have_frame, ble_error;
    char address[18];
    uint64_t connections, frames;
    int64_t received_mono_us, received_wall_ms;
    struct radar_frame frame;
    struct radar_decoder decoder;
} shared;

static struct {
    const atomic_bool *stop;
    GMainContext *context;
    GMainLoop *loop;
    GDBusObjectManager *bluez;
    char *device_path, *notify_path;
    bool busy, scanning, subscribed;
} ble;

/* ---- shared state ---- */

static void set_connected(bool connected) {
    g_mutex_lock(&shared.lock);
    if (connected && !shared.connected)
        shared.connections++;
    shared.connected = connected;
    shared.have_frame = false;
    shared.received_mono_us = shared.received_wall_ms = 0;
    shared.decoder.used = 0;
    shared.decoder.discarding = false;
    g_mutex_unlock(&shared.lock);
}

static void link_lost(void) {
    set_connected(false);
    ble.subscribed = false;
    g_clear_pointer(&ble.notify_path, g_free);
}

static void set_ble_error(bool failed) {
    g_mutex_lock(&shared.lock);
    shared.ble_error = failed;
    g_mutex_unlock(&shared.lock);
}

/* Called by radar_feed with shared.lock held. */
static void frame_received(const struct radar_frame *frame, void *unused) {
    (void)unused;
    shared.frame = *frame;
    shared.have_frame = true;
    shared.frames++;
    shared.received_mono_us = g_get_monotonic_time();
    shared.received_wall_ms = g_get_real_time() / 1000;
    shared.ble_error = false;
}

/* ---- BlueZ helpers ---- */

static char *property_string(GDBusProxy *proxy, const char *name) {
    GVariant *value = g_dbus_proxy_get_cached_property(proxy, name);
    char *text = value ? g_variant_dup_string(value, NULL) : NULL;
    if (value)
        g_variant_unref(value);
    return text;
}

static bool property_bool(GDBusProxy *proxy, const char *name) {
    GVariant *value = g_dbus_proxy_get_cached_property(proxy, name);
    bool result = value && g_variant_get_boolean(value);
    if (value)
        g_variant_unref(value);
    return result;
}

static GDBusProxy *interface(GDBusObject *object, const char *name) {
    return G_DBUS_PROXY(g_dbus_object_get_interface(object, name));
}

static void done(GObject *proxy, GAsyncResult *result, gpointer data) {
    const char *method = data;
    GError *error = NULL;
    GVariant *reply = g_dbus_proxy_call_finish(G_DBUS_PROXY(proxy), result, &error);
    ble.busy = false;
    if (error) {
        fprintf(stderr, "Radar %s: %s\n", method, error->message);
        set_ble_error(true);
        g_error_free(error);
        return;
    }
    if (!strcmp(method, "StartNotify") && shared.connected)
        ble.subscribed = true;
    if (!strcmp(method, "StartDiscovery"))
        ble.scanning = true;
    if (!strcmp(method, "StopDiscovery"))
        ble.scanning = false;
    g_variant_unref(reply);
}

static void call(GDBusProxy *proxy, const char *method) {
    ble.busy = true;
    g_dbus_proxy_call(proxy, method, NULL, G_DBUS_CALL_FLAGS_NONE, 10000, NULL, done,
                      (gpointer)method);
}

/* The first powered adapter; the caller unrefs it. */
static GDBusProxy *find_adapter(GList *objects) {
    for (GList *it = objects; it; it = it->next) {
        GDBusProxy *adapter = interface(it->data, "org.bluez.Adapter1");
        if (adapter && property_bool(adapter, "Powered"))
            return adapter;
        if (adapter)
            g_object_unref(adapter);
    }
    return NULL;
}

/* The device with the pinned address, never one found by name; the caller unrefs it. */
static GDBusProxy *find_device(GList *objects) {
    for (GList *it = objects; it; it = it->next) {
        GDBusProxy *device = interface(it->data, "org.bluez.Device1");
        if (!device)
            continue;
        char *address = property_string(device, "Address");
        bool pinned = address && !g_ascii_strcasecmp(address, shared.address);
        g_free(address);
        if (pinned)
            return device;
        g_object_unref(device);
    }
    return NULL;
}

/* The NUS TX characteristic that belongs to our device. */
static bool is_radar_tx(GDBusProxy *characteristic) {
    char *uuid = property_string(characteristic, "UUID");
    char *service_path = property_string(characteristic, "Service");
    GDBusProxy *service = service_path ? G_DBUS_PROXY(g_dbus_object_manager_get_interface(
                                             ble.bluez, service_path, "org.bluez.GattService1"))
                                       : NULL;
    char *service_uuid = service ? property_string(service, "UUID") : NULL;
    char *owner = service ? property_string(service, "Device") : NULL;
    bool match = uuid && !g_ascii_strcasecmp(uuid, NUS_TX) && service_uuid &&
                 !g_ascii_strcasecmp(service_uuid, NUS_SERVICE) &&
                 !g_strcmp0(owner, ble.device_path);
    g_free(uuid);
    g_free(service_path);
    g_free(service_uuid);
    g_free(owner);
    if (service)
        g_object_unref(service);
    return match;
}

static void subscribe(GList *objects) {
    for (GList *it = objects; it; it = it->next) {
        GDBusProxy *characteristic = interface(it->data, "org.bluez.GattCharacteristic1");
        if (!characteristic)
            continue;
        bool match = is_radar_tx(characteristic);
        if (match) {
            g_free(ble.notify_path);
            ble.notify_path = g_strdup(g_dbus_proxy_get_object_path(characteristic));
            call(characteristic, "StartNotify");
        }
        g_object_unref(characteristic);
        if (match)
            return;
    }
}

/* ---- the connection state machine ---- */

static gboolean tick(gpointer unused) {
    (void)unused;
    if (ble.busy)
        return G_SOURCE_CONTINUE;
    GList *objects = g_dbus_object_manager_get_objects(ble.bluez);
    GDBusProxy *adapter = find_adapter(objects), *device = find_device(objects);
    if (!device) {
        if (shared.connected)
            link_lost();
        if (adapter && !ble.scanning)
            call(adapter, "StartDiscovery");
    } else {
        const char *path = g_dbus_proxy_get_object_path(device);
        if (g_strcmp0(ble.device_path, path)) {
            link_lost();
            g_free(ble.device_path);
            ble.device_path = g_strdup(path);
        }
        if (!property_bool(device, "Connected")) {
            if (shared.connected)
                link_lost();
            call(device, "Connect");
        } else {
            if (!shared.connected)
                set_connected(true);
            if (ble.scanning && adapter)
                call(adapter, "StopDiscovery");
            else if (!ble.subscribed && property_bool(device, "ServicesResolved"))
                subscribe(objects);
        }
    }
    if (adapter)
        g_object_unref(adapter);
    if (device)
        g_object_unref(device);
    g_list_free_full(objects, g_object_unref);
    return G_SOURCE_CONTINUE;
}

/* ---- BlueZ signals ---- */

static void properties_changed(GDBusObjectManagerClient *manager, GDBusObjectProxy *object,
                               GDBusProxy *proxy, GVariant *changed,
                               const gchar *const *invalidated, gpointer unused) {
    (void)manager;
    (void)object;
    (void)invalidated;
    (void)unused;
    const char *path = g_dbus_proxy_get_object_path(proxy);
    const char *name = g_dbus_proxy_get_interface_name(proxy);
    gboolean connected;
    if (!g_strcmp0(path, ble.device_path) && !strcmp(name, "org.bluez.Device1") &&
        g_variant_lookup(changed, "Connected", "b", &connected) && !connected)
        link_lost();
    if (!shared.connected || g_strcmp0(path, ble.notify_path) ||
        strcmp(name, "org.bluez.GattCharacteristic1"))
        return;
    GVariant *value = g_variant_lookup_value(changed, "Value", G_VARIANT_TYPE("ay"));
    if (!value)
        return;
    gsize size;
    const guint8 *bytes = g_variant_get_fixed_array(value, &size, 1);
    g_mutex_lock(&shared.lock);
    radar_feed(&shared.decoder, bytes, size, frame_received, NULL);
    g_mutex_unlock(&shared.lock);
    g_variant_unref(value);
}

static void object_removed(GDBusObjectManager *manager, GDBusObject *object, gpointer unused) {
    (void)manager;
    (void)unused;
    const char *path = g_dbus_object_get_object_path(object);
    if (!g_strcmp0(path, ble.device_path) || !g_strcmp0(path, ble.notify_path))
        link_lost();
}

/* BlueZ restarted or stopped: start over from discovery. */
static void bluez_owner_changed(GObject *manager, GParamSpec *spec, gpointer unused) {
    (void)spec;
    (void)unused;
    gchar *owner =
        g_dbus_object_manager_client_get_name_owner(G_DBUS_OBJECT_MANAGER_CLIENT(manager));
    if (!owner) {
        link_lost();
        ble.scanning = false;
    }
    g_free(owner);
}

/* ---- thread entry and snapshot ---- */

static gboolean check_stop(gpointer unused) {
    (void)unused;
    if (!atomic_load(ble.stop))
        return G_SOURCE_CONTINUE;
    g_main_loop_quit(ble.loop);
    return G_SOURCE_REMOVE;
}

static void every(GSource *source, GSourceFunc callback) {
    g_source_set_callback(source, callback, NULL, NULL);
    g_source_attach(source, ble.context);
    g_source_unref(source);
}

static GDBusObjectManager *connect_bluez(void) {
    for (bool reported = false; !atomic_load(ble.stop);) {
        GError *error = NULL;
        GDBusObjectManager *bluez = g_dbus_object_manager_client_new_for_bus_sync(
            G_BUS_TYPE_SYSTEM, G_DBUS_OBJECT_MANAGER_CLIENT_FLAGS_DO_NOT_AUTO_START, "org.bluez",
            "/", NULL, NULL, NULL, NULL, &error);
        if (bluez)
            return bluez;
        if (!reported)
            fprintf(stderr, "Radar: BlueZ unavailable (%s); retrying every 5 s\n", error->message);
        reported = true;
        g_error_free(error);
        for (int i = 0; i < 50 && !atomic_load(ble.stop); i++)
            g_usleep(100000);
    }
    return NULL;
}

void radar_receiver_run(const char *address, const atomic_bool *stop) {
    ble.stop = stop;
    g_mutex_lock(&shared.lock);
    for (size_t i = 0; i < sizeof shared.address - 1 && address[i]; i++)
        shared.address[i] = g_ascii_toupper(address[i]);
    shared.configured = true;
    g_mutex_unlock(&shared.lock);
    /* BlueZ signals and call replies are delivered to the context that is the
     * thread default when the client is created. */
    ble.context = g_main_context_new();
    g_main_context_push_thread_default(ble.context);
    ble.loop = g_main_loop_new(ble.context, FALSE);
    ble.bluez = connect_bluez();
    if (ble.bluez) {
        g_signal_connect(ble.bluez, "interface-proxy-properties-changed",
                         G_CALLBACK(properties_changed), NULL);
        g_signal_connect(ble.bluez, "object-removed", G_CALLBACK(object_removed), NULL);
        g_signal_connect(ble.bluez, "notify::name-owner", G_CALLBACK(bluez_owner_changed), NULL);
        every(g_timeout_source_new_seconds(2), tick);
        every(g_timeout_source_new(200), check_stop);
        fprintf(stderr, "Address-pinned radar %s\n", shared.address);
        tick(NULL);
        g_main_loop_run(ble.loop);
        /* Dropping the client's D-Bus connection ends its discovery and notify sessions. */
        g_clear_object(&ble.bluez);
    }
    link_lost();
    g_clear_pointer(&ble.device_path, g_free);
    g_clear_pointer(&ble.loop, g_main_loop_unref);
    g_main_context_pop_thread_default(ble.context);
    g_clear_pointer(&ble.context, g_main_context_unref);
}

bool radar_address_valid(const char *text) {
    if (!text || strlen(text) != 17)
        return false;
    for (int i = 0; i < 17; i++)
        if (i % 3 == 2 ? text[i] != ':' : !g_ascii_isxdigit(text[i]))
            return false;
    return true;
}

static void add_number_or_null(cJSON *out, const char *key, bool known, double value) {
    if (known)
        cJSON_AddNumberToObject(out, key, value);
    else
        cJSON_AddNullToObject(out, key);
}

cJSON *radar_receiver_snapshot(void) {
    g_mutex_lock(&shared.lock);
    bool configured = shared.configured, connected = shared.connected,
         have_frame = shared.have_frame;
    bool ble_error = shared.ble_error;
    struct radar_frame frame = shared.frame;
    uint64_t frames = shared.frames, invalid = shared.decoder.errors,
             connections = shared.connections;
    int64_t wall_ms = shared.received_wall_ms,
            age_us = g_get_monotonic_time() - shared.received_mono_us;
    char address[sizeof shared.address];
    memcpy(address, shared.address, sizeof address);
    g_mutex_unlock(&shared.lock);

    bool stale = !have_frame || age_us >= STALE_US;
    const char *status = !configured      ? "disabled"
                         : !connected     ? "disconnected"
                         : !have_frame    ? "waiting"
                         : stale          ? "stale"
                         : !frame.present ? "radar_missing"
                                          : "ok";
    bool ok = !strcmp(status, "ok");
    unsigned level = 0;
    cJSON *targets = cJSON_CreateArray();
    for (unsigned i = 0; ok && i < frame.count; i++) {
        const struct radar_target *t = &frame.targets[i];
        double ttc;
        unsigned severity = radar_target_level(t, &ttc);
        if (severity > level)
            level = severity;
        cJSON *target = cJSON_CreateObject();
        cJSON_AddNumberToObject(target, "angle_deg", t->angle);
        cJSON_AddNumberToObject(target, "distance_m", t->distance);
        cJSON_AddNumberToObject(target, "direction", t->direction);
        cJSON_AddNumberToObject(target, "speed_kmh", t->speed);
        cJSON_AddNumberToObject(target, "snr", t->snr);
        add_number_or_null(target, "ttc_seconds", ttc >= 0, round(ttc * 1000) / 1000);
        cJSON_AddItemToArray(targets, target);
    }

    cJSON *out = cJSON_CreateObject();
    cJSON_AddNumberToObject(out, "schema_version", 1);
    cJSON_AddStringToObject(out, "source", "rear-radar");
    cJSON_AddStringToObject(out, "sensor", "LD2451");
    cJSON_AddStringToObject(out, "status", status);
    cJSON_AddBoolToObject(out, "connected", connected);
    cJSON_AddStringToObject(out, "device_address", address);
    cJSON_AddBoolToObject(out, "stale", stale);
    if (connected && !stale)
        cJSON_AddBoolToObject(out, "radar_present", frame.present);
    else
        cJSON_AddNullToObject(out, "radar_present");
    add_number_or_null(out, "received_at_ms", have_frame, (double)wall_ms);
    add_number_or_null(out, "age_seconds", have_frame, round(age_us / 1000.0) / 1000);
    add_number_or_null(out, "sequence", have_frame, frame.sequence);
    add_number_or_null(out, "alarm", ok, frame.alarm);
    cJSON_AddStringToObject(out, "warning", ok ? radar_warnings[level] : "UNKNOWN");
    add_number_or_null(out, "target_count", ok, frame.count);
    cJSON_AddItemToObject(out, "targets", targets);
    cJSON_AddNumberToObject(out, "frames_received", (double)frames);
    cJSON_AddNumberToObject(out, "invalid_frames", (double)invalid);
    cJSON_AddNumberToObject(out, "connections", (double)connections);
    if (ble_error)
        cJSON_AddStringToObject(out, "last_error", "BLE operation failed");
    else
        cJSON_AddNullToObject(out, "last_error");
    return out;
}
