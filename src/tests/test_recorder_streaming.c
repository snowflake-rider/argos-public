/* Native regression: another reader sees commits while the recorder is running. */
#define _POSIX_C_SOURCE 200809L
#include <sqlite3.h>
#include "cJSON.h"
#include <assert.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static pid_t child = -1;
static char folder[] = "/tmp/argos-recorder-streaming-XXXXXX";
static void cleanup(void) {
    if (child > 0) { kill(child, SIGKILL); waitpid(child, NULL, 0); }
    const char *files[] = {"gps.db", "gps.db-wal", "gps.db-shm", "gps.json", "recorder.log"};
    for (size_t i = 0; i < sizeof files / sizeof files[0]; ++i) {
        char path[256]; snprintf(path, sizeof path, "%s/%s", folder, files[i]); unlink(path);
    }
    rmdir(folder);
}
static int rows(const char *path) {
    sqlite3 *db = NULL; sqlite3_stmt *q = NULL; int count = -1;
    if (sqlite3_open_v2(path, &db, SQLITE_OPEN_READONLY, NULL) == SQLITE_OK &&
        sqlite3_prepare_v2(db, "SELECT count(*) FROM fix", -1, &q, NULL) == SQLITE_OK &&
        sqlite3_step(q) == SQLITE_ROW) count = sqlite3_column_int(q, 0);
    sqlite3_finalize(q); sqlite3_close(db); return count;
}
int main(int argc, char **argv) {
    assert(argc == 2 && "Pass the gps-recorder executable path");
    assert(mkdtemp(folder)); assert(!atexit(cleanup));
    char db[256], json[256], log[256];
    snprintf(db, sizeof db, "%s/gps.db", folder);
    snprintf(json, sizeof json, "%s/gps.json", folder);
    snprintf(log, sizeof log, "%s/recorder.log", folder);
    child = fork(); assert(child >= 0);
    if (!child) {
        if (!freopen(log, "w", stdout) || !freopen(log, "a", stderr)) _exit(126);
        execl(argv[1], "gps-recorder", "--sim", "--count", "65", "--db", db,
              "--json", json, "--no-uwb", (char *)NULL);
        _exit(127);
    }
    int committed = -1;
    for (int i = 0; i < 30; ++i) {
        struct timespec delay = {0, 100000000}; nanosleep(&delay, NULL);
        committed = rows(db);
        if (committed > 0) break;
    }
    if (committed <= 0) {
        fputs("FAIL: no point visible within 3 seconds while recorder is running\n", stderr);
        return 1;
    }
    assert(committed < 60);
    int status; assert(waitpid(child, &status, WNOHANG) == 0);
    assert(!kill(child, SIGTERM)); assert(waitpid(child, &status, 0) == child); child = -1;
    assert(WIFEXITED(status) && WEXITSTATUS(status) == 0);
    int final_count = rows(db); assert(final_count >= committed && final_count < 60);
    FILE *file = fopen(json, "rb"); assert(file);
    char bytes[65536]; size_t size = fread(bytes, 1, sizeof bytes - 1, file);
    assert(!ferror(file)); fclose(file); bytes[size] = '\0';
    cJSON *snapshot = cJSON_Parse(bytes);
    assert(cJSON_IsArray(snapshot) && cJSON_GetArraySize(snapshot) == final_count);
    cJSON_Delete(snapshot);
    printf("PASS: %d point(s) committed before a 60-point batch; shutdown did not duplicate rows and retained the JSON snapshot\n", final_count);
    return 0;
}
