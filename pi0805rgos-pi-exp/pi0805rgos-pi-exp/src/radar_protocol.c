#include "radar_protocol.h"
#include <errno.h>
#include <stdlib.h>
#include <string.h>

bool radar_parse(const char *line, struct radar_frame *out) {
    size_t n = strlen(line);
    if (n > RADAR_MAX_LINE || n < 3)
        return false;
    char text[RADAR_MAX_LINE + 1];
    memcpy(text, line, n + 1);
    if (text[n - 1] == '\r')
        text[--n] = 0;
    if ((text[0] != 'N' && text[0] != 'T') || text[1] != ',')
        return false;
    int64_t values[53];
    unsigned count = 0;
    char *p = text + 2;
    for (;;) {
        if (count == 53)
            return false;
        char *start = p;
        if (*p == '-')
            p++;
        if (*p < '0' || *p > '9')
            return false;
        while (*p >= '0' && *p <= '9')
            p++;
        char separator = *p;
        if (separator != 0 && separator != ',')
            return false;
        *p = 0;
        errno = 0;
        values[count++] = strtoll(start, NULL, 10);
        if (errno)
            return false;
        if (!separator)
            break;
        p++;
    }
    if (values[0] < 0 || values[0] > UINT32_MAX)
        return false;
    struct radar_frame frame = {.sequence = (uint32_t)values[0]};
    if (text[0] == 'N') {
        if (count != 1)
            return false;
        *out = frame;
        return true;
    }
    if (count < 3 || values[1] < 0 || values[1] > 10 || values[2] < 0 || values[2] > 255 ||
        count != 3 + 5 * values[1])
        return false;
    frame.present = true;
    frame.count = (unsigned)values[1];
    frame.alarm = (unsigned)values[2];
    for (unsigned i = 0; i < frame.count; i++) {
        int64_t *v = values + 3 + 5 * i;
        if (v[0] < -128 || v[0] > 127 || v[1] < 0 || v[1] > 255 || v[2] < 0 || v[2] > 1 ||
            v[3] < 0 || v[3] > 255 || v[4] < 0 || v[4] > 255)
            return false;
        frame.targets[i] =
            (struct radar_target){(int)v[0], (int)v[1], (int)v[2], (int)v[3], (int)v[4]};
    }
    *out = frame;
    return true;
}
void radar_feed(struct radar_decoder *d, const unsigned char *bytes, size_t n, radar_callback cb,
                void *ctx) {
    for (size_t i = 0; i < n; i++) {
        unsigned char b = bytes[i];
        if (b == '\n') {
            if (!d->discarding && d->used) {
                struct radar_frame frame;
                d->line[d->used] = 0;
                if (radar_parse(d->line, &frame))
                    cb(&frame, ctx);
                else
                    d->errors++;
            }
            d->used = 0;
            d->discarding = false;
        } else if (!d->discarding) {
            if (b == 0 || b > 127 || d->used == RADAR_MAX_LINE) {
                d->used = 0;
                d->discarding = true;
                d->errors++;
            } else
                d->line[d->used++] = (char)b;
        }
    }
}
const char *const radar_warnings[4] = {"SAFE", "CAUTION", "WARNING", "DANGER"};
/* The prototype thresholds: <=10 m or TTC <=2 s is DANGER, <=30 m or TTC <=4 s
 * is WARNING, any other approaching target is CAUTION. Not a road-safety rating. */
unsigned radar_target_level(const struct radar_target *t, double *ttc) {
    *ttc = -1;
    if (t->direction != 1 || t->speed <= 0)
        return 0;
    *ttc = t->distance * 3.6 / t->speed;
    if (t->distance <= 10 || *ttc <= 2)
        return 3;
    if (t->distance <= 30 || *ttc <= 4)
        return 2;
    return 1;
}
