#include "reverse_http.h"
#include "pb_decode.h"
#include <ctype.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

void rg_http_reset(rg_http_parser *parser) { memset(parser, 0, sizeof(*parser)); }

static int equals(const char *a, const char *b) {
    while (*a && *b) {
        if (tolower((unsigned char)*a++) != tolower((unsigned char)*b++)) return 0;
    }
    return *a == *b;
}

static int headers(rg_http_parser *parser) {
    char *line = parser->header, *end = strstr(line, "\r\n");
    int length_seen = 0, type_seen = 0;
    if (!end) return 0;
    *end = 0;
    parser->retry = !strncmp(line, "HTTP/1.1 429 ", 13) || !strncmp(line, "HTTP/1.0 429 ", 13);
    if (!parser->retry && strncmp(line, "HTTP/1.1 200 ", 13) && strncmp(line, "HTTP/1.0 200 ", 13)) return 0;
    line = end + 2;
    while ((end = strstr(line, "\r\n")) && end != line) {
        *end = 0;
        char *colon = strchr(line, ':');
        if (!colon) return 0;
        *colon = 0;
        char *value = colon + 1;
        while (*value == ' ' || *value == '\t') ++value;
        char *tail = end;
        while (tail > value && (tail[-1] == ' ' || tail[-1] == '\t')) *--tail = 0;
        if (equals(line, "Content-Length")) {
            if (length_seen++ || !*value) return 0;
            size_t size = 0;
            for (char *p = value; *p; ++p) {
                if (*p < '0' || *p > '9') return 0;
                size = size * 10 + (size_t)(*p - '0');
                if (size > sizeof(parser->body)) return 0;
            }
            if (!size) return 0;
            parser->content_length = size;
        } else if (equals(line, "Content-Type")) {
            if (type_seen++ || !equals(value, parser->retry ? "application/json" : "application/x-protobuf")) return 0;
        } else if (equals(line, "Transfer-Encoding") || equals(line, "Content-Encoding")) {
            return 0;
        }
        line = end + 2;
    }
    return length_seen == 1 && type_seen == 1;
}

static int utf8_valid(const char *text) {
    const unsigned char *p = (const unsigned char *)text;
    while (*p) {
        unsigned char first = *p++;
        if (first < 0x20 || first == 0x7f) return 0;
        if (first < 0x80) continue;
        unsigned count;
        uint32_t value, minimum;
        if (first >= 0xc2 && first <= 0xdf) { count=1; value=first&0x1f; minimum=0x80; }
        else if (first >= 0xe0 && first <= 0xef) { count=2; value=first&0x0f; minimum=0x800; }
        else if (first >= 0xf0 && first <= 0xf4) { count=3; value=first&7; minimum=0x10000; }
        else return 0;
        while (count--) {
            if ((*p & 0xc0) != 0x80) return 0;
            value = (value << 6) | (*p++ & 0x3f);
        }
        if (value < minimum || value > 0x10ffff || (value >= 0xd800 && value <= 0xdfff)) return 0;
    }
    return 1;
}

