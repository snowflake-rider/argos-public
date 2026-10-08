#define _GNU_SOURCE
#include "osrm_client.h"

#include <errno.h>
#include <fcntl.h>
#include <locale.h>
#include <math.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;

static int valid_position(double latitude, double longitude)
{
    return isfinite(latitude) && fabs(latitude) <= 90 &&
           isfinite(longitude) && fabs(longitude) <= 180;
}

/* Keep pipe descriptors separate from stdin/stdout/stderr, even in a daemon
 * whose standard descriptors have been closed. */
static int response_pipe(int descriptors[2])
{
    if (pipe2(descriptors, O_CLOEXEC) != 0)
        return -1;
    for (int i = 0; i < 2; ++i)
    {
        if (descriptors[i] < 3)
        {
            int replacement = fcntl(descriptors[i], F_DUPFD_CLOEXEC, 3);
            if (replacement == -1)
            {
                close(descriptors[0]);
                close(descriptors[1]);
                return -1;
            }
            close(descriptors[i]);
            descriptors[i] = replacement;
        }
    }
    return 0;
}

osrm_status osrm_request_route(const gps_data_point *current,
                               double destination_latitude_deg,
                               double destination_longitude_deg,
                               const osrm_options *options,
                               char *json, size_t json_capacity,
                               size_t *json_size)
{
    if (json_size) *json_size = 0;
    if (json && json_capacity) json[0] = '\0';
    osrm_options config = options ? *options : OSRM_OPTIONS_DEFAULT;
    if (!current || !current->position_valid ||
        !valid_position(current->latitude_deg, current->longitude_deg) ||
        !valid_position(destination_latitude_deg, destination_longitude_deg) ||
        !json || json_capacity < 2 || !json_size ||
        config.port == 0 || config.port > 65535 ||
        config.timeout_seconds == 0 || config.timeout_seconds > 120 ||
        config.snap_radius_m == 0 || config.snap_radius_m > 10000)
        return OSRM_INVALID_ARGUMENT;

    /* OSRM expects longitude,latitude and decimal dots regardless of locale.
     * A thread-local locale avoids changing the rest of the application's locale. */
    locale_t numeric = newlocale(LC_NUMERIC_MASK, "C", (locale_t)0);
    if (!numeric) return OSRM_IO_ERROR;
    locale_t previous = uselocale(numeric);
    if (!previous)
    {
        freelocale(numeric);
        return OSRM_IO_ERROR;
    }
    char url[512], timeout[16];
    int length = snprintf(url, sizeof url,
        "http://127.0.0.1:%u/route/v1/bike/%.8f,%.8f;%.8f,%.8f"
        "?overview=full&geometries=geojson&steps=true&alternatives=false"
        "&radiuses=%u;%u",
        config.port, current->longitude_deg, current->latitude_deg,
        destination_longitude_deg, destination_latitude_deg,
        config.snap_radius_m, config.snap_radius_m);
    uselocale(previous);
    freelocale(numeric);
    if (length < 0 || (size_t)length >= sizeof url) return OSRM_INVALID_ARGUMENT;
    snprintf(timeout, sizeof timeout, "%u", config.timeout_seconds);

    int descriptors[2];
    if (response_pipe(descriptors) != 0) return OSRM_IO_ERROR;
    posix_spawn_file_actions_t actions;
    int error = posix_spawn_file_actions_init(&actions);
    if (error)
    {
        close(descriptors[0]);
        close(descriptors[1]);
        return OSRM_IO_ERROR;
    }
    error = posix_spawn_file_actions_adddup2(&actions, descriptors[1], STDOUT_FILENO);
    if (!error) error = posix_spawn_file_actions_addclose(&actions, descriptors[0]);
    if (!error) error = posix_spawn_file_actions_addclose(&actions, descriptors[1]);
    if (!error) error = posix_spawn_file_actions_addopen(&actions, STDIN_FILENO, "/dev/null", O_RDONLY, 0);

    /* --disable must be first: ignore curlrc. Bypass proxy environment variables
     * for this local service. Arguments are passed directly, never to a shell. */
    char *argv[] = {"curl", "--disable", "--silent", "--fail-with-body",
                    "--globoff", "--noproxy", "*", "--proto", "=http",
                    "--location", "--max-redirs", "0",
                    "--connect-timeout", timeout, "--max-time", timeout,
                    "--url", url, NULL};
    pid_t child = -1;
    if (!error) error = posix_spawnp(&child, "curl", &actions, NULL, argv, environ);
    posix_spawn_file_actions_destroy(&actions);
    close(descriptors[1]);
    if (error)
    {
        close(descriptors[0]);
        return OSRM_IO_ERROR;
    }

    size_t used = 0;
    osrm_status result = OSRM_OK;
    for (;;)
    {
        // Read one extra byte at the limit to distinguish exact fit from overflow.
        char extra;
        size_t remaining = json_capacity - 1 - used;
        ssize_t count = read(descriptors[0], remaining ? json + used : &extra,
                             remaining ? (remaining < 8192 ? remaining : 8192) : 1);
        if (count < 0 && errno == EINTR) continue;
        if (count < 0) { result = OSRM_IO_ERROR; break; }
        if (count == 0) break;
        if (!remaining) { result = OSRM_RESPONSE_TOO_LARGE; break; }
        used += (size_t)count;
    }
    close(descriptors[0]);
    // Stop and reap the child even when the caller's buffer is too small.
    if (result != OSRM_OK) kill(child, SIGKILL);
    int status;
    pid_t waited;
    do { waited = waitpid(child, &status, 0); } while (waited == -1 && errno == EINTR);
    if (result == OSRM_OK)
    {
        if (waited == -1 || !WIFEXITED(status)) result = OSRM_IO_ERROR;
        else if (WEXITSTATUS(status) == 28) result = OSRM_TIMEOUT;
        else if (WEXITSTATUS(status) == 22) result = OSRM_HTTP_ERROR;
        else if (WEXITSTATUS(status) != 0 || !used) result = OSRM_IO_ERROR;
    }
    if (result != OSRM_OK && result != OSRM_HTTP_ERROR) used = 0;
    json[used] = '\0';
    *json_size = used;
    return result;
}

const char *osrm_status_message(osrm_status status)
{
    switch (status)
    {
    case OSRM_OK: return "OSRM response received; check the JSON code and routes";
    case OSRM_INVALID_ARGUMENT: return "Invalid GPS position, destination, options, or output buffer";
    case OSRM_IO_ERROR: return "Could not run curl or complete the OSRM request";
    case OSRM_HTTP_ERROR: return "OSRM returned an HTTP error; see the JSON response";
    case OSRM_TIMEOUT: return "OSRM request timed out";
    case OSRM_RESPONSE_TOO_LARGE: return "OSRM response exceeds the output buffer";
    default: return "Unknown OSRM client status";
    }
}
