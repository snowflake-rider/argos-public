#pragma once

// Create a UUID v4 for a streaming session without opening a database.
// out must hold 37 bytes. Returns 0 on success, -1 on randomness failure.
int create_gps_session_id(char out[37]);
