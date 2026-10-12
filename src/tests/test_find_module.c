#define _XOPEN_SOURCE 700
#include "find_module.h"
#include <arpa/inet.h>
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <assert.h>
#include <errno.h>
#include <ftw.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static double now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}
static void pause_ms(long ms) {
    struct timespec t = {ms / 1000, ms % 1000 * 1000000};
    nanosleep(&t, NULL);
}
static void send_all(int fd, const char *text, size_t n) {
    while (n) {
        ssize_t sent = write(fd, text, n);
        assert(sent > 0);
        text += sent;
        n -= (size_t)sent;
    }
}
/* A real TCP/libgps exchange, including a split JSON packet and a stalled
 * partial response. The peer verifies discovery never asks for WATCH. */
static module_inventory discover(const char *devices, bool stall) {
    int listener = socket(AF_INET, SOCK_STREAM, 0);
    assert(listener >= 0);
    struct sockaddr_in addr = {.sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    assert(bind(listener, (struct sockaddr *)&addr, sizeof addr) == 0);
    socklen_t length = sizeof addr;
    assert(getsockname(listener, (struct sockaddr *)&addr, &length) == 0);
    assert(listen(listener, 1) == 0);
    pid_t child = fork();
    assert(child >= 0);
    if (!child) {
        alarm(3);
        int fd = accept(listener, NULL, NULL);
        assert(fd >= 0);
        char request[128] = {0};
        size_t used = 0;
        while (!strchr(request, '\n')) {
            ssize_t n = read(fd, request + used, sizeof request - 1 - used);
            assert(n > 0);
            used += (size_t)n;
            assert(used < sizeof request - 1);
        }
        assert(strstr(request, "?DEVICES;") && !strstr(request, "WATCH"));
        const char *prefix = "{\"class\":\"DEVICES\",\"devices\":[";
        send_all(fd, prefix, strlen(prefix));
        pause_ms(stall ? 400 : 20);
        if (!stall) {
            send_all(fd, devices, strlen(devices));
            send_all(fd, "]}\r\n", 4);
            pause_ms(30);
        }
        close(fd);
        close(listener);
        _exit(0);
    }
    close(listener);
    char port[16];
    snprintf(port, sizeof port, "%u", ntohs(addr.sin_port));
    find_module_options options = {.hostname = "pi2304",
                                   .gpsd_port = port,
                                   .dev_root = "/nonexistent-argos-test",
                                   .sys_root = "/nonexistent-argos-test",
                                   .timeout_ms = 150};
    module_inventory inventory;
    double start = now();
    assert(find_modules(&options, &inventory) == 0);
    assert(now() - start < 0.8);
    int status;
    assert(waitpid(child, &status, 0) == child);
    assert(WIFEXITED(status) && WEXITSTATUS(status) == 0);
    return inventory;
}
#define GPS                                                                                        \
    "{\"class\":\"DEVICE\",\"path\":\"/dev/"                                                       \
    "ttyAMA3\",\"flags\":1,\"activated\":\"2026-10-10T00:00:00Z\",\"bps\":9600}"
#define GPS2                                                                                       \
    "{\"class\":\"DEVICE\",\"path\":\"/dev/"                                                       \
    "ttyACM0\",\"flags\":1,\"activated\":\"2026-10-10T00:00:00Z\"}"
#define AIS                                                                                        \
    "{\"class\":\"DEVICE\",\"path\":\"/dev/"                                                       \
    "ais\",\"flags\":8,\"activated\":\"2026-10-10T00:00:00Z\"}"
#define INACTIVE "{\"class\":\"DEVICE\",\"path\":\"/dev/off\",\"flags\":1}"

static char root[] = "/tmp/argos-find-module-XXXXXX";
static void path_for(char *out, size_t size, const char *relative) {
    assert(snprintf(out, size, "%s/%s", root, relative) < (int)size);
}
static void directory(const char *relative) {
    char path[4096];
    path_for(path, sizeof path, relative);
    assert(mkdir(path, 0700) == 0);
}
static void file(const char *relative, const char *value) {
    char path[4096];
    path_for(path, sizeof path, relative);
    FILE *f = fopen(path, "wb");
    assert(f);
    assert(fwrite(value, 1, strlen(value), f) == strlen(value));
    assert(fclose(f) == 0);
}
static void link_to(const char *relative, const char *target, bool absolute) {
    char path[4096], dest[4096];
    path_for(path, sizeof path, relative);
    if (absolute)
        snprintf(dest, sizeof dest, "%s", target);
    else
        path_for(dest, sizeof dest, target);
    assert(symlink(dest, path) == 0);
}
static int remove_entry(const char *path, const struct stat *st, int type, struct FTW *walk) {
    (void)st;
    (void)type;
    (void)walk;
    return remove(path);
}
static void filesystem_tests(void) {
    assert(mkdtemp(root));
    const char *dirs[] = {"dev",
                          "dev/serial",
                          "dev/serial/by-id",
                          "sys",
                          "sys/class",
                          "sys/class/tty",
                          "sys/class/tty/null",
                          "sys/class/tty/zero",
                          "sys/usb",
                          "sys/usb/interface",
                          "sys/usb2",
                          "sys/firmware",
                          "sys/firmware/devicetree",
                          "sys/firmware/devicetree/base",
                          "sys/firmware/devicetree/base/aliases",
                          "sys/firmware/devicetree/base/uart",
                          "sys/class/tty/ttyAMA7",
                          "sys/class/tty/ttyAMA7/device"};
    for (size_t i = 0; i < sizeof dirs / sizeof *dirs; ++i)
        directory(dirs[i]);
    link_to("dev/serial/by-id/registered", "/dev/null", true);
    link_to("dev/serial/by-id/duplicate", "/dev/null", true);
    link_to("dev/serial/by-id/dangling", "/nonexistent-argos", true);
    link_to("sys/class/tty/null/device", "sys/usb/interface", false);
    file("sys/usb/idVendor", "1a86\n");
    file("sys/usb/idProduct", "55d4\n");
    file("sys/usb/serial", "5CDB259119\n");
    file("sys/firmware/devicetree/base/aliases/serial0", "/uart");
    link_to("sys/class/tty/ttyAMA7/device/of_node", "sys/firmware/devicetree/base/uart", false);
    link_to("dev/ttyAMA7", "/dev/null", true);
    char dev[4096], sys[4096];
    path_for(dev, sizeof dev, "dev");
    path_for(sys, sizeof sys, "sys");
    find_module_options options = {.hostname = "pi0805.tail.example",
                                   .gps_device = "/dev/replay",
                                   .dev_root = dev,
                                   .sys_root = sys};
    module_inventory out;
    assert(find_modules(&options, &out) == 0);
    assert(!strcmp(out.profile, "pi0805") && out.gps.state == MODULE_CONFIGURED);
    assert(out.uwb.state == MODULE_FOUND && out.uwb.baud == 921600);
    assert(out.lora.state == MODULE_CONFIGURED && strstr(out.lora.path, "ttyAMA7"));
    options.hostname = "pi2305.tail.example";
    assert(find_modules(&options, &out) == 0 && !strcmp(out.profile, "pi2305"));
    /* Rider 2 must not borrow Rider 1's USB adapter or arbitrary UART alias. */
    assert(out.uwb.state == MODULE_MISSING && out.lora.state == MODULE_MISSING);
    options.hostname = "pi2304";
    assert(find_modules(&options, &out) == 0);
    assert(out.uwb.state == MODULE_MISSING && out.lora.state == MODULE_MISSING);
    link_to("dev/ttyS0", "/dev/null", true);
    assert(find_modules(&options, &out) == 0);
    char expected_lora[4096];
    path_for(expected_lora, sizeof expected_lora, "dev/ttyS0");
    assert(out.lora.state == MODULE_CONFIGURED && out.lora.baud == 115200);
    assert(!strcmp(out.lora.path, expected_lora));
    file("sys/usb/serial", "5CDB259220");
    assert(find_modules(&options, &out) == 0 && out.uwb.state == MODULE_FOUND);
    options.hostname = "pi2305";
    link_to("dev/ttyAMA10", "/dev/null", true);
    link_to("dev/serial0", "dev/ttyAMA10", false);
    assert(find_modules(&options, &out) == 0);
    assert(out.uwb.state == MODULE_FOUND && out.uwb.baud == 921600);
    /* Neither the old Pi 4 UART nor the Pi 5 debug UART is the LoRa port. */
    assert(out.lora.state == MODULE_MISSING && !find_module_has_port(&out.lora));
    link_to("dev/ttyAMA0", "/dev/zero", true);
    assert(find_modules(&options, &out) == 0);
    path_for(expected_lora, sizeof expected_lora, "dev/ttyAMA0");
    assert(out.lora.state == MODULE_CONFIGURED && out.lora.baud == 115200);
    assert(!strcmp(out.lora.path, expected_lora));
    options.hostname = "unassigned-pi";
    assert(find_modules(&options, &out) == 0 && !strcmp(out.profile, "unknown"));
    assert(out.uwb.state == MODULE_NOT_EXPECTED && out.lora.state == MODULE_NOT_EXPECTED);
    options.hostname = "pi2304";
    file("sys/usb/idProduct", "0000");
    assert(find_modules(&options, &out) == 0 && out.uwb.state == MODULE_MISSING);
    file("sys/usb/idProduct", "55d4");
    link_to("dev/serial/by-id/second-interface", "/dev/zero", true);
    link_to("sys/class/tty/zero/device", "sys/usb2", false);
    file("sys/usb2/idVendor", "1a86");
    file("sys/usb2/idProduct", "55d4");
    file("sys/usb2/serial", "5CDB259220");
    assert(find_modules(&options, &out) == 0 && out.uwb.state == MODULE_AMBIGUOUS);
    assert(!find_module_has_port(&out.uwb));
    options.gpsd_port = "65536";
    assert(find_modules(&options, &out) == -1 && errno == EINVAL);
    assert(nftw(root, remove_entry, 16, FTW_DEPTH | FTW_PHYS) == 0);
}
int main(void) {
    module_inventory out = discover(AIS "," INACTIVE "," GPS, false);
    assert(out.gps.state == MODULE_FOUND && out.gps.baud == 9600);
    assert(!strcmp(out.gps.path, "/dev/ttyAMA3") && find_module_has_port(&out.gps));
    out = discover(GPS "," GPS, false);
    assert(out.gps.state == MODULE_FOUND);
    out = discover(GPS "," GPS2, false);
    assert(out.gps.state == MODULE_AMBIGUOUS);
    assert(!find_module_has_port(&out.gps));
    out = discover(AIS "," INACTIVE, false);
    assert(out.gps.state == MODULE_MISSING);
    out = discover("", true);
    assert(out.gps.state == MODULE_MISSING);
    filesystem_tests();
    puts("PASS: GPSD fragmented inventory, no-fix discovery, source ambiguity, inactive/AIS "
         "exclusion, bounded partial response; USB identity/deduplication and UART mapping/profile "
         "checks");
}
