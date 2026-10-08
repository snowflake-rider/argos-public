#pragma once
#include <stdint.h>
#include <stdlib.h>
#define MALLOC_CAP_SPIRAM 1u
#define MALLOC_CAP_8BIT 2u
#define MALLOC_CAP_DMA 4u
/* The v1 component only needs allocation, not ESP-specific memory regions. */
static inline void *heap_caps_malloc(size_t bytes, uint32_t caps) {
    (void)caps;
    return malloc(bytes);
}
static inline void heap_caps_free(void *ptr) { free(ptr); }
