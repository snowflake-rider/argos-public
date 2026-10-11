#ifndef ARGOS_CAMERA_TRANSPORT_H
#define ARGOS_CAMERA_TRANSPORT_H
#include <stddef.h>
#include <stdint.h>
int tcp_ingest_open(const char *port, const char *run);
int tcp_ingest_frame(const unsigned char *jpeg, size_t length, uint64_t sequence);
int tcp_ingest_close(void);
#endif
