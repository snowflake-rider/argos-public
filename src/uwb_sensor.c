#define _DEFAULT_SOURCE
#define _POSIX_C_SOURCE 200809L
#include "uwb_sensor.h"

#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <poll.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <time.h>
#include <unistd.h>

static bool number(const char **cursor, const char *unit, double *value) {
    const char *start = *cursor;
    const char *p = start;
    if (*p == '-')
        ++p;
    if (!isdigit((unsigned char)*p))
        return false;
    while (isdigit((unsigned char)*p))
        ++p;
    if (*p == '.') {
        ++p;
        if (!isdigit((unsigned char)*p))
            return false;
        while (isdigit((unsigned char)*p))
            ++p;
    }
    if (strncmp(p, unit, strlen(unit)) != 0)
        return false;
    errno = 0;
    char *end;
    *value = strtod(start, &end);
    if (errno || !isfinite(*value) || end != p)
        return false;
    *cursor = p + strlen(unit);
    return true;
}

bool uwb_parse(const char *line, uwb_reading *out) {
    if (!line || !out)
        return false;
    uwb_reading r = {.slot = -1};
    const char *p = line;
    if (*p == 'L') {
        r.sleep_mode = true;
        ++p;
    }
    if (*p++ != 'P')
        return false;
    if (*p >= '0' && *p <= '4')
        r.slot = *p++ - '0';
    if (*p++ != ',')
        return false;
    unsigned wire = 0;
    for (int i = 0; i < 4; ++i) {
        unsigned char c = (unsigned char)*p;
        if (!isxdigit(c))
            return false;
        wire = (wire << 4) | (unsigned)(isdigit(c) ? c - '0' : tolower(c) - 'a' + 10);
        ++p;
    }
    if (*p++ != ',' || !number(&p, "cm", &r.distance_cm) || r.distance_cm < 0)
        return false;
    if (*p == ',') {
        ++p;
        if (!number(&p, "dB", &r.snr_db))
            return false;
        r.has_snr = true;
    }
    if (*p == '\r')
        ++p;
    if (*p == '\n')
        ++p;
    if (*p)
        return false;
    r.wire_address = (uint16_t)wire;
    r.peer_address = (uint16_t)((wire >> 8) | (wire << 8));
    *out = r;
    return true;
}

int64_t uwb_monotonic_ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

int uwb_open(uwb_sensor *s, const char *path) {
    memset(s, 0, sizeof(*s));
    s->fd = -1;
#ifndef B921600
    (void)path;
    errno = ENOTSUP;
    return -1;
#else
    int fd = open(path, O_RDWR | O_NOCTTY | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0)
        return -1;
    if (flock(fd, LOCK_EX | LOCK_NB) < 0 || tcgetattr(fd, &s->original) < 0) {
        int error = errno;
        close(fd);
        errno = error;
        return -1;
    }
    struct termios t = s->original;
    cfmakeraw(&t);
    t.c_cflag = (t.c_cflag & ~(CSIZE | PARENB | CSTOPB | CRTSCTS | HUPCL)) | CS8 | CLOCAL | CREAD;
    t.c_cc[VMIN] = 0;
    t.c_cc[VTIME] = 0;
    if (cfsetispeed(&t, B921600) < 0 || cfsetospeed(&t, B921600) < 0 ||
        tcsetattr(fd, TCSANOW, &t) < 0) {
        int error = errno;
        close(fd);
        errno = error;
        return -1;
    }
    s->fd = fd;
    tcflush(fd, TCIFLUSH);
    return 0;
#endif
}

void uwb_close(uwb_sensor *s) {
    if (s->fd < 0)
        return;
    tcsetattr(s->fd, TCSANOW, &s->original);
    close(s->fd);
    s->fd = -1;
}

int uwb_read_line(uwb_sensor *s, char *line, size_t size, int timeout_ms) {
    if (size < 2 || timeout_ms < 0) {
        errno = EINVAL;
        return -1;
    }
    int64_t end = uwb_monotonic_ms() + timeout_ms;
    while (uwb_monotonic_ms() < end) {
        int64_t remaining = end - uwb_monotonic_ms();
        if (remaining <= 0)
            return 0;
        struct pollfd p = {.fd = s->fd, .events = POLLIN};
        int ready = poll(&p, 1, (int)remaining);
        if (ready < 0)
            return -1;
        if (!ready)
            return 0;
        if (p.revents & (POLLERR | POLLNVAL)) {
            errno = EIO;
            return -1;
        }
        if (!(p.revents & POLLIN)) {
            errno = EIO;
            return -1;
        }
        char c;
        ssize_t got = read(s->fd, &c, 1);
        if (got < 0 && (errno == EAGAIN || errno == EWOULDBLOCK))
            continue;
        if (got <= 0) {
            if (!got)
                errno = EIO;
            return -1;
        }
        if (c == '\n') {
            bool drop = s->dropping || s->length >= size;
            if (!drop) {
                memcpy(line, s->pending, s->length);
                line[s->length] = '\0';
            }
            s->length = 0;
            s->dropping = false;
            if (!drop)
                return 1;
        } else if (!c || s->length == sizeof(s->pending) - 1) {
            s->dropping = true;
        } else if (!s->dropping)
            s->pending[s->length++] = c;
    }
    return 0;
}

int uwb_command(uwb_sensor *s, const char *command, char *response, size_t size, int timeout_ms) {
    if (size < 2 || timeout_ms <= 0) {
        errno = EINVAL;
        return -1;
    }
    s->length = 0;
    s->dropping = false;
    response[0] = '\0';
    if (tcflush(s->fd, TCIFLUSH) < 0)
        return -1;
    size_t sent = 0, length = strlen(command), used = 0;
    int64_t deadline = uwb_monotonic_ms() + timeout_ms;
    while (sent < length) {
        int64_t remaining = deadline - uwb_monotonic_ms();
        if (remaining <= 0) {
            errno = ETIMEDOUT;
            return -1;
        }
        struct pollfd p = {.fd = s->fd, .events = POLLOUT};
        int rc = poll(&p, 1, (int)remaining);
        if (rc <= 0) {
            if (!rc)
                errno = ETIMEDOUT;
            return -1;
        }
        ssize_t n = write(s->fd, command + sent, length - sent);
        if (n < 0 && (errno == EAGAIN || errno == EINTR))
            continue;
        if (n <= 0)
            return -1;
        sent += (size_t)n;
    }
    char line[4096];
    while (uwb_monotonic_ms() < deadline) {
        int remaining = (int)(deadline - uwb_monotonic_ms());
        if (remaining <= 0)
            break;
        int rc = uwb_read_line(s, line, sizeof(line), remaining);
        if (rc < 0)
            return -1;
        if (!rc)
            break;
        size_t n = strlen(line);
        if (used + n + 2 > size) {
            errno = EMSGSIZE;
            return -1;
        }
        memcpy(response + used, line, n);
        used += n;
        response[used++] = '\n';
        response[used] = '\0';
    }
    if (!used) {
        errno = ETIMEDOUT;
        return -1;
    }
    if (strstr(response, "+ERROR")) {
        errno = EPROTO;
        return -1;
    }
    return 0;
}
