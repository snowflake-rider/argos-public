#define _POSIX_C_SOURCE 200809L
#include "argosctl.h"
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdlib.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

int64_t ctl_monotonic_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

int64_t ctl_wall_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

/* argv is always executed directly. Bound both runtime and captured output;
 * kill the process group so a grandchild cannot keep a pipe open forever. */
ctl_process ctl_run(const char *const *argv, int timeout_ms, size_t max_bytes) {
    ctl_process result = {.exit_code = -1};
    if (timeout_ms <= 0) {
        result.timed_out = true;
        return result;
    }
    int fds[2];
    if (pipe(fds) != 0)
        return result;
    result.text = calloc(max_bytes + 1, 1);
    if (!result.text) {
        close(fds[0]);
        close(fds[1]);
        return result;
    }
    pid_t pid = fork();
    if (pid == 0) {
        (void)setpgid(0, 0);
        int nullfd = open("/dev/null", O_RDWR);
        if (nullfd < 0 || dup2(nullfd, STDIN_FILENO) < 0 || dup2(nullfd, STDERR_FILENO) < 0 ||
            dup2(fds[1], STDOUT_FILENO) < 0)
            _exit(126);
        if (nullfd > STDERR_FILENO)
            close(nullfd);
        close(fds[0]);
        close(fds[1]);
        execvp(argv[0], (char *const *)argv);
        _exit(127);
    }
    close(fds[1]);
    if (pid < 0) {
        close(fds[0]);
        return result;
    }
    (void)setpgid(pid, pid);
    int flags = fcntl(fds[0], F_GETFL);
    bool io_error = flags < 0 || fcntl(fds[0], F_SETFL, flags | O_NONBLOCK) < 0;
    int64_t deadline = ctl_monotonic_ms() + timeout_ms;
    size_t used = 0;
    bool eof = false, reaped = false;
    int status = 0;
    while (!io_error && !(eof && reaped)) {
        char buffer[4096];
        ssize_t n;
        while (!eof && (n = read(fds[0], buffer, sizeof buffer)) != -1) {
            if (n == 0) {
                eof = true;
                break;
            }
            if (used + (size_t)n > max_bytes) {
                result.overflow = true;
                break;
            }
            for (ssize_t i = 0; i < n; i++)
                result.text[used++] = buffer[i];
        }
        if (result.overflow)
            break;
        if (!eof && errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR) {
            io_error = true;
            break;
        }
        if (!reaped) {
            pid_t waited = waitpid(pid, &status, WNOHANG);
            reaped = waited == pid;
            if (waited < 0 && errno != EINTR) {
                io_error = true;
                break;
            }
        }
        if (eof && reaped)
            break;
        int64_t remaining = deadline - ctl_monotonic_ms();
        if (remaining <= 0) {
            result.timed_out = true;
            break;
        }
        struct pollfd pollfd = {.fd = eof ? -1 : fds[0], .events = POLLIN};
        (void)poll(&pollfd, 1, remaining < 20 ? (int)remaining : 20);
    }
    if (!reaped || !eof) {
        (void)kill(-pid, SIGKILL);
        if (!reaped)
            (void)kill(pid, SIGKILL);
    }
    if (!reaped)
        while (waitpid(pid, &status, 0) < 0 && errno == EINTR) {
        }
    close(fds[0]);
    if (!io_error && WIFEXITED(status))
        result.exit_code = WEXITSTATUS(status);
    return result;
}
