#define _POSIX_C_SOURCE 200809L
#include "resources.h"
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define TEXT 0xecf2f7
#define MUTED 0x9aafc3
#define ACCENT 0x53dec0
#define PANEL 0x1a293b

static const char *keys[] = {"cpu", "ram", "temp", "power", "wifi_rx", "wifi_tx",
                            "link", "signal", "disk", "app", "ethernet", "uptime"};
static const char *titles[] = {"CPU USAGE", "RAM USED", "CPU TEMPERATURE", "BOARD POWER",
                              "WI-FI IN", "WI-FI OUT", "WI-FI LINK RATE", "WI-FI SIGNAL",
                              "DISK USAGE", "DASHBOARD RAM", "ETHERNET IN + OUT", "UPTIME"};
static lv_obj_t *values[12], *details[12], *extras[12], *bars[12];
static lv_obj_t *view, *toggle, *toggle_text, *map_view, *sample_view, *status_text, *health_text;
static lv_obj_t *data_badge;
static pid_t worker = -1;
static char directory[] = "/tmp/argos-resources-XXXXXX";
static char frame_path[256];
static double last_frame;
static double started_at;
static bool showing, stale;

static double seconds_now(void) {
    struct timespec time;
    clock_gettime(CLOCK_MONOTONIC, &time);
    return (double)time.tv_sec + time.tv_nsec / 1e9;
}
static void stop_worker(void) {
    if(worker > 0) {
        kill(worker, SIGTERM);
        waitpid(worker, NULL, 0);
    }
    if(frame_path[0]) {
        unlink(frame_path);
        char temporary[256];
        snprintf(temporary, sizeof temporary, "%s/frame.tmp", directory);
        unlink(temporary);
        rmdir(directory);
    }
}
bool resources_start(void) {
    started_at = seconds_now();
    if(!mkdtemp(directory)) return false;
    snprintf(frame_path, sizeof frame_path, "%s/frame.tsv", directory);
    char pid[24];
    pid_t parent = getpid();
    snprintf(pid, sizeof pid, "%ld", (long)parent);
    worker = fork();
    if(worker == 0) {
        prctl(PR_SET_PDEATHSIG, SIGTERM);
        if(getppid() != parent) _exit(1);
        execl("/usr/bin/python3", "python3", ARGOS_SOURCE_DIR "/scripts/resources.py",
              "--pid", pid, "--output", frame_path, (char *)NULL);
        _exit(127);
    }
    atexit(stop_worker);
    return worker > 0;
}
static lv_obj_t *text(lv_obj_t *parent, const char *value, int x, int y,
                       int width, const lv_font_t *font, uint32_t color) {
    lv_obj_t *label = lv_label_create(parent);
    lv_label_set_text(label, value);
    lv_obj_set_pos(label, x, y);
    lv_obj_set_width(label, width);
    lv_label_set_long_mode(label, LV_LABEL_LONG_DOT);
    lv_obj_set_style_text_font(label, font, 0);
    lv_obj_set_style_text_color(label, lv_color_hex(color), 0);
    lv_obj_set_style_max_height(label, lv_font_get_line_height(font) + 4, 0);
    return label;
}
static lv_obj_t *rectangle(lv_obj_t *parent, int x, int y, int width, int height, uint32_t color) {
    lv_obj_t *obj = lv_obj_create(parent);
    lv_obj_remove_style_all(obj);
    lv_obj_set_pos(obj, x, y);
    lv_obj_set_size(obj, width, height);
    lv_obj_set_style_bg_color(obj, lv_color_hex(color), 0);
    lv_obj_set_style_bg_opa(obj, LV_OPA_COVER, 0);
    lv_obj_set_style_radius(obj, 12, 0);
    lv_obj_remove_flag(obj, LV_OBJ_FLAG_SCROLLABLE);
    return obj;
}
static void set_text(lv_obj_t *obj, const char *value) {
    if(strcmp(lv_label_get_text(obj), value) != 0) lv_label_set_text(obj, value);
}
static void poll_sample(lv_timer_t *timer) {
    (void)timer;
    char line[1024], health[512] = "";
    double timestamp = 0;
    FILE *file = fopen(frame_path, "r");
    if(file) {
        if(fgets(line, sizeof line, file)) sscanf(line, "frame\t%lf\t%511[^\n]", &timestamp, health);
        if(timestamp > last_frame) {
            unsigned seen = 0;
            while(fgets(line, sizeof line, file)) {
                char *save = NULL;
                char *key = strtok_r(line, "\t", &save);
                char *value = strtok_r(NULL, "\t", &save);
                char *detail = strtok_r(NULL, "\t", &save);
                char *extra = strtok_r(NULL, "\t", &save);
                char *level = strtok_r(NULL, "\t\n", &save);
                if(!key || !value || !detail || !extra || !level) continue;
                for(int i = 0; i < 12; i++) if(strcmp(key, keys[i]) == 0) {
                    set_text(values[i], value);
                    set_text(details[i], detail);
                    set_text(extras[i], extra);
                    if(bars[i]) {
                        int percent = (int)strtod(level, NULL);
                        lv_bar_set_value(bars[i], percent < 0 ? 0 : percent, LV_ANIM_OFF);
                    }
                    seen |= 1u << i;
                    break;
                }
            }
            if(seen == 0xfff) {
                last_frame = timestamp;
                stale = false;
                set_text(health_text, health);
            }
        }
        fclose(file);
    }
    double age = last_frame ? seconds_now() - last_frame : 0;
    char status[160];
    if(last_frame && age <= 4) {
        snprintf(status, sizeof status, "LIVE / 1s refresh / updated %.0fs ago", age);
        lv_obj_set_style_text_color(status_text, lv_color_hex(ACCENT), 0);
    } else if(last_frame || seconds_now() - started_at > 4) {
        if(last_frame) snprintf(status, sizeof status, "STALE / last sample %.0fs ago", age);
        else snprintf(status, sizeof status, "Resource collector unavailable");
        lv_obj_set_style_text_color(status_text, lv_color_hex(0xe8a02e), 0);
        if(!stale) {
            for(int i = 0; i < 12; i++) {
                set_text(values[i], last_frame ? "Stale" : "Unavailable");
                set_text(details[i], "Waiting for fresh readings");
                set_text(extras[i], " ");
            }
            set_text(health_text, "Resource collector is not reporting; reopen the app to retry.");
            stale = true;
        }
    } else {
        snprintf(status, sizeof status, "Waiting for the first resource sample...");
    }
    set_text(status_text, status);
}
static void set_visible(bool visible) {
    showing = visible;
    if(visible) {
        lv_obj_add_flag(map_view, LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_flag(sample_view, LV_OBJ_FLAG_HIDDEN);
        lv_obj_remove_flag(view, LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_state(toggle, LV_STATE_CHECKED);
    } else {
        lv_obj_remove_flag(map_view, LV_OBJ_FLAG_HIDDEN);
        lv_obj_remove_flag(sample_view, LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_flag(view, LV_OBJ_FLAG_HIDDEN);
        lv_obj_remove_state(toggle, LV_STATE_CHECKED);
    }
    set_text(toggle_text, visible ? "Resources: ON" : "Resources: OFF");
    set_text(data_badge, visible ? "LIVE DEVICE DATA" : "SYNTHETIC DATA");
    lv_obj_set_style_bg_color(toggle, lv_color_hex(visible ? ACCENT : PANEL), 0);
    lv_obj_set_style_text_color(toggle_text, lv_color_hex(visible ? 0x101b2a : TEXT), 0);
}
static void toggle_clicked(lv_event_t *event) {
    (void)event;
    set_visible(!showing);
}
void resources_create(lv_obj_t *root, lv_obj_t *map, lv_obj_t *samples, lv_obj_t *badge, bool visible) {
    map_view = map;
    sample_view = samples;
    data_badge = badge;
    toggle = rectangle(root, 874, 30, 226, 42, PANEL);
    lv_obj_add_flag(toggle, LV_OBJ_FLAG_CLICKABLE);
    toggle_text = text(toggle, "Resources: OFF", 24, 12, 185, &lv_font_montserrat_16, TEXT);
    lv_obj_add_event_cb(toggle, toggle_clicked, LV_EVENT_CLICKED, NULL);
    view = rectangle(root, 24, 142, 1312, 710, 0x142233);
    text(view, "Raspberry Pi resources", 24, 20, 800, &lv_font_montserrat_28, TEXT);
    text(view, "pi0805 / Pi 5 / live device measurements", 24, 62, 800, &lv_font_montserrat_14, MUTED);
    status_text = text(view, "Starting...", 932, 31, 356, &lv_font_montserrat_12, ACCENT);
    for(int i = 0; i < 12; i++) {
        lv_obj_t *card = rectangle(view, 24 + (i % 4) * 320, 100 + (i / 4) * 184, 304, 168, PANEL);
        text(card, titles[i], 18, 17, 268, &lv_font_montserrat_14, MUTED);
        values[i] = text(card, "Sampling...", 18, 47, 268, &lv_font_montserrat_28, TEXT);
        details[i] = text(card, " ", 18, 96, 268, &lv_font_montserrat_12, MUTED);
        extras[i] = text(card, " ", 18, 117, 268, &lv_font_montserrat_12, MUTED);
        if(i == 0 || i == 1 || i == 8) {
            bars[i] = lv_bar_create(card);
            lv_obj_set_pos(bars[i], 18, 145);
            lv_obj_set_size(bars[i], 268, 5);
            lv_obj_set_style_bg_color(bars[i], lv_color_hex(0x304255), LV_PART_MAIN);
            lv_obj_set_style_bg_color(bars[i], lv_color_hex(ACCENT), LV_PART_INDICATOR);
            lv_bar_set_range(bars[i], 0, 100);
        }
    }
    health_text = text(view, "Reading power and thermal status...", 24, 658, 1260, &lv_font_montserrat_12, MUTED);
    text(view, "Traffic peaks are since app launch. Link rate is PHY capacity; power is monitored rails, excluding direct 5V loads.",
         24, 684, 1260, &lv_font_montserrat_12, MUTED);
    lv_timer_create(poll_sample, 500, NULL);
    set_visible(visible);
    poll_sample(NULL);
}
bool resources_wait_for_sample(void) {
    double deadline = seconds_now() + 5;
    do {
        lv_timer_handler();
        if(last_frame && strcmp(lv_label_get_text(values[0]), "Sampling...") != 0 && !stale) return true;
        struct timespec delay = {.tv_sec = 0, .tv_nsec = 20000000};
        nanosleep(&delay, NULL);
    } while(seconds_now() < deadline);
    return false;
}
bool resources_self_test(void) {
    bool original = showing;
    set_visible(false);
    lv_obj_send_event(toggle, LV_EVENT_CLICKED, NULL);
    if(!showing || lv_obj_has_flag(view, LV_OBJ_FLAG_HIDDEN) || !lv_obj_has_flag(map_view, LV_OBJ_FLAG_HIDDEN)) return false;
    lv_obj_send_event(toggle, LV_EVENT_CLICKED, NULL);
    if(showing || !lv_obj_has_flag(view, LV_OBJ_FLAG_HIDDEN) || lv_obj_has_flag(map_view, LV_OBJ_FLAG_HIDDEN)) return false;
    set_visible(original);
    if(!resources_wait_for_sample()) return false;
    fprintf(stderr, "PASS: resource toggle, map restoration, live sampler and CPU interval\n");
    return true;
}
