/* Private JSON frontend to the existing read-only hardware discovery library.
 * Keeping it in cli/build avoids replacing any existing sensor executable. */
#include "find_module.h"
#include "cJSON.h"
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, char **argv) {
    find_module_options options = {0};
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--json"))
            continue;
        if (!strcmp(argv[i], "--profile") && i + 1 < argc) {
            const char *profile = argv[++i];
            if (strcmp(profile, "pi0805") && strcmp(profile, "pi2304") && strcmp(profile, "pi2305"))
                return 2;
            options.hostname = profile;
        } else
            return 2;
    }
    signal(SIGPIPE, SIG_IGN);
    module_inventory inventory;
    if (find_modules(&options, &inventory) < 0)
        return 1;
    cJSON *root = cJSON_CreateObject();
    cJSON_AddNumberToObject(root, "schema_version", 1);
    cJSON_AddStringToObject(root, "host", inventory.hostname);
    cJSON_AddStringToObject(root, "profile", inventory.profile);
    cJSON *sensors = cJSON_AddObjectToObject(root, "sensors");
    const module_port *ports[] = {&inventory.gps, &inventory.uwb, &inventory.lora};
    const char *names[] = {"gps", "uwb", "lora"};
    for (size_t i = 0; i < 3; i++) {
        cJSON *sensor = cJSON_AddObjectToObject(sensors, names[i]);
        cJSON_AddStringToObject(sensor, "state", find_module_state_name(ports[i]->state));
        if (ports[i]->path[0])
            cJSON_AddStringToObject(sensor, "path", ports[i]->path);
        else
            cJSON_AddNullToObject(sensor, "path");
        cJSON_AddNumberToObject(sensor, "baud", ports[i]->baud);
        cJSON_AddStringToObject(sensor, "detail", ports[i]->detail);
    }
    char *json = cJSON_PrintUnformatted(root);
    int code = json ? 0 : 1;
    if (json) {
        puts(json);
        free(json);
    }
    cJSON_Delete(root);
    return code;
}
