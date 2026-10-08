#define _POSIX_C_SOURCE 200809L
#include "gps_reader.h"
#include "gps_stream.h"
#include "gpsd_reader.h"
#include <errno.h>
#include <limits.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static volatile sig_atomic_t stopped;

static void stop_stream(int signal_number)
{
    (void)signal_number;
    stopped = 1;
}

// Temporary sink for explicitly requested dry runs. Replace with the server
// transport callback once its endpoint and protocol have been selected.
static int dry_run_sender(void *context, const uint8_t *data, size_t length)
{
    (void)data;
    size_t *count = context;
    ++*count;
    return fprintf(stderr, "Dry run: point %zu encoded (%zu bytes); not transmitted.\n",
                   *count, length) < 0 ? -1 : 0;
}

int main(int argc, char *argv[])
{
    int user_id = 0;
    bool dry_run = false, have_user = false, use_gpsd = false;
    const char *gpsd_port = "2947";
    const char *gpsd_device = "/dev/serial/by-id/usb-u-blox_AG_-_www.u-blox.com_u-blox_GNSS_receiver-if00";
    for (int i = 1; i < argc; ++i)
    {
        const char *arg = argv[i];
        if (strcmp(arg, "--dry-run") == 0 && !dry_run) { dry_run = true; continue; }
        if (strcmp(arg, "--backend") == 0 || strcmp(arg, "--gpsd-port") == 0 ||
            strcmp(arg, "--gpsd-device") == 0)
        {
            if (++i == argc) { fprintf(stderr, "Missing argument: %s\n", arg); return EXIT_FAILURE; }
            const char *value = argv[i];
            if (strcmp(arg, "--backend") == 0)
            {
                if (strcmp(value, "gpsd") == 0) use_gpsd = true;
                else if (strcmp(value, "nmea") == 0) use_gpsd = false;
                else { fprintf(stderr, "Unknown backend: %s\n", value); return EXIT_FAILURE; }
            }
            else if (strcmp(arg, "--gpsd-device") == 0) gpsd_device = value;
            else
            {
                char *end;
                errno = 0;
                long port = strtol(value, &end, 10);
                if (errno || end == value || *end || port < 1 || port > 65535)
                { fprintf(stderr, "Invalid GPSD port.\n"); return EXIT_FAILURE; }
                gpsd_port = value;
            }
            continue;
        }
        char *end;
        errno = 0;
        long value = strtol(arg, &end, 10);
        if (have_user || errno || end == arg || *end || value < 0 || value > INT_MAX)
        { fprintf(stderr, "Invalid argument or user_id: %s\n", arg); return EXIT_FAILURE; }
        user_id = (int)value;
        have_user = true;
    }
    if (!dry_run)
    {
        fprintf(stderr, "Server transport is not configured yet.\n"
                        "Usage: %s --dry-run [user_id] [--backend nmea|gpsd]\n"
                        "       [--gpsd-port PORT] [--gpsd-device PATH]\n", argv[0]);
        return EXIT_FAILURE;
    }

    struct sigaction action = {0};
    action.sa_handler = stop_stream;
    sigemptyset(&action.sa_mask);
    if (sigaction(SIGINT, &action, NULL) == -1 || sigaction(SIGTERM, &action, NULL) == -1)
    {
        perror("Cannot install shutdown handlers");
        return EXIT_FAILURE;
    }

    signal(SIGPIPE, SIG_IGN);
    size_t encoded = 0;
    gps_stream stream;
    if (init_gps_stream(&stream, user_id, dry_run_sender, &encoded) == -1)
        return EXIT_FAILURE;
    int fd = -1;
    if (use_gpsd)
    {
        if (prepare_gpsd_reader(gpsd_port, gpsd_device) != 0) return EXIT_FAILURE;
    }
    else
    {
        fd = prepare_gps_sensor();
        if (fd == -1) return EXIT_FAILURE;
    }

    fprintf(stderr, "Dry-run session %s, user %d. No data will be sent or saved.\n",
            stream.session_id, user_id);
    bool telemetry = getenv("GPS_TELEMETRY") != NULL;
    if (telemetry)
    {
        printf("{\"event\":\"ready\",\"pid\":%ld}\n", (long)getpid());
        fflush(stdout);
    }
    int result = EXIT_SUCCESS;
    // Dispatch each reading immediately; a future transport can implement batching.
    while (!stopped)
    {
        gps_data_point point;
        if ((use_gpsd ? read_gpsd(&point) : read_gps(fd, &point)) == -1)
        {
            if (!stopped)
            {
                fprintf(stderr, "GPS read failed or timed out.\n");
                result = EXIT_FAILURE;
            }
            break;
        }
        if (stopped)
            break;
        if (send_gps_stream(&stream, &point, 1) == -1)
        {
            fprintf(stderr, "GPS encoding or stream callback failed.\n");
            result = EXIT_FAILURE;
            break;
        }
        // Opt-in live telemetry goes to a pipe owned by the monitor, never to disk.
        if (telemetry)
        {
            printf("{\"event\":\"point\",\"count\":%zu,\"lat\":%.8f,\"lon\":%.8f,"
                   "\"speed_kmh\":%.3f,\"valid\":%s,\"queue_points\":0,"
                   "\"protobuf_capacity_bytes\":%d}\n", encoded,
                   point.latitude_deg, point.longitude_deg, point.speed_kmh,
                   point.position_valid ? "true" : "false", GPS_PROTOBUF_MAX_SIZE);
            fflush(stdout);
        }
    }
    if (use_gpsd) close_gpsd_reader();
    else if (close(fd) == -1)
    {
        perror("Cannot close GPS sensor");
        result = EXIT_FAILURE;
    }
    fprintf(stderr, "Dry run finished: %zu points encoded, 0 transmitted.\n", encoded);
    return result;
}
