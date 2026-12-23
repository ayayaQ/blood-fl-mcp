// Streaming frequency and level measurements for mono and stereo WAVs.
// ITU-R BS.1770-5, Annexes 1 and 2. Report silence as null, never -Inf.
#include "audio.h"
#include <Accelerate/Accelerate.h>
#include <limits.h>
#include <math.h>
#include <stdarg.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#define MAX_SECONDS 3600
#define BANDS 9
#define PEAKS 5
#define EVENTS 8
#define MAX_LOW_BINS 112

static const double edges[BANDS+1]={0,20,60,120,250,500,2000,5000,10000,20000};

struct writer {char *text; size_t space; int failed;};
static void emit(struct writer *o, const char *fmt, ...) {
    if (o->failed) return;
    va_list va;
    va_start(va,fmt);
    int count=vsnprintf(o->text,o->space,fmt,va);
    va_end(va);
    if (count<0 || (size_t)count>=o->space) {o->failed=1;return;}
    o->text+=count;
    o->space-=(size_t)count;
}
static void number(struct writer *o, double x) {
    if (isfinite(x)) emit(o,"%.4f",x);
    else emit(o,"null");
}
static double dbpow(double p) {return p>0 ? 10*log10(p) : -INFINITY;}
static double loud(double p) {return dbpow(p)-0.691;}

struct biquad {double b0,b1,b2,a1,a2,z1,z2;};
struct weighting {struct biquad shelf,highpass;};

static struct weighting weights(double rate) {
    // Rate-adapted K weighting (De Man). At 48 kHz these reproduce the
    // coefficients from Tables 1 and 2, including the RLB numerator.
    double k=tan(M_PI*1681.974450955532/rate);
    double q=k/0.7071752369554193;
    double h=pow(10.0,3.99984385397/20.0),m=pow(h,0.499666774155);
    double d=1+q+k*k;
    struct biquad shelf={(h+m*q+k*k)/d,2*(k*k-h)/d,(h-m*q+k*k)/d,
                          2*(k*k-1)/d,(1-q+k*k)/d,0,0};
    k=tan(M_PI*38.13547087613982/rate);
    q=k/0.5003270373253953;
    d=1+q+k*k;
    struct biquad hp={1,-2,1,2*(k*k-1)/d,(1-q+k*k)/d,0,0};
    return (struct weighting){shelf,hp};
}
static inline double apply_filter(struct biquad *f,double x) {
    double y=f->b0*x+f->z1;
    f->z1=f->b1*x-f->a1*y+f->z2;
    f->z2=f->b2*x-f->a2*y;
    return y;
}

// Annex 2's example 4-phase FIR. Coefficients represented as exact
// multiples of 1/8192. The last two phases are the first two reversed.
static inline double intersample(double *v,double sample) {
    static const double taps[2][12]={
        {14,90,-161,272,-487,1125,7964,-838,390,-218,122,-68},
        {-239,240,-424,730,-1364,3810,6388,-1641,832,-477,271,-155}
    };
    memmove(v+1,v,11*sizeof(double));
    v[0]=sample;
    double a=0,b=0,c=0,d=0;
    for(int j=0;j<12;j++) {
        a+=v[j]*taps[0][j];
        b+=v[j]*taps[1][j];
        c+=v[11-j]*taps[1][j];
        d+=v[11-j]*taps[0][j];
    }
    return fmax(fmax(fabs(a),fabs(b)),fmax(fabs(c),fabs(d)))/8192.0;
}

struct peak {double hz,power;};
struct measurement {
    struct wave wave;
    int64_t first,frames;
    double sample_peak,true_peak,integrated,gate,max_momentary,max_short;
    int blocks,passed;
    double bands[BANDS],centroid;
    struct peak peaks[PEAKS];
    size_t fft_size;
    float *excerpt;
    int64_t listen;
};
struct collision {
    double when,overlap,left,right,hz,similarity;
};
struct masking {
    double lo,hi;
    int width,rows,dual,active_a,active_b;
    double *cache,common,total_a,total_b;
    struct collision strongest[EVENTS];
};

