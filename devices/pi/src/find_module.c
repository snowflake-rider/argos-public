#define _POSIX_C_SOURCE 200809L
#define _XOPEN_SOURCE   700
#include "find_module.h"

#include <gps.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <poll.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

static void describe(module_port *module, module_state state, const char *detail) {
    module->state = state;
    snprintf(module->detail, sizeof module->detail, "%s", detail);
}

static bool copy_path(module_port *module, const char *path) {
    if (!path || !*path || strlen(path) >= sizeof module->path) {
        describe(module, MODULE_ERROR, "invalid or overlong device path");
        return false;
    }
    strcpy(module->path, path);
    return true;
}

static double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1000.0 + ts.tv_nsec / 1000000.0;
}

static void gps_from_daemon(const char *port, unsigned timeout, module_port *out) {
    struct gps_data_t gps;
    memset(&gps, 0, sizeof gps);
    if (gps_open("127.0.0.1", port, &gps) != 0) {
        describe(out, MODULE_MISSING, "localhost GPSD unavailable; start GPSD first");
        return;
    }
    int flags = fcntl(gps.gps_fd, F_GETFL);
    if (flags < 0 || fcntl(gps.gps_fd, F_SETFL, flags | O_NONBLOCK) < 0 ||
        gps_send(&gps, "?DEVICES;\n") < 0) {
        describe(out, MODULE_ERROR, "cannot request GPSD device inventory");
        gps_close(&gps);
        return;
    }
    double deadline = now_ms() + timeout;
    describe(out, MODULE_MISSING, "GPSD did not identify a GNSS receiver");
    while (now_ms() < deadline) {
        int us = (int)((deadline - now_ms()) * 1000);
        if (us <= 0)
            break;
        if (us > 100000)
            us = 100000;
        if (!gps_waiting(&gps, us))
            continue;
        gps.set = 0;
        int count = gps_read(&gps, NULL, 0);
        if (count < 0) {
            describe(out, MODULE_ERROR, "GPSD disconnected during discovery");
            break;
        }
        if (count == 0) {
            struct pollfd fd = {.fd = gps.gps_fd, .events = POLLIN};
            (void)poll(&fd, 1, us / 1000);
            continue;
        }
        if (!(gps.set & DEVICELIST_SET))
            continue;
        for (int i = 0; i < gps.devices.ndevices && i < MAXUSERDEVS; ++i) {
            const struct devconfig_t *device = &gps.devices.list[i];
            /* AIS/RTCM sources and unclassified serial devices are not GPS. */
            if (!(device->flags & SEEN_GPS) || !device->path[0] || device->activated.tv_sec <= 0)
                continue;
            if (out->state == MODULE_FOUND && strcmp(out->path, device->path)) {
                out->path[0] = '\0';
                out->baud = 0;
                describe(out, MODULE_AMBIGUOUS,
                         "multiple GPS receivers; select one with --gpsd-device");
                break;
            }
            if (!copy_path(out, device->path))
                break;
            out->baud = device->baudrate;
            describe(out, MODULE_FOUND, "GNSS source identified by GPSD (fix not required)");
        }
        break;
    }
    gps_close(&gps);
}

static bool read_text(const char *path, char *text, size_t size) {
    FILE *file = fopen(path, "rb");
    if (!file)
        return false;
    size_t n = fread(text, 1, size - 1, file);
    bool ok = !ferror(file) && !(!feof(file) && n == size - 1);
    fclose(file);
    text[n] = '\0';
    while (n && (text[n - 1] == '\n' || text[n - 1] == '\r' || text[n - 1] == '\0'))
        text[--n] = '\0';
    return ok && n > 0;
}

static bool char_device(const char *path) {
    struct stat st;
    return stat(path, &st) == 0 && S_ISCHR(st.st_mode);
}

