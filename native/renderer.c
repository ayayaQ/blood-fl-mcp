// Image-Line's command-line renderer. The only executable we launch is FL Studio.
// Pass only an isolated, validated FLP copy. Never use a shell or target the live app.
#include "audio.h"
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <math.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

extern char **environ;

static const char fl_binary[] = "/Applications/FL Studio 2026.app/Contents/MacOS/OsxFL";

static double monotonic(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (double)t.tv_sec + t.tv_nsec * 1e-9;
}

static int save_copy(const char *path, const uint8_t *buf, size_t size) {
    int fd = open(path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
    if (fd < 0) return 0;
    size_t pos = 0;
    while (pos < size) {
        ssize_t n = write(fd, buf + pos, size - pos);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) break;
        pos += (size_t)n;
    }
    return close(fd) == 0 && pos == size;
}

static int launch_renderer(const char *source, char *copy, pid_t *pid) {
    char dir[PATH_MAX];
    size_t length = (size_t)(strrchr(source, '/') - source) + 1;
    if (length >= sizeof dir) return 0;
    memcpy(dir, source, length);
    dir[length] = 0;
    char *argv[] = {(char *)fl_binary, "-R", "-Ewav", copy, NULL};
    posix_spawnattr_t attr;
    posix_spawn_file_actions_t io;
    if (posix_spawnattr_init(&attr)) return 0;
    if (posix_spawn_file_actions_init(&io)) {
        posix_spawnattr_destroy(&attr);
        return 0;
    }
    int rc = posix_spawnattr_setflags(&attr, POSIX_SPAWN_CLOEXEC_DEFAULT | POSIX_SPAWN_SETPGROUP)
        || posix_spawnattr_setpgroup(&attr, 0)
        || posix_spawn_file_actions_addopen(&io, STDIN_FILENO, "/dev/null", O_RDONLY, 0)
        || posix_spawn_file_actions_addopen(&io, STDOUT_FILENO, "/dev/null", O_WRONLY, 0)
        || posix_spawn_file_actions_addopen(&io, STDERR_FILENO, "/dev/null", O_WRONLY, 0)
#if __ENVIRONMENT_MAC_OS_X_VERSION_MIN_REQUIRED__ >= 260000
        || posix_spawn_file_actions_addchdir(&io, dir)
#else
        || posix_spawn_file_actions_addchdir_np(&io, dir)
#endif
        || posix_spawn(pid, fl_binary, &io, &attr, argv, environ);
    posix_spawn_file_actions_destroy(&io);
    posix_spawnattr_destroy(&attr);
    return rc == 0;
}

// waitpid prevents acting on a recycled PID. Never signal any existing FL session.
static int running(pid_t pid) {
    int status;
    pid_t result;
    do result = waitpid(pid, &status, WNOHANG); while (result < 0 && errno == EINTR);
    return result == 0;
}

static void finish_child(pid_t *pid) {
    if (*pid <= 0 || !running(*pid)) { *pid = 0; return; }
    kill(*pid, SIGTERM);
    for (int i = 0; i < 20; ++i) {
        usleep(50000);
        if (!running(*pid)) { *pid = 0; return; }
    }
    kill(*pid, SIGKILL);
    while (waitpid(*pid, NULL, 0) < 0 && errno == EINTR) {}
    *pid = 0;
}

// FL 26 can finish the file and leave its renderer process open. Require a
// finalized RIFF size, complete sample data and an unchanged write timestamp.
static int collect(pid_t *pid, const char *wav, double minimum, struct wave *w) {
    double deadline = monotonic() + 45.0;
    int stable = 0;
    struct stat previous = {0};
    while (monotonic() < deadline) {
        usleep(125000);
        if (*pid && !running(*pid)) *pid = 0;
        struct stat st;
        if (lstat(wav, &st) != 0) {
            if (!*pid) return INCOMPLETE_RENDER;
            continue;
        }
        if (!S_ISREG(st.st_mode)) return INCOMPLETE_RENDER;
        if (st.st_size > MAX_WAVE_SIZE) return RENDER_TOO_LARGE;
        if (st.st_size == previous.st_size && st.st_mtimespec.tv_sec == previous.st_mtimespec.tv_sec
            && st.st_mtimespec.tv_nsec == previous.st_mtimespec.tv_nsec) ++stable;
        else stable = 0;
        previous = st;
        if (*pid && stable < 5) continue;
        int rc = fl_open_wave(wav, w);
        if (rc) {
            if (!*pid || rc == UNSUPPORTED_WAVE) return rc;
            continue;
        }
        if (w->frames + 0.05 * w->rate < minimum * w->rate) {
            close(w->fd);
            w->fd = -1;
            return INCOMPLETE_RENDER;
        }
        return 0;
    }
    return RENDER_TIMEOUT;
}

int fl_render_wave(const char *source, const uint8_t *project, size_t size,
                   double min_seconds, struct wave *w) {
    if (!project || size < 22 || size > 64 * 1024 * 1024 || memcmp(project, "FLhd", 4)
        || source[0] != '/' || !isfinite(min_seconds) || min_seconds <= 0) return INVALID_REQUEST;
    char parent[PATH_MAX], root[PATH_MAX], copy[PATH_MAX], wav[PATH_MAX];
    size_t n = confstr(_CS_DARWIN_USER_TEMP_DIR, parent, sizeof parent);
    if (n < 2 || n > sizeof parent || parent[0] != '/') return TEMP_ERROR;
    // One renderer per user. The advisory lock is released by closing the fd.
    if (snprintf(root, sizeof root, "%s/blood-fl-render.lock", parent) >= (int)sizeof root) return TEMP_ERROR;
    int lock = open(root, O_RDONLY | O_CREAT | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK, 0600);
    if (lock < 0) return TEMP_ERROR;
    struct stat st;
    if (fstat(lock, &st) || !S_ISREG(st.st_mode) || st.st_uid != getuid() || st.st_nlink != 1) {
        close(lock);
        return TEMP_ERROR;
    }
    if (flock(lock, LOCK_EX | LOCK_NB)) { close(lock); return RENDER_BUSY; }
    int rc = TEMP_ERROR;
    pid_t pid = 0;
    if (snprintf(root, sizeof root, "%s/blood-fl-render-XXXXXX", parent) >= (int)sizeof root - 32
        || !mkdtemp(root)) { close(lock); return TEMP_ERROR; }
    snprintf(copy, sizeof copy, "%s/audition.flp", root);
    snprintf(wav, sizeof wav, "%s/audition.wav", root);
    if (!save_copy(copy, project, size)) goto done;
    if (!launch_renderer(source, copy, &pid)) { rc = LAUNCH_ERROR; goto done; }
    rc = collect(&pid, wav, min_seconds, w);
    finish_child(&pid);
done:
    // An open WAV descriptor remains readable after unlink.
    unlink(wav);
    unlink(copy);
    rmdir(root);
    close(lock);
    return rc;
}
