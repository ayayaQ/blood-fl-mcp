// Bounded adapters for known native FL Studio 26 state layouts, little endian.
// The caller has already checked the plugin, location and control identity.
// Never load plugin code. Reject unknown layouts and out-of-range stored data.
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <zlib.h>

enum { SY_LIMIT = 1024 * 1024, PREFIX = 16 };

static int32_t load_int(const uint8_t *p) {
    int32_t v;
    memcpy(&v,p,sizeof(v));
    return v;
}

static int integral(uint8_t *p,int scale,int offset,double value,double result[2]) {
    int32_t old = load_int(p);
    if (old < offset || old > offset+scale) return 0;
    int32_t next = (int32_t)lrint(value*scale) + offset;
    result[0] = (double)(old-offset)/scale;
    result[1] = (double)(next-offset)/scale;
    memcpy(p,&next,sizeof(next));
    return 1;
}

static int eq(uint8_t *dst,size_t n,int param,double value,double result[2]) {
    if (n != 354 || load_int(dst) != 8 || param < 0 || param >= 36) return 0;
    uint8_t *p = dst+4+4*param;
    if (param < 7 || param == 35) return integral(p,3600,-1800,value,result);
    if (param < 21) return integral(p,65536,0,value,result);
    if (param < 28) return integral(p,7,0,value,result);
    return integral(p,6,-3,value,result);
}

static int flex(uint8_t *dst,size_t n,int param,double value,double result[2]) {
    if (n != 2707 || load_int(dst) != 1 || load_int(dst+4) != 1 ||
        load_int(dst+8) != 2066 || load_int(dst+2066) != 65537 ||
        load_int(dst+2098) != 520 || load_int(dst+2110) != 128 ||
        param < 10 || param > 17) return 0;
    uint8_t *p = dst+2114+param*4;
    float old, next = (float)(lrint(value*65536)/65536.0);
    memcpy(&old,p,sizeof(old));
    if (!isfinite(old) || old < 0 || old > 1) return 0;
    result[0] = old;
    result[1] = next;
    memcpy(p,&next,sizeof(next));
    return 1;
}

static int sytrus_main(uint8_t *data,int p,double value,double result[2]) {
    // Master pitch (2) also rewrites data outside this fixed Main block.
    static const int scales[] = {160,256,0,256,256,256,256,256,256,256,256,
                                 8,128,112,256,96,128,192,512,512};
    static const int offsets[] = {0,-128,0,0,0,-128,0,0,0,-128,0,1,0,16,0,0,0,0,0,0};
    if (p < 0 || p >= 20 || !scales[p]) return 0;
    int at = p < 2 ? 4*p : p < 18 ? 660+4*(p-3) : 760+4*(p-18);
    return integral(data+at,scales[p],offsets[p],value,result);
}

static int sytrus(const uint8_t *src,size_t n,int param,double value,
                  uint8_t *dst,size_t cap,double result[2]) {
    if (n < 8 || n > SY_LIMIT || load_int(src) != 0x001a0003 || cap < 8) return 0;
    uint8_t *data = malloc(SY_LIMIT);
    if (!data) return 0;
    uLong nsrc = n-4, size = SY_LIMIT, space = cap-4;
    int ok = uncompress2(data,&size,src+4,&nsrc) == Z_OK && nsrc == n-4 &&
             size >= 64000 && size <= SY_LIMIT &&
             sytrus_main(data,param,value,result);
    if (ok) {
        memcpy(dst,src,4);
        ok = compress2(dst+4,&space,data,size,Z_BEST_COMPRESSION) == Z_OK;
    }
    free(data);
    return ok ? (int)space+4 : 0;
}

// Return [old normalized double, applied double, serialized state].
int32_t fl_patch_state(int32_t kind,int32_t param,double value,
                       const uint8_t *src,size_t n,uint8_t *out,size_t cap) {
    if (cap < PREFIX || n > cap-PREFIX || n > SY_LIMIT ||
        !isfinite(value) || value < 0 || value > 1) return 0;
    double result[2];
    uint8_t *dst = out+PREFIX;
    int length;
    if (kind == 3) {
        length = sytrus(src,n,param,value,dst,cap-PREFIX,result);
    } else {
        memcpy(dst,src,n);
        int ok = (kind == 1 && eq(dst,n,param,value,result)) ||
                 (kind == 2 && flex(dst,n,param,value,result));
        length = ok ? (int)n : 0;
    }
    if (!length) return 0;
    memcpy(out,result,PREFIX);
    return length+PREFIX;
}
