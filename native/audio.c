// The on-disk cut uses the source PCM. Only the optional inline MCP audio
// is converted to a compact 24 kHz WAV with Apple's sample-rate converter.
#include "audio.h"
#include <AudioToolbox/AudioToolbox.h>
#include <errno.h>
#include <limits.h>
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

struct stats {
    double l2, r2, cross, mid2, peak, dc_l, dc_r;
    int64_t n, first, last, peak_frame, full, over;
};
struct output { char *buf; size_t free; int error; };
struct audio_input { float *pcm; UInt32 left, channels; };

static void put(struct output *o, const char *format, ...) {
    if (o->error) return;
    va_list ap;
    va_start(ap, format);
    int n = vsnprintf(o->buf, o->free, format, ap);
    va_end(ap);
    if (n < 0 || (size_t)n >= o->free) { o->error = 1; return; }
    o->free -= (size_t)n;
    o->buf += n;
}

double fl_sample(const uint8_t *p, const struct wave *w) {
    if (w->format == 3) {
        float v;
        memcpy(&v, p, sizeof v);
        return v;
    }
    if (w->bits == 16) { int16_t v; memcpy(&v,p,2); return v / 32768.0; }
    if (w->bits == 24) {
        int32_t v = (int32_t)p[0] | ((int32_t)p[1]<<8) | ((int32_t)p[2]<<16);
        if (v >= 8388608) v -= 16777216;
        return v/8388608.0;
    }
    int32_t v;
    memcpy(&v,p,4);
    return v/2147483648.0;
}

static void level(struct stats *s, double l, double r, int channels, double max_positive) {
    s->l2 += l*l;
    s->r2 += r*r;
    s->dc_l += l;
    s->dc_r += r;
    s->cross += l*r;
    s->mid2 += 0.25*(l+r)*(l+r);
    s->full += (l >= max_positive || l <= -1.0) + (channels == 2 && (r >= max_positive || r <= -1.0));
    s->over += (fabs(l) > 1.0) + (channels == 2 && fabs(r) > 1.0);
    double peak = fmax(fabs(l),fabs(r));
    if (peak > s->peak) { s->peak = peak; s->peak_frame = s->n; }
    if (peak >= 0.001) {  // -60 dBFS
        if (s->last == 0) s->first = s->n;
        s->last = s->n + 1;
    }
    ++s->n;
}

static void db(struct output *o, double value) {
    if (value > 0) put(o, "%.3f", 20 * log10(value));
    else put(o, "null");
}

static void describe_level(struct output *o, const struct stats *s) {
    put(o, "\"peak_dbfs\":");
    db(o, s->peak);
    put(o, ",\"rms_dbfs\":");
    db(o, sqrt((s->l2 + s->r2) / (2.0 * s->n)));
    put(o, ",\"full_scale_samples\":%lld,\"below_minus_60_dbfs\":%s",
        (long long)s->full, s->last == 0 ? "true":"false");
}

static void describe_signal(struct output *o, const struct stats *s, const struct wave *w) {
    describe_level(o, s);
    put(o, ",\"silent\":%s,\"over_full_scale_samples\":%lld,\"peak_offset_seconds\":%.6f,"
        "\"leading_quiet_seconds\":%.6f,\"trailing_quiet_seconds\":%.6f,\"max_dc_offset\":%.8f",
        s->peak == 0 ? "true":"false", (long long)s->over, (double)s->peak_frame/w->rate,
        (double)(s->last ? s->first : s->n)/w->rate, (double)(s->n-s->last)/w->rate,
        fmax(fabs(s->dc_l),fabs(s->dc_r))/s->n);
    if (w->channels == 2) {
        put(o,",\"left_rms_dbfs\":");
        db(o,sqrt(s->l2/s->n));
        put(o,",\"right_rms_dbfs\":");
        db(o,sqrt(s->r2/s->n));
        put(o,",\"mono_rms_dbfs\":");
        db(o,sqrt(s->mid2/s->n));
        put(o,",\"stereo_correlation\":");
        if (s->l2 && s->r2) put(o,"%.5f",fmax(-1.0,fmin(1.0,s->cross/sqrt(s->l2*s->r2))));
        else put(o,"null");
    }
}

static OSStatus supply(AudioConverterRef converter, UInt32 *packets, AudioBufferList *list,
                       AudioStreamPacketDescription **descriptions, void *context) {
    (void)converter;
    (void)descriptions;
    struct audio_input *in = context;
    if (*packets > in->left) *packets = in->left;
    list->mNumberBuffers = 1;
    list->mBuffers[0].mData = in->pcm;
    list->mBuffers[0].mNumberChannels = in->channels;
    list->mBuffers[0].mDataByteSize = *packets*in->channels*sizeof(float);
    in->pcm += *packets*in->channels;
    in->left -= *packets;
    return noErr;
}