static double gated_level(double *blocks,int n,struct measurement *m) {
    // Each block includes four consecutive 100 ms periods. Only complete
    // periods count. The second pass excludes blocks 10 LU below pass one.
    const double absolute=pow(10,(-70+.691)/10);
    double gate=absolute,energy=0;
    for(int pass=0;pass<2;pass++) {
        int used=0;
        double sum=0;
        for(int i=0;i<n;i++) {
            if (blocks[i]<=gate) continue;
            sum+=blocks[i];
            used++;
        }
        if (!used) return -INFINITY;
        energy=sum/used;
        if (!pass) gate=fmax(absolute,energy/10);
        else {m->passed=used; m->gate=loud(gate);}
    }
    return loud(energy);
}

struct window {
    int n,logn,channels,hop,filled,serial;
    double hz,scale,weight;
    FFTSetupD fft;
    DSPDoubleSplitComplex z;
    double *data,*hann,*ring[2],*power,*spectrum;
};

static int make_window(struct window *w,struct measurement *m,struct masking *mask) {
    w->channels=m->wave.channels;
    int rate=m->wave.rate;
    w->logn=10;
    while ((1<<w->logn)<rate*.126) ++w->logn;
    int n=w->n=1<<w->logn;
    m->fft_size=(size_t)n;
    w->hz=(double)rate/n;
    w->hop=n/4;
    w->filled=3*n/4;
    w->data=calloc(7*(size_t)n,sizeof(double));
    if (!w->data) return METER_LIMIT;
    w->fft=vDSP_create_fftsetupD(w->logn,kFFTRadix2);
    if (!w->fft) return METER_LIMIT;
    w->z.realp=w->data;
    w->z.imagp=w->data+n;
    w->hann=w->data+2*n;
    w->ring[0]=w->data+3*n;
    w->ring[1]=w->data+4*n;
    w->power=w->data+5*n;
    w->spectrum=w->data+6*n;
    for (int i=0;i<n;i++) {
        double v=.5-.5*cos(2*M_PI*i/n);
        w->hann[i]=v;
        w->weight+=v*v;
    }
    w->scale=1.0/(n*w->weight*w->channels);
    if (mask && !mask->cache) {
        int bins=(int)floor(mask->hi/w->hz)-(int)ceil(mask->lo/w->hz)+1;
        if (bins<1 || bins>MAX_LOW_BINS) return INVALID_REQUEST;
        mask->width=bins;
        mask->rows=(int)(m->frames/w->hop)+4;
        if ((size_t)mask->rows*bins>16000000) return METER_LIMIT;
        mask->cache=calloc((size_t)mask->rows*bins,sizeof(double));
        if (!mask->cache) return METER_LIMIT;
    }
    return 0;
}

static void compare_frame(struct masking *mask,const struct window *w,int second) {
    int first=(int)ceil(mask->lo/w->hz);
    if (w->serial>=mask->rows) return;
    const double *b=w->power+first;
    double *a=mask->cache+(size_t)w->serial*mask->width;
    if (!second) {memcpy(a,b,sizeof(double)*mask->width);return;}
    struct collision e={.when=fmax(0,(w->serial-1)*w->hop/(w->hz*w->n))};
    double best=0;
    for (int i=0;i<mask->width;i++) {
        e.left+=a[i];
        e.right+=b[i];
        double both=fmin(a[i],b[i]);
        e.overlap+=both;
        if (both>best) {best=both;e.hz=(i+first)*w->hz;}
    }
    const double floor_power=3.16227766e-7; // -65 dBFS
    if (e.left>floor_power) {mask->active_a++;mask->total_a+=e.left;}
    if (e.right>floor_power) {mask->active_b++;mask->total_b+=e.right;}
    if (e.left<=floor_power || e.right<=floor_power) return;
    mask->dual++;
    mask->common+=e.overlap;
    if (e.overlap<=floor_power) return;
    e.similarity=2*e.overlap/(e.left+e.right);
    // Preserve at most one strong frame in each 200 ms neighborhood.
    int pos=EVENTS-1;
    for (int i=0;i<EVENTS;i++) {
        if (mask->strongest[i].overlap && fabs(mask->strongest[i].when-e.when)<.2) {
            pos=i;
            break;
        }
    }
    if (mask->strongest[pos].overlap>=e.overlap) return;
    while (pos>0 && mask->strongest[pos-1].overlap<e.overlap) {
        mask->strongest[pos]=mask->strongest[pos-1];
        --pos;
    }
    mask->strongest[pos]=e;
}

