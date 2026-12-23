#ifndef BLOOD_FL_AUDIO_H
#define BLOOD_FL_AUDIO_H

#include <stdint.h>
#include <stddef.h>
#include <sys/stat.h>

#define MAX_WAVE_SIZE (1024LL * 1024 * 1024)
#define PREVIEW_SECONDS 8
#define PREVIEW_RATE 24000
#define MAX_WINDOWS 256

enum audio_error {
    BAD_WAVE = -1, UNSUPPORTED_WAVE = -2, OUT_OF_BOUNDS = -3, BAD_SAMPLES = -4,
    DEST_EXISTS = -5, WRITE_ERROR = -6, WAVE_CHANGED = -7, CONVERSION_ERROR = -8,
    TOO_MANY_WINDOWS = -9, TEMP_ERROR = -10, LAUNCH_ERROR = -11, RENDER_TIMEOUT = -12,
    INCOMPLETE_RENDER = -13, RENDER_TOO_LARGE = -14, INVALID_REQUEST = -15,
    RENDER_BUSY = -16, RATE_MISMATCH = -17, METER_LIMIT = -18
};

struct wave {
    int fd;
    struct stat snapshot;
    int64_t offset, frames;
    uint32_t rate;
    uint16_t channels, bits, format, align;
};

int fl_open_wave(const char *path, struct wave *w);
double fl_sample(const uint8_t *p, const struct wave *w);
int fl_make_preview(const struct wave *w, float *input, int64_t frames, uint8_t *out, size_t cap);
int fl_path_arg(char *dst, const uint8_t *src, size_t n, const char *suffix);
int32_t fl_meter(const uint8_t *src, size_t n, const uint8_t *ref, size_t m,
                 const double *settings, size_t count, uint8_t *report, size_t cap,
                 uint8_t *preview, size_t pcap);
int fl_wave_unchanged(const struct wave *w);
int fl_read_frames(const struct wave *w, int64_t pos, int64_t count, uint8_t *dst);
int fl_publish_wave(const char *path, const struct wave *w, int64_t start, int64_t frames);
size_t fl_wave_header(uint8_t *out, uint32_t frames, uint32_t rate, int ch, int bits, int format);
int fl_render_wave(const char *source, const uint8_t *project, size_t size,
                   double min_seconds, struct wave *w);
int32_t fl_audio_process(const uint8_t *source, size_t n, const uint8_t *dest, size_t m,
                         const uint8_t *project, size_t size, const double *settings, size_t count,
                         uint8_t *report, size_t rcap, uint8_t *preview, size_t pcap);

#endif