int fl_make_preview(const struct wave *w, float *input, int64_t frames, uint8_t *out, size_t cap) {
    const UInt32 ch = w->channels;
    AudioStreamBasicDescription from = {w->rate, kAudioFormatLinearPCM,
        kAudioFormatFlagsNativeFloatPacked, 4*ch, 1, 4*ch, ch, 32, 0};
    AudioStreamBasicDescription to = {PREVIEW_RATE, kAudioFormatLinearPCM,
        kAudioFormatFlagIsSignedInteger | kAudioFormatFlagIsPacked, 2*ch, 1, 2*ch, ch, 16, 0};
    UInt32 count = (UInt32)llround((double)frames*PREVIEW_RATE/w->rate);
    if (!count || 44 + count*ch*2 > cap) return 0;
    AudioConverterRef converter;
    if (AudioConverterNew(&from, &to, &converter) != noErr) return 0;
    UInt32 quality = kAudioConverterQuality_High;
    AudioConverterSetProperty(converter,kAudioConverterSampleRateConverterQuality,sizeof quality,&quality);
    struct audio_input in = {input, (UInt32)frames, ch};
    AudioBufferList list = {1, {{ch, count * 2 * ch, out+44}}};
    OSStatus status = AudioConverterFillComplexBuffer(converter, supply, &in, &count, &list, NULL);
    AudioConverterDispose(converter);
    if (status || !count || count*ch*2 + 44 > cap) return 0;
    fl_wave_header(out, count, PREVIEW_RATE, ch, 16, 1);
    return (int)count;
}

int fl_path_arg(char *dst, const uint8_t *src, size_t n, const char *suffix) {
    if (!src || n <= 5 || n >= PATH_MAX || src[0] != '/' || memchr(src, 0, n)
        || strncasecmp((const char *)src+n-4, suffix, 4)) return 0;
    memcpy(dst,src,n);
    dst[n] = 0;
    return 1;
}

// Check the first scheduled note independently of the requested audition.
// This catches a cold-start render with missing instruments in the intro.
static int opening_present(const struct wave *w, int64_t lead, double onset) {
    int64_t first = lead + llround(onset*w->rate);
    int64_t until = first + w->rate;
    if (until > w->frames) until = w->frames;
    uint8_t buf[8192];
    while (first < until) {
        int64_t count = sizeof buf / w->align;
        if (count > until-first) count = until-first;
        if (!fl_read_frames(w,first,count,buf)) return -1;
        for (int64_t i=0; i<count*w->channels; i++) {
            if (fabs(fl_sample(buf+i*(w->bits/8),w)) >= 0.001) return 1;
        }
        first += count;
    }
    return 0;
}

static int scan(const struct wave *w, int64_t start, int64_t frames, int64_t origin,
                int64_t to_listen, double width, double bpm, double phase, float *pcm, struct output *o) {
    struct stats total = {0}, win = {0};
    uint8_t buf[32768];
    int64_t window_start = 0;
    int windows = 0;
    double pos_limit = w->format == 3 ? 1.0 : 1.0 - ldexp(1.0, 1-w->bits);
    if (width < 0) width = fmax(1.0,ceil((double)frames / w->rate / 32));
    double period = width*w->rate;
    if (width > 0 && (period < 1 || llround(MAX_WINDOWS*period+phase) < frames)) return TOO_MANY_WINDOWS;
    int64_t next = llround(period+phase);
    if (width > 0) put(o,",\"window_seconds\":%.9f,\"windows\":[",width);
    for (int64_t pos=0; pos<frames;) {
        int64_t count = sizeof buf/w->align;
        if (count > frames-pos) count = frames-pos;
        if (!fl_read_frames(w,start+pos,count,buf)) return WAVE_CHANGED;
        for (int64_t i=0; i<count; ++i) {
            const uint8_t *p = buf+i*w->align;
            double l=fl_sample(p,w);
            double r=w->channels==1 ? l : fl_sample(p+w->bits/8,w);
            if (!isfinite(l) || !isfinite(r) || fabs(l)>1000000 || fabs(r)>1000000) return BAD_SAMPLES;
            level(&total,l,r,w->channels,pos_limit);
            if (pos+i < to_listen) {
                pcm[(pos+i)*w->channels] = (float)l;
                if (w->channels==2) pcm[(pos+i)*2+1] = (float)r;
            }
            if (width<=0) continue;
            level(&win,l,r,w->channels,pos_limit);
            int64_t end = pos+i+1;
            if (end >= next || end == frames) {
                if (windows >= MAX_WINDOWS) return TOO_MANY_WINDOWS;
                double at = (double)(start-origin+window_start)/w->rate;
                put(o,"%s{\"start_seconds\":%.6f,\"seconds\":%.6f,",windows ? ",":"",at,(double)win.n/w->rate);
                if (bpm > 0) put(o,"\"bar\":%.4f,",at*bpm/240.0+1.0);
                describe_level(o,&win);
                put(o,"}");
                ++windows;
                memset(&win,0,sizeof win);
                window_start=end;
                next=llround((windows+1)*period+phase);
            }
        }
        pos += count;
    }
    if (width > 0) put(o,"]");
    put(o,",");
    describe_signal(o,&total,w);
    return o->error ? INVALID_REQUEST : 0;
}

