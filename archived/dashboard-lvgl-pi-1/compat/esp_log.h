#pragma once
#include <stdarg.h>
#include <stdio.h>
static inline void argos_log(const char *level, const char *tag, const char *fmt, ...) {
    va_list args;
    fprintf(stderr, "[%s] %s: ", level, tag);
    va_start(args, fmt);
    vfprintf(stderr, fmt, args);
    va_end(args);
    fputc('\n', stderr);
}
#define ESP_LOGE(tag, ...) argos_log("ERROR", tag, __VA_ARGS__)
#define ESP_LOGW(tag, ...) argos_log("WARN", tag, __VA_ARGS__)
#define ESP_LOGI(tag, ...) argos_log("INFO", tag, __VA_ARGS__)
#define ESP_LOGD(tag, ...) ((void)0)
