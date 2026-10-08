#define _POSIX_C_SOURCE 200809L
#include "lvgl.h"
#include "map_tiles.h"
#include "config.h"
#include "resources.h"
#include <errno.h>
#include <math.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define WIN_W 1360
#define WIN_H 900
#define BG 0x101b2a
#define PANEL 0x1a293b
#define TEXT 0xecf2f7
#define MUTED 0x9aafc3
#define ACCENT 0x53dec0

typedef struct { const char *name; double lat, lon; } zone_t;
static const zone_t zones[] = {
    {"Hongdae", 37.5563, 126.9236}, {"City Hall", 37.5663, 126.9779},
    {"Jongno", 37.5740, 126.9900}, {"Yongsan", 37.5326, 126.9902},
    {"Gangnam", 37.5050, 127.0255}, {"Seongsu", 37.5445, 127.0560}
};
static const uint32_t colors[] = {0x13a888, 0xe8a02e, 0x786ce7};
static const char *statuses[] = {"Active", "Idle", "Review"};
typedef struct {
    double lat, lon;
    int x, y, zone, status;
    lv_obj_t *marker;
} point_t;
static point_t points[SAMPLE_COUNT];
static map_tiles_handle_t tiles;
static lv_obj_t *map, *detail_id, *detail_zone, *detail_coords, *detail_status;
static lv_obj_t *batch_label, *resample_button, *counts[3];
static uint32_t random_state;
static unsigned generation;
static int selected = -1, tile_count;
static double left_px, top_px;
static const char *csv_path = "results/sample-points.csv";
static volatile sig_atomic_t running = 1;
static bool show_resources;

