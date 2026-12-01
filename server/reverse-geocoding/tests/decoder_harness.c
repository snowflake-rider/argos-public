/* Host harness for exactly the parser/decoder linked into the STM32 firmware. */
#include "reverse_http.h"
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, char **argv) {
    if (argc == 2 && !strcmp(argv[1], "request")) {
        char request[512];
        if (rg_http_request(request, sizeof(request), "172.30.1.50", 8768, "abcdef012345", NULL) < 0) return 1;
        if (!strstr(request, "GET /v1/locations/latest?format=protobuf HTTP/1.1\r\n") ||
            !strstr(request, "Authorization: Bearer abcdef012345\r\n")) return 2;
        if (rg_http_request(request, 8, "localhost", 8768, "abc", NULL) != -1 ||
            rg_http_request(request, sizeof(request), "a\r\nb", 8768, "abc", NULL) != -1 ||
            rg_http_request(request, sizeof(request), "localhost", 8768, "a\r\nb", NULL) != -1) return 3;
        rg_environment room = {253, 41, 67}, dark = {-5, 100, -1}, broken = {253, 255, 50};
        if (rg_http_request(request, sizeof(request), "localhost", 8768, "abc", &room) < 0 ||
            !strstr(request, "GET /v1/locations/latest?format=protobuf&t10=253&rh=41&light=67 HTTP/1.1\r\n")) return 4;
        if (rg_http_request(request, sizeof(request), "localhost", 8768, "abc", &dark) < 0 ||
            !strstr(request, "?format=protobuf&t10=-5&rh=100 HTTP/1.1\r\n")) return 5;
        if (rg_http_request(request, sizeof(request), "localhost", 8768, "abc", &broken) < 0 ||
            !strstr(request, "?format=protobuf HTTP/1.1\r\n")) return 6;
        return 0;
    }
    if (argc != 3) return 2;
    FILE *input = fopen(argv[1], "rb");
    if (!input) return 3;
    unsigned char bytes[16384];
    size_t length = fread(bytes, 1, sizeof(bytes), input), chunk = strtoul(argv[2], NULL, 10);
    if (ferror(input) || !feof(input) || !chunk) return 4;
    fclose(input);
    rg_http_parser parser;
    argos_reverse_LocationResponse response = argos_reverse_LocationResponse_init_zero;
    response.schema_version = 99;
    rg_http_reset(&parser);
    int status = RG_PENDING;
    for (size_t offset = 0; offset < length;) {
        size_t count = length - offset < chunk ? length - offset : chunk;
        status = rg_http_feed(&parser, bytes + offset, count, &response);
        offset += count;
        if (status == RG_ERROR) return 23;
        if ((status == RG_READY || status == RG_RETRY) && offset != length) return 23;
    }
    if (status == RG_RETRY) return response.schema_version == 99 ? 25 : 23;
    if (status != RG_READY) return 24;
    printf("%u %u %u %" PRIu64 "\n%s\n", (unsigned)response.locations_count,
           (unsigned)response.locations[0].user_id, (unsigned)response.locations[1].user_id,
           response.locations[0].point.batch_id, response.locations[0].display_text);
    return 0;
}
