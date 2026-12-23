// Bounded RIFF reader and sample-exact extraction. No metadata from the
// original file (especially loop and cue offsets) is copied onto a new cut.
#include "audio.h"
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static uint16_t u16(const uint8_t *b) { return b[0] | (uint16_t)(b[1] << 8); }
static uint32_t u32(const uint8_t *b) { return u16(b) | (uint32_t)u16(b+2) << 16; }
static void put16(uint8_t *b, uint16_t v) { b[0] = v; b[1] = v >> 8; }
static void put32(uint8_t *b, uint32_t v) { put16(b, v); put16(b+2, v >> 16); }

static int read_all(int fd, uint8_t *b, size_t size, int64_t pos) {
    while (size) {
        ssize_t n = pread(fd, b, size, pos);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) return 0;
        b += n;
        size -= (size_t)n;
        pos += n;
    }
    return 1;
}

static int write_all(int fd, const uint8_t *b, size_t size) {
    while (size) {
        ssize_t n = write(fd, b, size);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) return 0;
        b += n;
        size -= (size_t)n;
    }
    return 1;
}

static int parse_header(int fd, struct wave *w) {
    memset(w, 0, sizeof *w);
    w->fd = fd;
    if (fstat(fd, &w->snapshot) || !S_ISREG(w->snapshot.st_mode)) return BAD_WAVE;
    int64_t size = w->snapshot.st_size;
    uint8_t b[40];
    if (size < 44 || size > MAX_WAVE_SIZE || !read_all(fd,b,12,0) || memcmp(b,"RIFF",4)
        || memcmp(b+8,"WAVE",4) || u32(b+4) != size-8) return BAD_WAVE;
    int64_t len = 0;
    int chunks = 0;
    for (int64_t pos=12; pos < size; ) {
        if (++chunks > 16384 || size-pos < 8 || !read_all(fd,b,8,pos)) return BAD_WAVE;
        uint32_t n = u32(b+4);
        pos += 8;
        if (n > size-pos) return BAD_WAVE;
        if (!memcmp(b,"fmt ",4)) {
            if (w->format || n < 16 || !read_all(fd,b,n >= 40 ? 40 : 16,pos)) return BAD_WAVE;
            w->format = u16(b);
            w->channels = u16(b+2);
            w->rate = u32(b+4);
            w->align = u16(b+12);
            w->bits = u16(b+14);
            if (w->format == 0xfffe) {
                static const uint8_t suffix[] = {0,0,0,0,16,0,128,0,0,170,0,56,155,113};
                if (n < 40 || u16(b+16) < 22 || memcmp(b+26,suffix,sizeof suffix)
                    || u16(b+18) != w->bits) return UNSUPPORTED_WAVE;
                w->format = u16(b+24);
            }
            if ((w->channels != 1 && w->channels != 2) || w->rate < 8000 || w->rate > 192000
                || !((w->format == 1 && (w->bits == 16 || w->bits == 24 || w->bits == 32))
                     || (w->format == 3 && w->bits == 32))) return UNSUPPORTED_WAVE;
            if (w->align != w->channels*w->bits/8 || u32(b+8) != w->rate*w->align) return BAD_WAVE;
        } else if (!memcmp(b,"data",4)) {
            if (w->offset || !n) return BAD_WAVE;
            w->offset = pos;
            len = n;
        }
        pos += n;
        if ((n & 1) && pos < size) ++pos;
    }
    if (!w->align || !len || len % w->align) return BAD_WAVE;
    w->frames = len/w->align;
    return 0;
}

int fl_open_wave(const char *path, struct wave *w) {
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0) return BAD_WAVE;
    int rc = parse_header(fd, w);
    if (rc) { close(fd); w->fd = -1; }
    return rc;
}

int fl_wave_unchanged(const struct wave *w) {
    struct stat now;
    return fstat(w->fd, &now) == 0 && w->snapshot.st_size == now.st_size &&
        w->snapshot.st_mtimespec.tv_sec == now.st_mtimespec.tv_sec &&
        w->snapshot.st_mtimespec.tv_nsec == now.st_mtimespec.tv_nsec;
}

int fl_read_frames(const struct wave *w, int64_t pos, int64_t count, uint8_t *dst) {
    return pos >= 0 && pos <= w->frames && count >= 0 && count <= w->frames-pos
        && read_all(w->fd, dst, (size_t)count*w->align, w->offset+pos*w->align);
}

size_t fl_wave_header(uint8_t *out, uint32_t frames, uint32_t rate, int ch, int bits, int format) {
    const uint16_t align = (uint16_t)(ch*bits/8);
    uint32_t bytes = frames*align;
    int with_fact = format == 3;
    size_t n = with_fact ? 58 : 44;
    memcpy(out,"RIFF",4);
    put32(out+4, (uint32_t)n-8 + bytes + (bytes & 1));
    memcpy(out+8,"WAVEfmt ",8);
    put32(out+16, with_fact ? 18 : 16);
    put16(out+20, format);
    put16(out+22, ch);
    put32(out+24, rate);
    put32(out+28, rate*align);
    put16(out+32, align);
    put16(out+34, bits);
    if (with_fact) {
        put16(out+36,0);
        memcpy(out+38,"fact",4);
        put32(out+42,4);
        put32(out+46,frames);
    }
    memcpy(out+n-8,"data",4);
    put32(out+n-4,bytes);
    return n;
}

int fl_publish_wave(const char *path, const struct wave *w, int64_t start, int64_t frames) {
    char temp[PATH_MAX];
    const char suffix[] = ".blood-wav-XXXXXX";
    size_t prefix = (size_t)(strrchr(path,'/')-path)+1;
    if (prefix + sizeof suffix > sizeof temp || frames <= 0 || frames > w->frames) return WRITE_ERROR;
    memcpy(temp,path,prefix);
    memcpy(temp+prefix,suffix,sizeof suffix);
    int fd = mkstemp(temp);
    if (fd < 0) return WRITE_ERROR;
    uint8_t buffer[65536];
    size_t n = fl_wave_header(buffer,(uint32_t)frames,w->rate,w->channels,w->bits,w->format);
    int rc = WRITE_ERROR;
    if (!write_all(fd,buffer,n)) goto cleanup;
    for (int64_t pos=0; pos<frames; ) {
        int64_t chunk = sizeof buffer / w->align;
        if (chunk > frames-pos) chunk=frames-pos;
        if (!fl_read_frames(w,start+pos,chunk,buffer)) { rc=WAVE_CHANGED; goto cleanup; }
        if (!write_all(fd,buffer,(size_t)chunk*w->align)) goto cleanup;
        pos += chunk;
    }
    if ((frames*w->align) & 1) {
        uint8_t zero=0;
        if (!write_all(fd,&zero,1)) goto cleanup;
    }
    struct wave check;
    if (!fl_wave_unchanged(w)) { rc = WAVE_CHANGED; goto cleanup; }
    if (fsync(fd) || parse_header(fd,&check) || check.frames != frames || check.rate != w->rate
        || check.channels != w->channels || check.bits != w->bits || check.format != w->format) goto cleanup;
    if (close(fd)) { fd=-1; goto cleanup; }
    fd=-1;
    if (!renamex_np(temp,path,RENAME_EXCL)) return 0;
    if (errno == EEXIST) rc = DEST_EXISTS;
cleanup:
    if (fd >= 0) close(fd);
    unlink(temp);
    return rc;
}