/* Match all three attributes: 1a86:55d4 alone only identifies a serial bridge. */
static bool uwb_identity(const char *sys, const char *tty, const char *serial) {
    char path[MODULE_PATH_SIZE], parent[MODULE_PATH_SIZE];
    if (snprintf(path, sizeof path, "%s/class/tty/%s/device", sys, tty) >= (int)sizeof path ||
        !realpath(path, parent))
        return false;
    for (;;) {
        char vendor[32], product[32], number[128];
        if (snprintf(path, sizeof path, "%s/idVendor", parent) >= (int)sizeof path)
            return false;
        bool v = read_text(path, vendor, sizeof vendor);
        if (snprintf(path, sizeof path, "%s/idProduct", parent) >= (int)sizeof path)
            return false;
        bool p = read_text(path, product, sizeof product);
        if (snprintf(path, sizeof path, "%s/serial", parent) >= (int)sizeof path)
            return false;
        bool s = read_text(path, number, sizeof number);
        if (v && p && s)
            return !strcmp(vendor, "1a86") && !strcmp(product, "55d4") && !strcmp(number, serial);
        char *slash = strrchr(parent, '/');
        if (!slash || slash == parent)
            break;
        *slash = '\0';
    }
    return false;
}

static void find_uwb(const char *dev, const char *sys, const char *serial, module_port *out) {
    char directory[MODULE_PATH_SIZE];
    if (snprintf(directory, sizeof directory, "%s/serial/by-id", dev) >= (int)sizeof directory) {
        describe(out, MODULE_ERROR, "device root is too long");
        return;
    }
    DIR *dir = opendir(directory);
    if (!dir) {
        describe(out, errno == ENOENT ? MODULE_MISSING : MODULE_ERROR,
                 "USB serial directory unavailable");
        return;
    }
    struct dirent *entry;
    while ((entry = readdir(dir))) {
        if (entry->d_name[0] == '.')
            continue;
        char path[MODULE_PATH_SIZE], target[MODULE_PATH_SIZE];
        if (snprintf(path, sizeof path, "%s/%s", directory, entry->d_name) >= (int)sizeof path ||
            !realpath(path, target) || !char_device(path))
            continue;
        const char *tty = strrchr(target, '/');
        if (!tty || !uwb_identity(sys, tty + 1, serial))
            continue;
        if (out->state == MODULE_FOUND) {
            char first[MODULE_PATH_SIZE];
            if (realpath(out->path, first) && !strcmp(first, target))
                continue;
            out->path[0] = '\0';
            out->baud = 0;
            describe(out, MODULE_AMBIGUOUS, "multiple interfaces match registered UWB identity");
            break;
        }
        if (!copy_path(out, path))
            break;
        out->baud = 921600;
        describe(out, MODULE_FOUND, "registered EBYTE USB adapter; ranging not tested");
    }
    closedir(dir);
}

static void find_lora(const char *dev, const char *sys, module_port *out) {
    char path[MODULE_PATH_SIZE], alias[MODULE_PATH_SIZE], expected[MODULE_PATH_SIZE];
    if (snprintf(path, sizeof path, "%s/firmware/devicetree/base/aliases/serial0", sys) >=
            (int)sizeof path ||
        !read_text(path, alias, sizeof alias) ||
        snprintf(path, sizeof path, "%s/firmware/devicetree/base%s", sys, alias) >=
            (int)sizeof path ||
        !realpath(path, expected)) {
        describe(out, MODULE_MISSING, "LoRa UART0 device-tree alias unavailable");
        return;
    }
    if (snprintf(path, sizeof path, "%s/class/tty", sys) >= (int)sizeof path)
        return;
    DIR *dir = opendir(path);
    if (!dir)
        return;
    struct dirent *entry;
    while ((entry = readdir(dir))) {
        if (strncmp(entry->d_name, "ttyAMA", 6))
            continue;
        char target[MODULE_PATH_SIZE];
        if (snprintf(path, sizeof path, "%s/class/tty/%s/device/of_node", sys, entry->d_name) >=
                (int)sizeof path ||
            !realpath(path, target) || strcmp(target, expected))
            continue;
        if (snprintf(path, sizeof path, "%s/%s", dev, entry->d_name) >= (int)sizeof path ||
            !char_device(path))
            continue;
        if (!copy_path(out, path))
            break;
        out->baud = 115200;
        describe(out, MODULE_CONFIGURED,
                 "REYAX UART from pi0805 wiring; module response not probed");
        break;
    }
    closedir(dir);
}

