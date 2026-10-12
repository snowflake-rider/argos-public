#include "find_module.h"
#include <stdio.h>
#include <signal.h>
#include <string.h>

int main(int argc, char **argv) {
    find_module_options options = {0};
    for (int i = 1; i < argc; ++i) {
        if (!strcmp(argv[i], "--help")) {
            puts("find-modules [--profile pi0805|pi2304|pi2305] [--gpsd-port PORT] [--gpsd-device PATH]");
            return 0;
        }
        if (i + 1 >= argc)
            return 2;
        const char *key = argv[i++], *value = argv[i];
        if (!strcmp(key, "--profile")) {
            if (strcmp(value, "pi0805") && strcmp(value, "pi2304") && strcmp(value, "pi2305"))
                return 2;
            options.hostname = value;
        } else if (!strcmp(key, "--gpsd-port"))
            options.gpsd_port = value;
        else if (!strcmp(key, "--gpsd-device"))
            options.gps_device = value;
        else
            return 2;
    }
    module_inventory inventory;
    signal(SIGPIPE, SIG_IGN);
    if (find_modules(&options, &inventory) < 0) {
        perror("find_modules");
        return 2;
    }
    find_module_print(stdout, &inventory);
    return find_module_has_port(&inventory.gps) ? 0 : 1;
}
