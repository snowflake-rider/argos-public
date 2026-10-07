#pragma once

// Recursively list entries without following symbolic links.
// Returns EXIT_SUCCESS on success or EXIT_FAILURE if any directory operation fails.
int list_devices(const char *starting_dir);
