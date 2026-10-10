/* Private framed TCP ingress to the Mac recording adapter, through Mesh/SSH.
 * The adapter stores MP4 files and publishes their references to JetStream.
 * The filename is retained for compatibility with the earlier LocalCloud pilot. */
#define _POSIX_C_SOURCE 200809L
#include "transport.h"
#include <arpa/inet.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>
#include <stdlib.h>
static int connection = -1;
static uint64_t last_sequence;
static int send_all(const void *data, size_t length) {
    const unsigned char *p = data;
    while (length) {
        ssize_t sent = send(connection, p, length, 0);
        if (sent < 0 && errno == EINTR) continue;
        if (sent <= 0) return -1;
        p += sent; length -= (size_t)sent;
    }
    return 0;
}
int localcloud_open(const char *port, const char *run) {
    struct sockaddr_in address = {.sin_family = AF_INET};
    char *end; long number = strtol(port, &end, 10);
    if (*end || number < 1 || number > 65535) return -1;
    address.sin_port = htons((uint16_t)number);
    address.sin_addr.s_addr = htonl(0x7f000001UL);
    connection = socket(AF_INET, SOCK_STREAM, 0);
    if (connection < 0) return -1;
    struct timeval timeout = {.tv_sec = 5};
    if (setsockopt(connection, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof(timeout)) ||
        setsockopt(connection, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout)) ||
        connect(connection, (struct sockaddr *)&address, sizeof(address))) goto fail;
    char header[160];
    int length = snprintf(header, sizeof(header), "ARGOS1 %s\n", run);
    if (send_all(header, (size_t)length)) goto fail;
    char response[3]; size_t used = 0;
    while (used < sizeof(response)) {
        ssize_t n = recv(connection, response + used, sizeof(response)-used, 0);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) goto fail;
        used += (size_t)n;
    }
    if (memcmp(response, "OK\n", 3)) goto fail;
    return 0;
fail:
    close(connection); connection = -1; return -1;
}
int localcloud_frame(const unsigned char *jpeg, size_t length, uint64_t sequence) {
    unsigned char header[12];
    for (int i=0; i<4; ++i) header[i] = (unsigned char)(length >> (24-8*i));
    for (int i=0; i<8; ++i) header[4+i] = (unsigned char)(sequence >> (56-8*i));
    if (send_all(header, sizeof(header)) || send_all(jpeg, length)) return -1;
    last_sequence = sequence;
    return 0;
}
int localcloud_close(void) {
    if (connection < 0) return 0;
    /* Keep the SSH tunnel alive until the adapter has read every frame. This
     * confirms ingress delivery, not MP4 finalization or cloud persistence. */
    shutdown(connection, SHUT_WR);
    char reply[64]; size_t used = 0;
    while (used < sizeof(reply)-1) {
        ssize_t n = recv(connection, reply+used, 1, 0);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) break;
        if (reply[used++] == '\n') break;
    }
    reply[used] = 0;
    char expected[64];
    snprintf(expected,sizeof(expected),"DONE %llu\n",(unsigned long long)last_sequence);
    int result = strcmp(reply,expected) ? -1 : 0;
    close(connection); connection = -1; last_sequence = 0;
    return result;
}