// Settings are the lead-in, requested start, exclusive end (0 = through end),
// nominal song duration, attach-audio flag, analysis window, cap-to-preview
// flag, opening note time (-1 = unknown) and tempo in beats per minute.
int32_t fl_audio_process(const uint8_t *source, size_t n, const uint8_t *dest, size_t m,
                         const uint8_t *project, size_t size, const double *s, size_t count,
                         uint8_t *report, size_t rcap, uint8_t *preview, size_t pcap) {
    char src[PATH_MAX], path[PATH_MAX];
    if (!fl_path_arg(src,source,n,size ? ".flp":".wav") || (m && !fl_path_arg(path,dest,m,".wav"))
        || count!=9 || !report || !rcap || !s) return INVALID_REQUEST;
    for (size_t i=0; i<count; i++) if (!isfinite(s[i]) || s[i] < -1 || s[i] > 1000000) return INVALID_REQUEST;
    if (s[0]<0 || s[1]<0 || s[2]<0 || s[3]<0 || (s[4] && (!preview || pcap<44))) return INVALID_REQUEST;
    if (m) {
        struct stat st;
        if (!lstat(path,&st)) return DEST_EXISTS;
        if (errno!=ENOENT) return WRITE_ERROR;
    }
    struct wave w = {.fd=-1};
    int rc = size ? fl_render_wave(src,project,size,s[0]+s[3],&w) : fl_open_wave(src,&w);
    if (rc) return rc;
    float *pcm=NULL;
    struct output o = {(char *)report, rcap, 0};
    const int64_t origin=llround(s[0]*w.rate);
    const int64_t start=origin+llround(s[1]*w.rate);
    int64_t end=s[2] ? origin+llround(s[2]*w.rate) : w.frames;
    const int64_t max_preview=(int64_t)PREVIEW_SECONDS*w.rate;
    if (s[6] && end>start+max_preview) end=start+max_preview;
    if (end>w.frames && end-w.frames <= (size ? (int64_t)w.rate/20 : 1)) end=w.frames;
    if (end>w.frames || end<=start || start<origin) { rc=OUT_OF_BOUNDS; goto done; }
    int64_t frames=end-start;
    int64_t listen=s[4] ? (frames<max_preview ? frames:max_preview) : 0;
    if (listen) {
        pcm=malloc((size_t)listen*w.channels*sizeof(float));
        if (!pcm) { rc=CONVERSION_ERROR; goto done; }
    }
    put(&o,"{\"sample_rate_hz\":%u,\"channels\":%d,\"bits_per_sample\":%d,\"format\":\"%s\","
        "\"source_seconds\":%.9f,\"start_seconds\":%.9f,\"seconds\":%.9f,\"start_frame\":%lld,\"frames\":%lld",
        w.rate,w.channels,w.bits,w.format==1?"PCM":"float",(double)(w.frames-origin)/w.rate,
        (double)(start-origin)/w.rate,(double)frames/w.rate,(long long)(start-origin),(long long)frames);
    if (s[7]>=0) {
        int active=opening_present(&w,origin,s[7]);
        if (active<0) { rc=WAVE_CHANGED; goto done; }
        put(&o,",\"first_note_seconds\":%.6f,\"signal_at_opening\":%s",s[7],active?"true":"false");
    }
    double phase=s[1]*w.rate-(double)(start-origin);
    rc=scan(&w,start,frames,origin,listen,s[5],s[8],phase,pcm,&o);
    if (rc) goto done;
    if (listen) {
        int converted=fl_make_preview(&w,pcm,listen,preview,pcap);
        if (converted<=0) { rc=CONVERSION_ERROR; goto done; }
        put(&o,",\"preview_sample_rate_hz\":%d,\"preview_seconds\":%.6f,\"preview_truncated\":%s",
            PREVIEW_RATE, (double)converted/PREVIEW_RATE, listen<frames ? "true":"false");
    }
    put(&o,"}");
    if (o.error || rcap-o.free>INT32_MAX) { rc=INVALID_REQUEST; goto done; }
    if (!fl_wave_unchanged(&w)) { rc=WAVE_CHANGED; goto done; }
    if (m) rc=fl_publish_wave(path,&w,start,frames);
    if (!rc) rc=(int)(rcap-o.free);
done:
    free(pcm);
    close(w.fd);
    return rc;
}