static void spectrum_frame(struct window *w,struct masking *mask,int second) {
    int n=w->n;
    memset(w->power,0,(n/2+1)*sizeof(double));
    for(int c=0;c<w->channels;c++) {
        vDSP_vmulD(w->ring[c],1,w->hann,1,w->z.realp,1,n);
        memset(w->z.imagp,0,n*sizeof(double));
        vDSP_fft_zipD(w->fft,&w->z,1,w->logn,FFT_FORWARD);
        for(int i=0;i<=n/2;i++) {
            double re=w->z.realp[i],im=w->z.imagp[i];
            w->power[i]+=(re*re+im*im)*w->scale*((i==0 || i==n/2)?1:2);
        }
        memmove(w->ring[c],w->ring[c]+w->hop,(n-w->hop)*sizeof(double));
    }
    for (int i=0;i<=n/2;i++) w->spectrum[i]+=w->power[i];
    if (mask) compare_frame(mask,w,second);
    w->serial++;
    w->filled=n-w->hop;
}

static void finish_spectrum(struct window *w,struct measurement *m) {
    // Include partial windows at both ends. The four overlapping Hann
    // windows have a constant summed squared weight of 1.5 in the interior.
    double total=0,first_moment=0;
    for (int i=0;i<=w->n/2;i++) {
        double hz=i*w->hz;
        double power=w->spectrum[i]*w->hop/m->frames;
        for(int j=0;j<BANDS;j++)
            if(hz>=edges[j] && hz<edges[j+1]) m->bands[j]+=power;
        if (hz<20 || hz>20000) continue;
        total+=power;
        first_moment+=power*hz;
        if (i==w->n/2 || w->spectrum[i]<w->spectrum[i-1] ||
            w->spectrum[i]<=w->spectrum[i+1] || power<1e-14) continue;
        // Parabolic interpolation around a local maximum of log power.
        double a=log(w->spectrum[i-1]+1e-100),b=log(w->spectrum[i]+1e-100);
        double c=log(w->spectrum[i+1]+1e-100),curvature=a-2*b+c;
        double frac=curvature<0 ? .5*(a-c)/curvature : 0;
        struct peak p={(i+frac)*w->hz,power};
        for(int j=0;j<PEAKS;j++) {
            if (p.power<=m->peaks[j].power) continue;
            struct peak old=m->peaks[j];
            m->peaks[j]=p;
            p=old;
        }
    }
    m->centroid=total>0?first_moment/total:NAN;
}

