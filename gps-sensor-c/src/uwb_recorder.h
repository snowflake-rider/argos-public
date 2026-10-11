#pragma once
#include <stdint.h>

/* Independent serial reader and SQLite connection. No AT commands or radio
 * configuration changes. UWB failure never stops the GPS acquisition loop. */
typedef struct uwb_recorder uwb_recorder;
uwb_recorder *uwb_recorder_start(const char *port, const char *db_path,
                                const char *session, uint16_t peer);
/* Join the reader, flush its remaining samples, and release its serial lock. */
void uwb_recorder_stop(uwb_recorder *recorder);
