#ifndef ARGOS_REVERSE_HTTP_H
#define ARGOS_REVERSE_HTTP_H
#include <stddef.h>
#include <stdint.h>
#include "location.pb.h"

enum { RG_PENDING = 0, RG_READY = 1, RG_RETRY = 2, RG_ERROR = -1 };
typedef struct {
    char header[1024];
    uint8_t body[argos_reverse_LocationResponse_size];
    size_t header_len, body_len, content_length;
    int in_body, finished, retry;
} rg_http_parser;

/* Latest DHT11/CDS reading: tenths of a degree Celsius, percent, percent (light < 0 when unknown). */
typedef struct { int t10, humidity, light; } rg_environment;

void rg_http_reset(rg_http_parser *parser);
int rg_http_feed(rg_http_parser *parser, const uint8_t *data, size_t length,
                 argos_reverse_LocationResponse *response);
/* environment may be NULL; an out-of-range reading is left out of the request. */
int rg_http_request(char *buffer, size_t capacity, const char *host, unsigned port, const char *token,
                    const rg_environment *environment);
int rg_packet_valid(const argos_reverse_LocationResponse *response);
#endif