static int measure(struct measurement *m,struct masking *mask,int second) {
    struct wave *w=&m->wave;
    int rate=w->rate,ch=w->channels;
    struct window win={0};
    double *bins=NULL;
    int rc=make_window(&win,m,mask);
    if (rc) goto done;
    int periods=(int)(10*m->frames/rate)+2;
    bins=calloc(2*(size_t)periods,sizeof(double));
    if (!bins) {rc=METER_LIMIT;goto done;}
    double *blocks=bins+periods;
    if (m->listen) {
        m->excerpt=malloc((size_t)m->listen*ch*sizeof(float));
        if(!m->excerpt) {rc=METER_LIMIT;goto done;}
    }
    struct weighting filter[]={weights(rate),weights(rate)};
    double fir[2][12]={{0}};
    double sum=0,momentary=0,shorter=0;
    int period=0;
    int64_t previous=0,next=llround(.1*rate);
    uint8_t bytes[32768];
    for (int64_t at=0;at<m->frames;) {
        int64_t take=sizeof bytes/w->align;
        if (take>m->frames-at) take=m->frames-at;
        if (!fl_read_frames(w,m->first+at,take,bytes)) {rc=WAVE_CHANGED;goto done;}
        for(int64_t i=0;i<take;i++) {
            int64_t frame=at+i;
            for (int c=0;c<ch;c++) {
                double x=fl_sample(bytes+i*w->align+c*(w->bits/8),w);
                if (!isfinite(x) || fabs(x)>1000000) {rc=BAD_SAMPLES;goto done;}
                if (frame<m->listen) m->excerpt[frame*ch+c]=(float)x;
                win.ring[c][win.filled]=x;
                if (!mask) {
                    m->sample_peak=fmax(m->sample_peak,fabs(x));
                    m->true_peak=fmax(m->true_peak,intersample(fir[c],x));
                    double y=apply_filter(&filter[c].shelf,x);
                    y=apply_filter(&filter[c].highpass,y);
                    sum+=y*y;
                }
            }
            if (++win.filled==win.n) spectrum_frame(&win,mask,second);
            if (!mask && frame+1==next) {
                if (period>=periods) {rc=METER_LIMIT;goto done;}
                bins[period++]=sum;
                sum=0;
                if (period>=4) {
                    double x=0;
                    for(int j=period-4;j<period;j++) x+=bins[j];
                    previous=llround((period-4)*.1*rate);
                    x/=next-previous;
                    blocks[m->blocks++]=x;
                    momentary=fmax(momentary,x);
                }
                if (period>=30) {
                    double x=0;
                    for(int j=period-30;j<period;j++) x+=bins[j];
                    shorter=fmax(shorter,x/(3*rate));
                }
                next=llround((period+1)*.1*rate);
            }
        }
        at+=take;
    }
    while ((int64_t)(win.serial-3)*win.hop<m->frames) {
        for (int c=0;c<ch;c++) memset(win.ring[c]+win.filled,0,(win.n-win.filled)*sizeof(double));
        spectrum_frame(&win,mask,second);
    }
    if (!mask) {
        for(int c=0;c<ch;c++) for(int i=0;i<11;i++)
            m->true_peak=fmax(m->true_peak,intersample(fir[c],0));
        m->true_peak=fmax(m->sample_peak,m->true_peak);
        m->integrated=gated_level(blocks,m->blocks,m);
        m->max_momentary=loud(momentary);
        m->max_short=loud(shorter);
        finish_spectrum(&win,m);
    }
    if (!fl_wave_unchanged(w)) rc=WAVE_CHANGED;
done:
    if (win.fft) vDSP_destroy_fftsetupD(win.fft);
    free(win.data);
    free(bins);
    return rc;
}

static void report_one(struct writer *o,const struct measurement *m) {
    const struct wave *w=&m->wave;
    emit(o,"{\"sample_rate_hz\":%u,\"channels\":%d,\"start_seconds\":%.7f,\"seconds\":%.7f,"
         "\"sample_peak_dbfs\":",w->rate,w->channels,(double)m->first/w->rate,(double)m->frames/w->rate);
    number(o,dbpow(m->sample_peak*m->sample_peak));
    emit(o,",\"true_peak_dbtp\":");
    number(o,dbpow(m->true_peak*m->true_peak));
    emit(o,",\"over_0_dbtp\":%s,\"integrated_lufs\":",m->true_peak>1?"true":"false");
    number(o,m->integrated);
    emit(o,",\"max_momentary_lufs\":");
    number(o,m->max_momentary);
    emit(o,",\"max_short_term_lufs\":");
    number(o,m->max_short);
    emit(o,",\"gate_lufs\":");
    number(o,m->passed ? m->gate : NAN);
    emit(o,",\"blocks\":%d,\"gated_blocks\":%d,\"loudness_status\":\"%s\",",m->blocks,m->passed,
         !m->blocks?"shorter than 400 ms":!m->passed?"below absolute gate":"measured");
    emit(o,"\"fft_size\":%zu,\"bin_hz\":%.5f,\"centroid_hz\":",m->fft_size,(double)w->rate/m->fft_size);
    number(o,m->centroid);
    emit(o,",\"dominant_hz\":[");
    for (int i=0;i<PEAKS && m->peaks[i].power>0;i++) {
        if (m->peaks[i].power<m->peaks[0].power*.00001) break;
        emit(o,"%s%.3f",i?",":"",m->peaks[i].hz);
    }
    emit(o,"],\"bands\":[");
    for(int j=0;j<BANDS && edges[j]<w->rate/2.0;j++) {
        emit(o,"%s{\"low_hz\":%.0f,\"high_hz\":%.1f,\"rms_dbfs\":",j?",":"",
             edges[j],fmin(edges[j+1],w->rate/2.0));
        number(o,dbpow(m->bands[j]));
        emit(o,"}");
    }
    emit(o,"]}");
}