int find_modules(const find_module_options *options, module_inventory *out) {
    find_module_options defaults = {0};
    if (!options)
        options = &defaults;
    if (!out || options->timeout_ms > 10000) {
        errno = EINVAL;
        return -1;
    }
    const char *dev = options->dev_root ? options->dev_root : "/dev";
    const char *sys = options->sys_root ? options->sys_root : "/sys";
    const char *port = options->gpsd_port ? options->gpsd_port : "2947";
    char *end;
    errno = 0;
    long number = strtol(port, &end, 10);
    if (errno || end == port || *end || number < 1 || number > 65535 || !*dev || !*sys ||
        strlen(dev) > MODULE_PATH_SIZE / 2 || strlen(sys) > MODULE_PATH_SIZE / 2) {
        errno = EINVAL;
        return -1;
    }
    memset(out, 0, sizeof *out);
    if (options->hostname) {
        if (strlen(options->hostname) >= sizeof out->hostname) {
            errno = ENAMETOOLONG;
            return -1;
        }
        strcpy(out->hostname, options->hostname);
    } else if (gethostname(out->hostname, sizeof out->hostname - 1) < 0)
        return -1;
    char host[sizeof out->hostname];
    strcpy(host, out->hostname);
    char *dot = strchr(host, '.');
    if (dot)
        *dot = '\0';
    bool rider1 = !strcmp(host, "pi0805") || !strcmp(host, "rider1-pi");
    bool rider2_pi5 = !strcmp(host, "pi2305");
    bool rider2 = rider2_pi5 || !strcmp(host, "pi2304") || !strcmp(host, "pi23") ||
                  !strcmp(host, "rider2-pi");
    strcpy(out->profile, rider1 ? "pi0805" : rider2_pi5 ? "pi2305" : rider2 ? "pi2304" : "unknown");
    describe(&out->gps, MODULE_MISSING, "no GNSS receiver identified");
    describe(&out->uwb, rider1 || rider2 ? MODULE_MISSING : MODULE_NOT_EXPECTED,
             rider1 || rider2 ? "registered UWB adapter not connected"
                              : "no UWB registration for this host");
    describe(&out->lora, rider1 || rider2 ? MODULE_MISSING : MODULE_NOT_EXPECTED,
             rider1 || rider2 ? "configured LoRa UART not present"
                              : "LoRa not expected on this host");
    if (options->gps_device && strcmp(options->gps_device, "auto")) {
        if (copy_path(&out->gps, options->gps_device))
            describe(&out->gps, MODULE_CONFIGURED, "explicit GPSD source override");
    } else {
        gps_from_daemon(port, options->timeout_ms ? options->timeout_ms : 1500, &out->gps);
    }
    if (rider1 || rider2)
        find_uwb(dev, sys, rider1 ? "5CDB259119" : "5CDB259220", &out->uwb);
    if (rider1)
        find_lora(dev, sys, &out->lora);
    if (rider2) {
        char path[MODULE_PATH_SIZE];
        /* Pi 5's serial0 is the separate debug UART, not GPIO14/15. */
        const char *uart = rider2_pi5 ? "ttyAMA0" : "ttyS0";
        if (snprintf(path, sizeof path, "%s/%s", dev, uart) < (int)sizeof path &&
            char_device(path) && copy_path(&out->lora, path)) {
            out->lora.baud = 115200;
            describe(&out->lora, MODULE_CONFIGURED,
                     rider2_pi5
                         ? "REYAX UART from pi2305 GPIO14/15 wiring; module response not probed"
                         : "REYAX UART from pi2304 GPIO14/15 wiring; module response not probed");
        }
    }
    return 0;
}

bool find_module_has_port(const module_port *module) {
    return module && module->path[0] &&
           (module->state == MODULE_FOUND || module->state == MODULE_CONFIGURED);
}

const char *find_module_state_name(module_state state) {
    switch (state) {
    case MODULE_NOT_EXPECTED:
        return "not-expected";
    case MODULE_MISSING:
        return "missing";
    case MODULE_FOUND:
        return "found";
    case MODULE_CONFIGURED:
        return "configured";
    case MODULE_AMBIGUOUS:
        return "ambiguous";
    case MODULE_ERROR:
        return "error";
    }
    return "error";
}

void find_module_print(FILE *stream, const module_inventory *inventory) {
    fprintf(stream, "Modules: host=%s profile=%s\n", inventory->hostname, inventory->profile);
    const module_port *ports[] = {&inventory->gps, &inventory->uwb, &inventory->lora};
    const char *names[] = {"GPS", "UWB", "LoRa"};
    for (size_t i = 0; i < 3; ++i)
        fprintf(stream, "  %s: %s path=%s baud=%u (%s)\n", names[i],
                find_module_state_name(ports[i]->state), ports[i]->path[0] ? ports[i]->path : "-",
                ports[i]->baud, ports[i]->detail);
}
