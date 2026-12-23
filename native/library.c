// Stock and user FL libraries. No shell, plugin scan or arbitrary directories.
#include <errno.h>
#include <fcntl.h>
#include <fts.h>
#include <limits.h>
#include <pwd.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>
#include <unistd.h>

#define PATCHES "/Applications/FL Studio 2026.app/Contents/Resources/FL/Data/Patches"
#define USERFL "/Documents/Image-Line/FL Studio"

static const char *roots[]={
    PATCHES "/Plugin database", PATCHES "/Plugin presets", PATCHES "/Packs",
    "~" USERFL "/Presets/Plugin database", "~" USERFL "/Presets/Plugin presets",
    "~" USERFL "/Audio", "/Library/Audio/Plug-Ins", "~/Library/Audio/Plug-Ins",
    "~" USERFL "/Presets/Packs/FLEX", "~" USERFL "/Packs/FLEX"
};

static int folder(char *dst, size_t index) {
    const char *path=roots[index];
    if (path[0]!='~') return strlcpy(dst,path,PATH_MAX)<PATH_MAX;
    struct passwd *pw=getpwuid(getuid());
    if (!pw || !pw->pw_dir || !*pw->pw_dir) return 0;
    return snprintf(dst,PATH_MAX,"%s%s",pw->pw_dir,path+1)<PATH_MAX;
}

static int ends(const char *path, const char *ext) {
    size_t n=strlen(path),len=strlen(ext);
    return n>len && !strcasecmp(path+n-len,ext);
}

static int is_sample(const char *p) {
    return ends(p,".wav") || ends(p,".aif") || ends(p,".aiff") || ends(p,".flac");
}

static int fst_type(const char *p) {
    uint8_t b[22];
    int fd=open(p,O_RDONLY|O_NOFOLLOW|O_CLOEXEC|O_NONBLOCK);
    if (fd<0) return 0;
    struct stat st;
    int ok=!fstat(fd,&st) && S_ISREG(st.st_mode) && st.st_size<=16777216 &&
       read(fd,b,sizeof b)==sizeof b && !memcmp(b,"FLhd\6\0\0\0\60\0",10) &&
       !memcmp(b+14,"FLdt",4);
    close(fd);
    return ok;
}

// 1 instrument FST, 2 effect FST, 3 sample, 4 installed AU/VST bundle, 5 FLEX pack.
// The latter are browse-only. Loading uses a saved FL plugin preset.
static int kind_for(const char *p) {
    if (is_sample(p)) return 3;
    if (ends(p,".flexpack") || ends(p,".flex2pack")) return 5;
    if (ends(p,".fst")) {
        if (strcasestr(p,"/Generators/")) return 1;
        if (strcasestr(p,"/Effects/")) return 2;
    }
    if (ends(p,".vst") || ends(p,".vst3") || ends(p,".component")) return 4;
    return 0;
}

int32_t fl_asset_kind(const uint8_t *s,size_t n) {
    char path[PATH_MAX];
    if (!n || n>=sizeof path || s[0]!='/' || memchr(s,0,n)) return 0;
    memcpy(path,s,n);
    path[n]=0;
    int kind=kind_for(path);
    if (kind==3) {
        int fd=open(path,O_RDONLY|O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC);
        if (fd<0) return 0;
        struct stat st;
        char b[12];
        int valid=!fstat(fd,&st) && S_ISREG(st.st_mode) && st.st_size>=12 &&
                  read(fd,b,sizeof b)==sizeof b &&
                  ((!memcmp(b,"RIFF",4) && !memcmp(b+8,"WAVE",4)) ||
                   (!memcmp(b,"FORM",4) && (!memcmp(b+8,"AIFF",4) || !memcmp(b+8,"AIFC",4))) ||
                    !memcmp(b,"fLaC",4));
        close(fd);
        return valid ? kind : 0;
    }
    return (kind==1 || kind==2) && fst_type(path) ? kind : 0;
}