static void report_mask(struct writer *o,const struct measurement pair[2],const struct masking *v) {
    double rate=pair[0].wave.rate;
    emit(o,"\"range_hz\":[%.1f,%.1f],\"start_seconds\":%.7f,\"reference_start_seconds\":%.7f,"
        "\"seconds\":%.7f,\"window_seconds\":%.6f,\"bin_hz\":%.4f,"
        "\"method\":\"Shared spectral energy per Hann window above a -65 dBFS activity floor. Listen at the reported times to assess masking.\",",
        v->lo,v->hi,pair[0].first/rate,pair[1].first/rate,pair[0].frames/rate,
        pair[0].fft_size/rate,rate/pair[0].fft_size);
    double total=v->total_a+v->total_b;
    emit(o,"\"overlap_percent\":%.3f,\"shared_fraction_of_a\":%.5f,\"shared_fraction_of_b\":%.5f,"
         "\"active_frames_a\":%d,\"active_frames_b\":%d,\"simultaneous_frames\":%d,\"hotspots\":[",
         total?200*v->common/total:0,v->total_a?v->common/v->total_a:0,
         v->total_b?v->common/v->total_b:0,v->active_a,v->active_b,v->dual);
    for(int i=0;i<EVENTS && v->strongest[i].overlap>0;i++) {
        const struct collision *e=&v->strongest[i];
        emit(o,"%s{\"offset_seconds\":%.5f,\"hz\":%.2f,\"a_dbfs\":%.3f,\"b_dbfs\":%.3f,"
             "\"shared_dbfs\":%.3f,\"overlap_percent\":%.3f}",i?",":"",e->when,e->hz,
             dbpow(e->left),dbpow(e->right),dbpow(e->overlap),100*e->similarity);
    }
    emit(o,"]");
}

static int joined_audio(struct measurement p[2],const double gain[2],uint8_t *preview,size_t cap) {
    if (!preview || cap<44+4*PREVIEW_SECONDS*PREVIEW_RATE) return CONVERSION_ERROR;
    size_t maxpart=44+2*PREVIEW_SECONDS*PREVIEW_RATE;
    uint8_t *scratch=malloc(maxpart);
    if (!scratch) return METER_LIMIT;
    int first=0;
    for(int i=0;i<2;i++) {
        int channels=p[i].wave.channels;
        // Use equal-power centering when one excerpt is mono.
        double linear=pow(10.0,gain[i]/20.0)*(channels==1?M_SQRT1_2:1.0);
        double fade=.003*p[i].wave.rate;
        for(int64_t f=0;f<p[i].listen;f++) {
            double env=fmin(1.0,fmin(f,p[i].listen-1-f)/fade);
            for(int c=0;c<channels;c++) p[i].excerpt[f*channels+c]*=linear*env;
        }
        int n=fl_make_preview(&p[i].wave,p[i].excerpt,p[i].listen,scratch,maxpart);
        if (n<=0 || (size_t)(first+n)*4+44>cap) {free(scratch);return CONVERSION_ERROR;}
        if (i && n<first) first=n;
        int len=i ? first : n;
        for(int j=0;j<len;j++) {
            uint8_t *dest=preview+44+4*(first+j);
            memcpy(dest,scratch+44+2*j*channels,2);
            memcpy(dest+2,scratch+44+2*(j*channels+channels-1),2);
        }
        first=len;
    }
    free(scratch);
    fl_wave_header(preview,2*first,PREVIEW_RATE,2,16,1);
    return first;
}

static int difference(struct writer *o,struct measurement pair[2],uint8_t *audio,size_t cap) {
    const struct measurement *a=&pair[0],*b=&pair[1];
    emit(o,",\"reference_minus_a_lu\":");
    number(o,b->integrated-a->integrated);
    if (!isfinite(a->integrated) || !isfinite(b->integrated)) {
        emit(o,",\"matched\":false,\"reason\":\"Both selections need at least 400 ms and signal above the absolute gate\"");
        return 0;
    }
    // Match downwards only, with 1 dB of estimated true-peak margin.
    double target=fmin(a->integrated,b->integrated);
    for(int i=0;i<2;i++) target=fmin(target,pair[i].integrated-1-20*log10(pair[i].true_peak));
    double gain[]={target-a->integrated,target-b->integrated};
    emit(o,",\"matched\":true,\"target_lufs\":%.4f,\"gain_a_db\":%.4f,\"gain_b_db\":%.4f,"
         "\"matched_reference_minus_a_db\":[",target,gain[0],gain[1]);
    double nyquist=.5*fmin(a->wave.rate,b->wave.rate);
    for(int j=0;j<BANDS && edges[j+1]<=nyquist;j++) {
        emit(o,"%s{\"low_hz\":%.0f,\"high_hz\":%.0f,\"db\":",j?",":"",edges[j],edges[j+1]);
        number(o,dbpow(b->bands[j])+gain[1]-dbpow(a->bands[j])-gain[0]);
        emit(o,"}");
    }
    emit(o,"]");
    if (a->listen) {
        int n=joined_audio(pair,gain,audio,cap);
        if (n<=0) return n;
        emit(o,",\"listening_order\":[\"a\",\"reference\"],\"switch_seconds\":%.7f,"
             "\"preview_seconds\":%.7f,\"preview_rate_hz\":%d,\"preview_channels\":2",
             (double)n/PREVIEW_RATE,2.0*n/PREVIEW_RATE,PREVIEW_RATE);
    }
    return 0;
}