static void signal_stop(int signal_number) { (void)signal_number; running = 0; }
static uint32_t tick_ms(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (uint32_t)((uint64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000);
}
static double random_unit(void) {
    random_state ^= random_state << 13;
    random_state ^= random_state >> 17;
    random_state ^= random_state << 5;
    return (double)random_state / UINT32_MAX;
}
static lv_obj_t *box(lv_obj_t *parent, int x, int y, int w, int h, uint32_t color, int radius) {
    lv_obj_t *obj = lv_obj_create(parent);
    lv_obj_remove_style_all(obj);
    lv_obj_set_pos(obj, x, y);
    lv_obj_set_size(obj, w, h);
    lv_obj_set_style_bg_color(obj, lv_color_hex(color), 0);
    lv_obj_set_style_bg_opa(obj, LV_OPA_COVER, 0);
    lv_obj_set_style_radius(obj, radius, 0);
    lv_obj_remove_flag(obj, LV_OBJ_FLAG_SCROLLABLE);
    return obj;
}
static lv_obj_t *label(lv_obj_t *parent, const char *text, int x, int y,
                       const lv_font_t *font, uint32_t color) {
    lv_obj_t *obj = lv_label_create(parent);
    lv_label_set_text(obj, text);
    lv_obj_set_pos(obj, x, y);
    lv_obj_set_style_text_font(obj, font, 0);
    lv_obj_set_style_text_color(obj, lv_color_hex(color), 0);
    return obj;
}
static void point_pixels(double lat, double lon, int *x, int *y) {
    double tx, ty;
    map_tiles_gps_to_tile_xy(tiles, lat, lon, &tx, &ty);
    *x = (int)lround(tx * 256 - left_px);
    *y = (int)lround(ty * 256 - top_px);
}
static void select_point(int index) {
    if(selected >= 0) {
        lv_obj_t *old = points[selected].marker;
        lv_obj_set_size(old, 19, 19);
        lv_obj_set_pos(old, points[selected].x - 9, points[selected].y - 9);
        lv_obj_set_style_border_width(old, 3, 0);
    }
    selected = index;
    point_t *p = &points[index];
    lv_obj_set_size(p->marker, 29, 29);
    lv_obj_set_pos(p->marker, p->x - 14, p->y - 14);
    lv_obj_set_style_border_width(p->marker, 5, 0);
    lv_obj_move_foreground(p->marker);
    lv_label_set_text_fmt(detail_id, "Sample %02d", index + 1);
    lv_label_set_text(detail_zone, zones[p->zone].name);
    lv_label_set_text_fmt(detail_coords, "LATITUDE\n%.6f N\n\nLONGITUDE\n%.6f E", p->lat, p->lon);
    lv_label_set_text_fmt(detail_status, "%s  /  simulated", statuses[p->status]);
    lv_obj_set_style_text_color(detail_status, lv_color_hex(colors[p->status]), 0);
}
static void marker_clicked(lv_event_t *event) {
    select_point((int)(intptr_t)lv_event_get_user_data(event));
}
static bool export_csv(void) {
    char temporary[1024];
    if(snprintf(temporary, sizeof temporary, "%s.tmp", csv_path) >= (int)sizeof temporary) return false;
    FILE *file = fopen(temporary, "w");
    if(!file) { perror(csv_path); return false; }
    fprintf(file, "id,zone,latitude,longitude,status,synthetic\n");
    for(int i = 0; i < SAMPLE_COUNT; i++) {
        point_t *p = &points[i];
        fprintf(file, "%02d,%s,%.8f,%.8f,%s,true\n", i + 1,
                zones[p->zone].name, p->lat, p->lon, statuses[p->status]);
    }
    bool ok = !ferror(file);
    if(fclose(file) != 0) ok = false;
    if(ok && rename(temporary, csv_path) == 0) return true;
    perror("Writing sample CSV");
    return false;
}
static void generate_points(lv_event_t *event) {
    (void)event;
    int status_counts[3] = {0};
    selected = -1;
    for(int i = 0; i < SAMPLE_COUNT; i++) {
        point_t *p = &points[i];
        if(p->marker) lv_obj_delete(p->marker);
        p->zone = i % 6;
        p->status = i % 8 < 5 ? 0 : (i % 8 < 7 ? 1 : 2);
        status_counts[p->status]++;
        for(int attempt = 0; ; attempt++) {
            double angle = random_unit() * 6.283185307179586;
            double radius = sqrt(random_unit());
            p->lat = zones[p->zone].lat + sin(angle) * radius * 0.009;
            p->lon = zones[p->zone].lon + cos(angle) * radius * 0.012;
            point_pixels(p->lat, p->lon, &p->x, &p->y);
            bool clear = p->x > 22 && p->x < MAP_W - 22 && p->y > 22 && p->y < MAP_H - 42;
            for(int j = 0; j < i && clear; j++) {
                int dx = points[j].x - p->x, dy = points[j].y - p->y;
                if(dx * dx + dy * dy < 24 * 24) clear = false;
            }
            if(clear) break;
            if(attempt >= 2000) { fprintf(stderr, "Sample placement failed\n"); exit(1); }
        }
        p->marker = box(map, p->x - 9, p->y - 9, 19, 19, colors[p->status], LV_RADIUS_CIRCLE);
        lv_obj_set_style_border_width(p->marker, 3, 0);
        lv_obj_set_style_border_color(p->marker, lv_color_white(), 0);
        lv_obj_set_style_shadow_width(p->marker, 7, 0);
        lv_obj_set_style_shadow_opa(p->marker, LV_OPA_30, 0);
        lv_obj_set_ext_click_area(p->marker, 5);
        lv_obj_add_flag(p->marker, LV_OBJ_FLAG_CLICKABLE);
        lv_obj_add_event_cb(p->marker, marker_clicked, LV_EVENT_CLICKED, (void *)(intptr_t)i);
    }
    generation++;
    for(int i = 0; i < 3; i++) lv_label_set_text_fmt(counts[i], "%02d", status_counts[i]);
    bool saved = export_csv();
    lv_label_set_text_fmt(batch_label, "Batch %03u  /  %s", generation, saved ? "CSV saved" : "CSV write failed");
    select_point(0);
}
static bool load_tiles(const char *data_path) {
    double n = (double)(1 << MAP_ZOOM);
    double rad = CENTER_LAT * 3.141592653589793 / 180;
    left_px = (CENTER_LON + 180) / 360 * n * 256 - MAP_W / 2.0;
    top_px = (1 - asinh(tan(rad)) / 3.141592653589793) / 2 * n * 256 - MAP_H / 2.0;
    int first_x = (int)floor(left_px / 256), first_y = (int)floor(top_px / 256);
    int cols = (int)ceil((left_px + MAP_W) / 256) - first_x;
    int rows = (int)ceil((top_px + MAP_H) / 256) - first_y;
    map_tiles_config_t config = {
        .base_path = data_path, .tile_folders = {"street"}, .tile_type_count = 1,
        .grid_cols = cols, .grid_rows = rows, .default_zoom = MAP_ZOOM,
        .use_spiram = false, .default_tile_type = 0
    };
    tiles = map_tiles_init(&config);
    if(!tiles) return false;
    map_tiles_set_position(tiles, first_x, first_y);
    for(int row = 0; row < rows; row++) for(int col = 0; col < cols; col++) {
        int index = row * cols + col;
        char path[1024];
        snprintf(path, sizeof path, "%s/street/%d/%d/%d.bin", data_path, MAP_ZOOM, first_x + col, first_y + row);
        struct stat info;
        if(stat(path, &info) != 0 || info.st_size != 12 + 256 * 256 * 2) {
            fprintf(stderr, "Missing or incomplete tile: %s\nRun: python3 scripts/prepare_tiles.py\n", path);
            return false;
        }
        if(!map_tiles_load_tile(tiles, index, first_x + col, first_y + row)) return false;
        lv_image_dsc_t *image = map_tiles_get_image(tiles, index);
        image->header.magic = LV_IMAGE_HEADER_MAGIC;
        lv_obj_t *tile = lv_image_create(map);
        lv_image_set_src(tile, image);
        lv_obj_set_pos(tile, (int)lround((first_x + col) * 256 - left_px),
                            (int)lround((first_y + row) * 256 - top_px));
        lv_obj_remove_flag(tile, LV_OBJ_FLAG_CLICKABLE);
        tile_count++;
    }
    return true;
}
static bool build_ui(const char *data_path) {
    lv_obj_t *root = lv_screen_active();
    lv_obj_set_style_bg_color(root, lv_color_hex(BG), 0);
    lv_obj_remove_flag(root, LV_OBJ_FLAG_SCROLLABLE);
    label(root, "ARGOS  /  FIELD MAP", 24, 24, &lv_font_montserrat_14, ACCENT);
    label(root, "Seoul, South Korea", 24, 55, &lv_font_montserrat_36, TEXT);
    label(root, "A city of sample signals", 25, 104, &lv_font_montserrat_16, MUTED);
    lv_obj_t *badge = box(root, 1126, 34, 210, 34, PANEL, 17);
    lv_obj_t *badge_text = label(badge, "SYNTHETIC DATA", 25, 8, &lv_font_montserrat_14, ACCENT);
    char center_text[80];
    snprintf(center_text, sizeof center_text, "%.4f N   /   %.4f E", CENTER_LAT, CENTER_LON);
    label(root, center_text, 1063, 86, &lv_font_montserrat_16, MUTED);

    map = box(root, 24, 142, MAP_W, MAP_H, 0xdce5dc, 12);
    lv_obj_set_style_clip_corner(map, true, 0);
    if(!load_tiles(data_path)) return false;
    lv_obj_t *map_badge = box(map, 16, 16, 198, 34, BG, 8);
    lv_obj_t *zoom_label = label(map_badge, "", 14, 9, &lv_font_montserrat_14, TEXT);
    lv_label_set_text_fmt(zoom_label, "SEOUL  /  ZOOM %d", MAP_ZOOM);
    lv_obj_t *north = box(map, MAP_W - 50, 16, 34, 34, BG, 17);
    label(north, "N", 11, 8, &lv_font_montserrat_16, TEXT);
    lv_obj_t *attribution = box(map, MAP_W - 324, MAP_H - 28, 324, 28, 0xffffff, 0);
    label(attribution, "(c) OpenStreetMap contributors", 10, 7, &lv_font_montserrat_14, 0x26364b);
    double meters_per_pixel = 156543.03392 * cos(CENTER_LAT * 3.141592653589793 / 180) / (1 << MAP_ZOOM);
    lv_obj_t *scale = box(map, 16, MAP_H - 49, 110, 33, BG, 6);
    label(scale, "1 km", 10, 3, &lv_font_montserrat_12, TEXT);
    box(scale, 10, 24, (int)lround(1000 / meters_per_pixel), 2, TEXT, 0);

    lv_obj_t *panel = box(root, 1056, 142, 280, MAP_H, PANEL, 12);
    label(panel, "SAMPLE NETWORK", 22, 24, &lv_font_montserrat_14, MUTED);
    lv_obj_t *total_label = label(panel, "", 22, 53, &lv_font_montserrat_36, TEXT);
    lv_label_set_text_fmt(total_label, "%d", SAMPLE_COUNT);
    label(panel, "points across 6 areas", 22, 100, &lv_font_montserrat_16, MUTED);
    for(int i = 0; i < 3; i++) {
        int x = 22 + i * 84;
        box(panel, x, 143, 7, 7, colors[i], LV_RADIUS_CIRCLE);
        label(panel, statuses[i], x + 11, 139, &lv_font_montserrat_12, MUTED);
        counts[i] = label(panel, "00", x, 163, &lv_font_montserrat_28, TEXT);
    }
    box(panel, 22, 210, 236, 1, 0x34465a, 0);
    label(panel, "SELECTED POINT", 22, 236, &lv_font_montserrat_12, MUTED);
    detail_id = label(panel, "Sample 01", 22, 261, &lv_font_montserrat_28, TEXT);
    detail_zone = label(panel, "Hongdae", 22, 301, &lv_font_montserrat_20, TEXT);
    detail_status = label(panel, "Active", 22, 335, &lv_font_montserrat_14, ACCENT);
    detail_coords = label(panel, "", 22, 380, &lv_font_montserrat_16, MUTED);
    lv_obj_set_style_text_line_space(detail_coords, 5, 0);
    resample_button = box(panel, 22, 550, 236, 48, ACCENT, 8);
    lv_obj_add_flag(resample_button, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_set_style_bg_color(resample_button, lv_color_hex(0x2ab99d), LV_STATE_PRESSED);
    label(resample_button, "Resample points", 38, 14, &lv_font_montserrat_16, BG);
    lv_obj_add_event_cb(resample_button, generate_points, LV_EVENT_CLICKED, NULL);
    batch_label = label(panel, "", 22, 614, &lv_font_montserrat_12, MUTED);
    label(panel, "Click a marker to inspect.\nAll locations are simulated.", 22, 651, &lv_font_montserrat_12, MUTED);
    label(root, "LVGL 9.3  /  0015 map_tiles", 24, 871, &lv_font_montserrat_12, MUTED);
    char footer[80];
    snprintf(footer, sizeof footer, "%d cached tiles  /  RGB565  /  pi0805", tile_count);
    label(root, footer, 1056, 871, &lv_font_montserrat_12, MUTED);
    generate_points(NULL);
    resources_create(root, map, panel, badge_text, show_resources);
    return true;
}
static void headless_flush(lv_display_t *display, const lv_area_t *area, uint8_t *pixels) {
    (void)area; (void)pixels;
    lv_display_flush_ready(display);
}
static bool snapshot(const char *path) {
    lv_obj_update_layout(lv_screen_active());
    lv_draw_buf_t *image = lv_snapshot_take(lv_screen_active(), LV_COLOR_FORMAT_XRGB8888);
    if(!image) { fprintf(stderr, "Snapshot allocation failed\n"); return false; }
    FILE *file = fopen(path, "wb");
    if(!file) { perror(path); lv_draw_buf_destroy(image); return false; }
    fprintf(file, "P6\n%u %u\n255\n", image->header.w, image->header.h);
    for(unsigned y = 0; y < image->header.h; y++) for(unsigned x = 0; x < image->header.w; x++) {
        const uint8_t *pixel = image->data + y * image->header.stride + x * 4;
        uint8_t rgb[] = {pixel[2], pixel[1], pixel[0]};
        fwrite(rgb, 1, 3, file);
    }
    bool ok = !ferror(file);
    if(fclose(file) != 0) ok = false;
    lv_draw_buf_destroy(image);
    return ok;
}
static bool self_test(void) {
    double tx, ty, lat, lon;
    int cx, cy;
    map_tiles_gps_to_tile_xy(tiles, CENTER_LAT, CENTER_LON, &tx, &ty);
    map_tiles_tile_xy_to_gps(tiles, tx, ty, &lat, &lon);
    point_pixels(CENTER_LAT, CENTER_LON, &cx, &cy);
    if(fabs(lat - CENTER_LAT) > 1e-8 || fabs(lon - CENTER_LON) > 1e-8 || cx != MAP_W / 2 || cy != MAP_H / 2) return false;
    for(int batch = 0; batch < 10; batch++) {
        for(int i = 0; i < SAMPLE_COUNT; i++) {
            point_t *p = &points[i];
            if(p->lat < 37.49 || p->lat > 37.59 || p->lon < 126.90 || p->lon > 127.08) return false;
            if(p->x < 15 || p->x >= MAP_W - 15 || p->y < 15 || p->y >= MAP_H - 30) return false;
        }
        lv_obj_send_event(points[19].marker, LV_EVENT_CLICKED, NULL);
        if(selected != 19 || strcmp(lv_label_get_text(detail_id), "Sample 20") != 0) return false;
        double before = points[0].lat;
        lv_obj_send_event(resample_button, LV_EVENT_CLICKED, NULL);
        if(selected != 0 || before == points[0].lat) return false;
    }
    fprintf(stderr, "PASS: %d tiles, center projection, 10 batches of %d Seoul samples, marker selection, resampling\n", tile_count, SAMPLE_COUNT);
    return resources_self_test();
}
int main(int argc, char **argv) {
    bool headless = false, test = false;
    const char *data = "data", *snapshot_path = NULL;
    random_state = (uint32_t)time(NULL) ^ (uint32_t)getpid();
    for(int i = 1; i < argc; i++) {
        if(strcmp(argv[i], "--headless") == 0) headless = true;
        else if(strcmp(argv[i], "--self-test") == 0) test = true;
        else if(strcmp(argv[i], "--resources") == 0) show_resources = true;
        else if(strcmp(argv[i], "--data") == 0 && i + 1 < argc) data = argv[++i];
        else if(strcmp(argv[i], "--snapshot") == 0 && i + 1 < argc) snapshot_path = argv[++i];
        else if(strcmp(argv[i], "--csv") == 0 && i + 1 < argc) csv_path = argv[++i];
        else if(strcmp(argv[i], "--seed") == 0 && i + 1 < argc) random_state = (uint32_t)strtoul(argv[++i], NULL, 10);
        else {
            fprintf(stderr, "Usage: %s [--headless] [--self-test] [--resources] [--seed N] [--data DIR] [--snapshot FILE.ppm] [--csv FILE.csv]\n", argv[0]);
            return strcmp(argv[i], "--help") == 0 ? 0 : 2;
        }
    }
    if(!random_state) random_state = 805;
    mkdir("results", 0755);
    /* Spawn before LVGL starts the X11 tick thread. */
    if(!resources_start()) fprintf(stderr, "Resource sampler could not be started\n");
    signal(SIGINT, signal_stop);
    signal(SIGTERM, signal_stop);
    lv_init();
    lv_display_t *display;
    static uint32_t draw_buffer[WIN_W * 64];
    if(headless) {
        display = lv_display_create(WIN_W, WIN_H);
        lv_display_set_buffers(display, draw_buffer, NULL, sizeof draw_buffer, LV_DISPLAY_RENDER_MODE_PARTIAL);
        lv_display_set_flush_cb(display, headless_flush);
        lv_tick_set_cb(tick_ms);
    } else {
        display = lv_x11_window_create("Argos | Seoul sample map", WIN_W, WIN_H);
        if(!display) { fprintf(stderr, "Unable to open the Pi desktop. Use run.sh or --headless.\n"); return 1; }
        lv_x11_inputs_create(display, NULL);
    }
    if(!build_ui(data)) return 1;
    if(test && !self_test()) { fprintf(stderr, "Self-test failed\n"); return 1; }
    if(show_resources && snapshot_path) (void)resources_wait_for_sample();
    lv_refr_now(display);
    if(snapshot_path && !snapshot(snapshot_path)) return 1;
    fprintf(stderr, "READY: Seoul, %d random sample points; CSV: %s\n", SAMPLE_COUNT, csv_path);
    fflush(stderr);
    if(headless) {
        lv_obj_clean(lv_screen_active());
        map_tiles_cleanup(tiles);
        lv_deinit();
        return 0;
    }
    while(running) {
        uint32_t wait_ms = lv_timer_handler();
        if(wait_ms > 20) wait_ms = 20;
        if(wait_ms < 1) wait_ms = 1;
        struct timespec delay = {.tv_sec = 0, .tv_nsec = wait_ms * 1000000L};
        nanosleep(&delay, NULL);
    }
    return 0;
}
