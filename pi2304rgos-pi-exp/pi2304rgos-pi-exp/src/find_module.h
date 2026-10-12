#pragma once

#include <stdbool.h>
#include <stdio.h>

#define MODULE_PATH_SIZE 4096

typedef enum {
    MODULE_NOT_EXPECTED,
    MODULE_MISSING,
    MODULE_FOUND,
    MODULE_CONFIGURED,
    MODULE_AMBIGUOUS,
    MODULE_ERROR
} module_state;

typedef struct {
    module_state state;
    char path[MODULE_PATH_SIZE];
    unsigned baud;
    char detail[192];
} module_port;

typedef struct {
    /* NULL fields use the host name, localhost:2947, /dev and /sys. */
    const char *hostname;
    const char *gpsd_port;
    const char *gps_device; /* Explicit GPSD path; preserves replay/override support. */
    const char *dev_root;
    const char *sys_root;
    unsigned timeout_ms; /* 0 means 1500; maximum 10000. */
} find_module_options;

typedef struct {
    char hostname[128];
    char profile[16];
    module_port gps;
    module_port uwb;
    module_port lora;
} module_inventory;

/* Read-only discovery. Never opens serial ports, changes termios, sends AT
 * commands, or starts/stops services. GPS comes from libgps DEVICES; known UWB
 * adapters from stable USB identity; LoRa from the board's UART device tree.
 * MODULE_CONFIGURED explicitly does not confirm a responding physical module.
 * Return -1 only for invalid arguments; inspect each module's state for results. */
int find_modules(const find_module_options *options, module_inventory *result);
bool find_module_has_port(const module_port *module);
const char *find_module_state_name(module_state state);
void find_module_print(FILE *stream, const module_inventory *inventory);