// settings = mode, start A, start B, duration, listen per side, low Hz, high Hz.
int32_t fl_meter(const uint8_t *src,size_t n,const uint8_t *ref,size_t m,
                 const double *s,size_t count,uint8_t *report,size_t cap,
                 uint8_t *preview,size_t pcap) {
    if (!s || count!=7 || !report || !cap) return INVALID_REQUEST;
    for (size_t i=0;i<count;i++) if (!isfinite(s[i]) || s[i]<0 || s[i]>1000000) return INVALID_REQUEST;
    int mode=(int)s[0];
    if (mode>2 || s[4]>4 || (mode!=1 && s[4]) || s[5]>=s[6] || s[6]>400) return INVALID_REQUEST;
    char file[2][PATH_MAX];
    if (!fl_path_arg(file[0],src,n,".wav") || (mode && !fl_path_arg(file[1],ref,m,".wav"))) return BAD_WAVE;
    struct writer o={(char*)report,cap,0};
    struct measurement p[2]={0};
    struct masking mask={.lo=s[5],.hi=s[6]};
    int rc=0,opened=0;
    int sources=mode?2:1;
    double len=s[3]?s[3]:INFINITY;
    for (int i=0;i<sources;i++) {
        struct wave *w=&p[i].wave;
        rc=fl_open_wave(file[i],w);
        if (rc) goto end;
        opened++;
        p[i].first=llround(s[i+1]*w->rate);
        if (p[i].first>=w->frames) {rc=OUT_OF_BOUNDS;goto end;}
        double available=(double)(w->frames-p[i].first)/w->rate;
        if (s[3]>available+1.0/w->rate) {rc=OUT_OF_BOUNDS;goto end;}
        len=fmin(len,available);
    }
    if (mode==2 && p[0].wave.rate!=p[1].wave.rate) {rc=RATE_MISMATCH;goto end;}
    if (len>MAX_SECONDS) {rc=METER_LIMIT;goto end;}
    for (int i=0;i<sources;i++) {
        p[i].frames=llround(len*p[i].wave.rate);
        if (!p[i].frames) {rc=OUT_OF_BOUNDS;goto end;}
        p[i].listen=llround(fmin(len,s[4])*p[i].wave.rate);
        rc=measure(&p[i],mode==2?&mask:NULL,i);
        if (rc) goto end;
    }
    emit(&o,"{");
    if(mode==2) report_mask(&o,p,&mask);
    else {
        emit(&o,"\"standard\":\"BS.1770-5 K-weighted, 400 ms gating, 4x FIR true-peak estimate\","
                "\"a\":");
        report_one(&o,&p[0]);
        if (mode==1) {
            emit(&o,",\"reference\":");
            report_one(&o,&p[1]);
            rc=difference(&o,p,preview,pcap);
            if (rc) goto end;
        }
    }
    emit(&o,"}");
    if (o.failed || cap-o.space>INT32_MAX) {rc=INVALID_REQUEST;goto end;}
    for(int i=0;i<sources;i++) if (!fl_wave_unchanged(&p[i].wave)) {rc=WAVE_CHANGED;goto end;}
    rc=(int)(cap-o.space);
end:
    for(int i=0;i<opened;i++) {close(p[i].wave.fd);free(p[i].excerpt);}
    free(mask.cache);
    return rc;
}
