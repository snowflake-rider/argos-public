#pragma once
#include "lvgl.h"
#include <stdbool.h>

bool resources_start(void);
void resources_create(lv_obj_t *root, lv_obj_t *map, lv_obj_t *samples, lv_obj_t *badge, bool visible);
bool resources_self_test(void);
bool resources_wait_for_sample(void);
