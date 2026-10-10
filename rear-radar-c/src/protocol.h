#ifndef ARGOS_RADAR_PROTOCOL_H
#define ARGOS_RADAR_PROTOCOL_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#define RADAR_MAX_TARGETS 10
#define RADAR_MAX_LINE 512
struct radar_target { int angle, distance, direction, speed, snr; };
struct radar_frame { uint32_t sequence; bool present; unsigned count, alarm; struct radar_target targets[10]; };
struct radar_decoder { char line[RADAR_MAX_LINE+1]; size_t used; bool discarding; uint64_t errors; };
typedef void (*radar_callback)(const struct radar_frame *, void *);
bool radar_parse(const char *, struct radar_frame *);
void radar_feed(struct radar_decoder *, const unsigned char *, size_t, radar_callback, void *);
#endif