static int order(const FTSENT **a,const FTSENT **b) {
    return strcmp((*a)->fts_name,(*b)->fts_name);
}

// Output is a header followed by compact kind, source and path rows.
// Reject line breaks and unknown byte sequences at the Blood boundary.
int32_t fl_catalog(const uint8_t *s,size_t n,int32_t want,int32_t skip,int32_t limit,
                   uint8_t *out,size_t cap) {
    if (n>256 || want<0 || want>5 || skip<0 || limit<1 || limit>64 || cap<2) return -1;
    char query[257];
    if (n) memcpy(query,s,n);
    query[n]=0;
    int seen=0,used=0,visits=0,partial=0;
    size_t written=1;
    for(size_t root=0;root<sizeof roots/sizeof *roots && !partial;root++) {
        char path[PATH_MAX];
        if (!folder(path,root)) continue;
        char *paths[]={path,NULL};
        size_t prefix=strlen(path);
        FTS *walk=fts_open(paths,FTS_PHYSICAL|FTS_NOCHDIR|FTS_XDEV,order);
        if (!walk) continue;
        FTSENT *node;
        while((node=fts_read(walk))) {
            if (++visits>200000) {partial=2;break;}
            int dir=node->fts_info==FTS_D;
            if (!dir && node->fts_info!=FTS_F) continue;
            const char *p=node->fts_path;
            int kind=kind_for(p);
            if (dir && (node->fts_name[0]=='.' || kind==4 || node->fts_level>=16))
                fts_set(walk,node,FTS_SKIP);
            if (!kind || dir!=(kind==4) || (want && kind!=want) || node->fts_name[0]=='.' ||
                node->fts_pathlen>=PATH_MAX || node->fts_pathlen<=prefix ||
                (n && !strcasestr(p+prefix,query)) || strpbrk(p,"\r\n\t")) continue;
            if ((kind==1 || kind==2) && !fst_type(p)) continue;
            if (seen++<skip) continue;
            if (used>=limit) {partial=1;break;}
            int len=snprintf((char*)out+written,cap-written,"%d%c%s\n",kind,
                 root<3?'F':root==6?'S':'U',p);
            if (len<0 || (size_t)len>=cap-written) {fts_close(walk); return -1;}
            written+=(size_t)len;
            used++;
        }
        fts_close(walk);
    }
    out[0]=(uint8_t)partial;
    return (int32_t)written;
}

// A Sampler channel stores a path, not an embedded waveform. Bind newly
// referenced file contents to editor previews as well as the FLP bytes.
#include <CommonCrypto/CommonDigest.h>
int32_t fl_sample_hash(const uint8_t *s,size_t n,uint8_t *out,size_t cap) {
    if (cap!=CC_SHA256_DIGEST_LENGTH || fl_asset_kind(s,n)!=3) return -1;
    char path[PATH_MAX];
    memcpy(path,s,n);
    path[n]=0;
    int fd=open(path,O_RDONLY|O_CLOEXEC|O_NOFOLLOW|O_NONBLOCK);
    if(fd<0) return -1;
    struct stat start,end;
    CC_SHA256_CTX ctx;
    int ok=!fstat(fd,&start) && S_ISREG(start.st_mode) && start.st_size>=12 &&
           start.st_size<=1024LL*1024*1024 && CC_SHA256_Init(&ctx);
    off_t at=0;
    uint8_t block[32768];
    while (ok && at<start.st_size) {
        ssize_t got=read(fd,block,sizeof block);
        if (got<0 && errno==EINTR) continue;
        if (got<=0 || !CC_SHA256_Update(&ctx,block,(CC_LONG)got)) {ok=0;break;}
        at+=got;
    }
    ok=ok && at==start.st_size && !fstat(fd,&end) && start.st_size==end.st_size &&
       start.st_mtimespec.tv_sec==end.st_mtimespec.tv_sec &&
       start.st_mtimespec.tv_nsec==end.st_mtimespec.tv_nsec && CC_SHA256_Final(out,&ctx);
    close(fd);
    return ok?0:-1;
}
