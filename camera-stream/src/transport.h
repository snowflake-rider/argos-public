#ifndef ARGOS_CAMERA_TRANSPORT_H
#define ARGOS_CAMERA_TRANSPORT_H
#include <stddef.h>
#include <stdint.h>
int localcloud_open(const char *port, const char *run);
int localcloud_frame(const unsigned char *jpeg, size_t length, uint64_t sequence);
int localcloud_close(void);
#ifdef ARGOS_ENABLE_LEGACY_NATS
int legacy_nats_open(const char *url, const char *run);
int legacy_nats_frame(const unsigned char *jpeg, size_t length, uint64_t sequence);
int legacy_nats_close(void);
#endif
#endif