int rg_packet_valid(const argos_reverse_LocationResponse *response) {
    if (response->schema_version != 1 || response->locations_count != 2 ||
        response->poll_after_ms < 5000 || response->poll_after_ms > 60000) return 0;
    unsigned users = 0;
    for (unsigned i=0; i<response->locations_count; ++i) {
        const argos_reverse_Location *loc = &response->locations[i];
        if (loc->user_id < 1 || loc->user_id > 2 || (users & (1U << loc->user_id))) return 0;
        users |= 1U << loc->user_id;
        if ((unsigned)loc->state > argos_reverse_GpsState_STALE ||
            (unsigned)loc->address.status > argos_reverse_AddressStatus_UPSTREAM_ERROR ||
            !utf8_valid(loc->display_text) || !loc->display_text[0]) return 0;
        if (loc->state == argos_reverse_GpsState_NO_DATA && (loc->has_point || loc->has_fix)) return 0;
        if (loc->state == argos_reverse_GpsState_NO_FIX && (!loc->has_point || loc->has_fix)) return 0;
        if (loc->state == argos_reverse_GpsState_LIVE || loc->state == argos_reverse_GpsState_STALE) {
            if (!loc->has_fix || !loc->has_point || !loc->point.has_latitude_deg || !loc->point.has_longitude_deg ||
                !isfinite(loc->point.latitude_deg) || !isfinite(loc->point.longitude_deg) ||
                fabs(loc->point.latitude_deg)>90 || fabs(loc->point.longitude_deg)>180 ||
                loc->stale != (loc->state == argos_reverse_GpsState_STALE)) return 0;
        }
        if (loc->has_age_seconds && !isfinite(loc->age_seconds)) return 0;
        if (loc->state == argos_reverse_GpsState_LIVE &&
            (!loc->has_age_seconds || loc->age_seconds < 0 || loc->age_seconds >= 10)) return 0;
        if (loc->address.status == argos_reverse_AddressStatus_OK &&
            (loc->address.selected_kind < argos_reverse_AddressKind_ROAD ||
             loc->address.selected_kind > argos_reverse_AddressKind_LEGAL)) return 0;
    }
    return users == 6;
}

int rg_http_feed(rg_http_parser *parser, const uint8_t *data, size_t length,
                 argos_reverse_LocationResponse *response) {
    if (parser->finished) return RG_ERROR;
    for (size_t i=0; i<length; ++i) {
        if (!parser->in_body) {
            if (!data[i] || parser->header_len >= sizeof(parser->header)-1) goto invalid;
            parser->header[parser->header_len++] = (char)data[i];
            parser->header[parser->header_len] = 0;
            if (parser->header_len >= 4 && !memcmp(parser->header+parser->header_len-4,"\r\n\r\n",4)) {
                if (!headers(parser)) goto invalid;
                parser->in_body = 1;
            }
        } else {
            if (parser->body_len >= parser->content_length) goto invalid;
            parser->body[parser->body_len++] = data[i];
            if (parser->body_len == parser->content_length) {
                if (i+1 != length) goto invalid;
                /* Drain a bounded 429 body so the next request can reuse TCP. */
                if (parser->retry) {
                    parser->finished = 1;
                    return RG_RETRY;
                }
                pb_istream_t stream = pb_istream_from_buffer(parser->body, parser->body_len);
                if (!pb_decode(&stream, argos_reverse_LocationResponse_fields, response) ||
                    !rg_packet_valid(response)) goto invalid;
                parser->finished = 1;
                return RG_READY;
            }
        }
    }
    return RG_PENDING;
invalid:
    parser->finished = 1;
    return RG_ERROR;
}

int rg_http_request(char *buffer, size_t capacity, const char *host, unsigned port, const char *token,
                    const rg_environment *environment) {
    char reading[40] = "";
    if (environment && environment->t10>=-400 && environment->t10<=800 &&
        environment->humidity>=0 && environment->humidity<=100) {
        int used = snprintf(reading, sizeof(reading), "&t10=%d&rh=%d", environment->t10, environment->humidity);
        if (environment->light>=0 && environment->light<=100)
            snprintf(reading+used, sizeof(reading)-(size_t)used, "&light=%d", environment->light);
    }
    if (!host || !token || !*host || !*token || port>65535 || port==0) return -1;
    for (const char *p=host; *p; ++p) if (!(isalnum((unsigned char)*p) || *p=='.' || *p=='-')) return -1;
    for (const char *p=token; *p; ++p) if (!isalnum((unsigned char)*p)) return -1;
    int size = snprintf(buffer, capacity,
        "GET /v1/locations/latest?format=protobuf%s HTTP/1.1\r\nHost: %s:%u\r\n"
        "Authorization: Bearer %s\r\nAccept: application/x-protobuf\r\nConnection: keep-alive\r\n\r\n",
        reading,host,port,token);
    return size>0 && (size_t)size<capacity ? size : -1;
}
