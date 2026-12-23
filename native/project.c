// Bounded I/O for the FLP codec. No shell, file picker or plugin is invoked.
// Only the last rename publishes a new file, never replacing an existing path.
#include <CommonCrypto/CommonDigest.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#define FILE_MAX_BYTES (64 * 1024 * 1024)

static int local_path(char *out, const uint8_t *s, size_t n, const char *suffix) {
    size_t len = strlen(suffix);
    if (n <= len+1 || n >= PATH_MAX || s[0] != '/' || memchr(s, 0, n) ||
        strncasecmp((const char *)s+n-len, suffix, len)) return 0;
    memcpy(out,s,n);
    out[n] = 0;
    return 1;
}

static int open_source(const uint8_t *s, size_t n, int *len) {
    char path[PATH_MAX];
    int score = local_path(path,s,n,".score.json") || local_path(path,s,n,".edits.json");
    int preset = local_path(path,s,n,".fst");
    if (!score && !preset && !local_path(path,s,n,".flp")) return -1;
    int fd = open(path,O_RDONLY|O_NOFOLLOW|O_CLOEXEC|O_NONBLOCK);
    if (fd < 0) return -1;
    struct stat st;
    if (fstat(fd,&st) || !S_ISREG(st.st_mode) || st.st_size < (score ? 2 : 22) ||
        st.st_size > (score ? 1024 * 1024 : preset ? 16 * 1024 * 1024 : FILE_MAX_BYTES)) {
        close(fd);
        return -1;
    }
    *len=(int)st.st_size;
    return fd;
}

// -1 means invalid or inaccessible, 0 means absent, 1 means a regular FLP.
// Used before a *request* to FL. The controller always owns the save path.
int32_t fl_file_state(const uint8_t *s, size_t n) {
    char path[PATH_MAX];
    struct stat st;
    if (!local_path(path,s,n,".flp")) return -1;
    if (lstat(path,&st)) return errno == ENOENT ? 0 : -1;
    return S_ISREG(st.st_mode) ? 1 : -1;
}

int32_t fl_project_size(const uint8_t *s, size_t n) {
    int len;
    int fd=open_source(s,n,&len);
    if (fd < 0) return -1;
    close(fd);
    return len;
}

int32_t fl_project_read(const uint8_t *s, size_t n, uint8_t *out, size_t cap) {
    int len;
    int fd=open_source(s,n,&len);
    if (fd<0) return -1;
    size_t at=0;
    if (cap==(size_t)len) while (at<cap) {
        ssize_t r=read(fd,out+at,cap-at);
        if (r<0 && errno==EINTR) continue;
        if (r<=0) break;
        at+=(size_t)r;
    }
    uint8_t extra;
    int ok=at==cap && read(fd,&extra,1)==0;
    close(fd);
    return ok ? len : -1;
}

// Digest of the original plus the rendered project. Used as an optimistic
// concurrency check, never for authentication.
int32_t fl_project_digest(const uint8_t *a, size_t n, const uint8_t *b, size_t m,
                          uint8_t *out, size_t cap) {
    if (cap!=CC_SHA256_DIGEST_LENGTH || n>FILE_MAX_BYTES || m>FILE_MAX_BYTES) return -1;
    CC_SHA256_CTX ctx;
    return CC_SHA256_Init(&ctx) && CC_SHA256_Update(&ctx,a,(CC_LONG)n) &&
           CC_SHA256_Update(&ctx,b,(CC_LONG)m) && CC_SHA256_Final(out,&ctx) ? 0 : -1;
}

int32_t fl_project_publish(const uint8_t *s, size_t n, const uint8_t *data, size_t size) {
    char dst[PATH_MAX],tmp[PATH_MAX];
    if (!local_path(dst,s,n,".flp") || size<22 || size>FILE_MAX_BYTES || memcmp(data,"FLhd",4)) return -1;
    size_t dir=(size_t)(strrchr(dst,'/')-dst)+1;
    const char pattern[]=".blood-flp-XXXXXX";
    if (dir+sizeof pattern>sizeof tmp) return -1;
    memcpy(tmp,dst,dir);
    memcpy(tmp+dir,pattern,sizeof pattern);
    int fd=mkstemp(tmp);
    if (fd<0) return -1;
    size_t at=0;
    while (at<size) {
        ssize_t r=write(fd,data+at,size-at);
        if (r<0 && errno==EINTR) continue;
        if (r<=0) break;
        at+=(size_t)r;
    }
    int ok=at==size && !fsync(fd);
    if (close(fd)) ok=0;
    if (ok && renamex_np(tmp,dst,RENAME_EXCL)==0) return 0;
    int rc=ok && errno==EEXIST ? -2 : -1;
    unlink(tmp);
    return rc;
}

// Launch Services receives one local, previously parsed FLP and a fixed app.
// The caller has separately verified the live transport and project state.
#include <spawn.h>
#include <sys/wait.h>
extern char **environ;
int32_t fl_project_open(const uint8_t *s, size_t n, const uint8_t *data, size_t size) {
    char path[PATH_MAX];
    if (!local_path(path,s,n,".flp") || size<22 || size>FILE_MAX_BYTES) return -1;
    int len;
    int fd=open_source(s,n,&len);
    if (fd<0) return -1;
    size_t at=0;
    uint8_t part[16384];
    while (at<size && (size_t)len==size) {
        ssize_t got=read(fd,part,sizeof part);
        if (got<0 && errno==EINTR) continue;
        if (got<=0 || (size_t)got>size-at || memcmp(data+at,part,(size_t)got)) break;
        at+=(size_t)got;
    }
    close(fd);
    if (at!=size) return -1;
    char *args[]={"/usr/bin/open","-a","/Applications/FL Studio 2026.app",path,NULL};
    pid_t pid;
    posix_spawnattr_t attr;
    if (posix_spawnattr_init(&attr)) return -2;
    int rc=posix_spawnattr_setflags(&attr,POSIX_SPAWN_CLOEXEC_DEFAULT);
    if (!rc) rc=posix_spawn(&pid,args[0],NULL,&attr,args,environ);
    posix_spawnattr_destroy(&attr);
    if (rc) return -2;
    int status;
    do { rc=waitpid(pid,&status,0); } while (rc<0 && errno==EINTR);
    return rc==pid && WIFEXITED(status) && !WEXITSTATUS(status) ? 0 : -2;
}

// Float fields in automation records are binary IEEE 754 on macOS.
uint64_t fl_curve_bits(double d) {
    uint64_t u;
    memcpy(&u,&d,sizeof u);
    return u;
}
double fl_curve_value(uint64_t u) {
    double d;
    memcpy(&d,&u,sizeof d);
    return d;
}
