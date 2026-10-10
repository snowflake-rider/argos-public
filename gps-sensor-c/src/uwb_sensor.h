#ifndef ARGOS_UWB_SENSOR_H
#define ARGOS_UWB_SENSOR_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <termios.h>

typedef struct {
    uint16_t peer_address;     /* Configured address, corrected from wire order. */
    uint16_t wire_address;
    double distance_cm;
    double snr_db;
    bool has_snr;
    bool sleep_mode;
    int slot;                 /* -1 for a responder packet. */
} uwb_reading;

typedef struct {
    int fd;
    struct termios original;
    char pending[4096];
    size_t length;
    bool dropping;
} uwb_sensor;

bool uwb_parse(const char *line, uwb_reading *reading);
/* Linux UART at 921600 baud, 8N1. Exclusive flock matches pyserial's lock. */
int uwb_open(uwb_sensor *sensor, const char *path);
void uwb_close(uwb_sensor *sensor);
/* 1 = complete line, 0 = timeout, -1 = I/O error. Drops oversized frames. */
int uwb_read_line(uwb_sensor *sensor, char *line, size_t size, int timeout_ms);
/* AT commands have no CR/LF terminator. Returns -1 on I/O/overflow/error reply. */
int uwb_command(uwb_sensor *sensor, const char *command, char *response,
                size_t size, int timeout_ms);
int64_t uwb_monotonic_ms(void);

#endif
