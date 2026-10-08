#include "gps_session.h"
#include <errno.h>
#include <stddef.h>
#include <stdio.h>
#include <sys/random.h>

int create_gps_session_id(char out[37])
{
    if (out == NULL)
        return -1;
    unsigned char bytes[16];
    size_t filled = 0;
    while (filled < sizeof bytes)
    {
        ssize_t count = getrandom(bytes + filled, sizeof bytes - filled, 0);
        if (count < 0 && errno == EINTR)
            continue;
        if (count <= 0)
        {
            perror("Cannot generate GPS session ID");
            return -1;
        }
        filled += (size_t)count;
    }
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    static const char hex[] = "0123456789abcdef";
    size_t pos = 0;
    for (size_t i = 0; i < sizeof bytes; ++i)
    {
        if (i == 4 || i == 6 || i == 8 || i == 10)
            out[pos++] = '-';
        out[pos++] = hex[bytes[i] >> 4];
        out[pos++] = hex[bytes[i] & 0x0f];
    }
    out[pos] = '\0';
    return 0;
}
