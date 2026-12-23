// Exploratory harness for ThinkCar/Kingbolen libSTD.so GGP/GAG decryptor.
// Runs on-device (arm64 Android). dlopens the real lib so its init
// constructors set up the global AES key schedule, then drives the
// open->enumerate->decrypt path and dumps results.
#include <dlfcn.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <stdlib.h>
#include <ctype.h>

static uintptr_t BASE;
static void* H;

static void hexdump(const unsigned char* p, int n){
    for(int i=0;i<n;i++){ printf("%02x",p[i]); if((i&15)==15) printf("\n"); else printf(" "); }
    if(n&15) printf("\n");
}
static void dump_printable(const unsigned char* p, int n){
    for(int i=0;i<n;i++) putchar(isprint(p[i])||p[i]=='\n'||p[i]=='\t'?p[i]:'.');
    putchar('\n');
}

typedef int   (*fn_i_s)(const char*);
typedef void  (*fn_v)(void);

int main(int argc,char**argv){
    if(argc<3){ fprintf(stderr,"usage: %s <libSTD.so> <dat> [entryname]\n",argv[0]); return 2; }
    const char* libpath=argv[1];
    const char* dat=argv[2];
    const char* entry = argc>3?argv[3]:NULL;

    H=dlopen(libpath, RTLD_NOW|RTLD_GLOBAL);
    if(!H){ printf("dlopen FAIL: %s\n", dlerror()); return 1; }
    void* s_decrypt=dlsym(H,"decrypt");
    if(!s_decrypt){ printf("no decrypt sym: %s\n",dlerror()); return 1; }
    BASE=(uintptr_t)s_decrypt - 0x3a074;
    printf("H=%p base=0x%lx decrypt=%p\n",H,(unsigned long)BASE,s_decrypt);

    fn_i_s ggp_Open=(fn_i_s)dlsym(H,"ggp_Open");
    fn_v   GetAllGGpInfo=(fn_v)dlsym(H,"GetAllGGpInfo");
    // internal loader at file vaddr 0x3b578
    typedef int (*fn_loader)(const char*);
    fn_loader loader=(fn_loader)(BASE+0x3b578);
    typedef int (*fn_off)(const char*,const char*);
    fn_off GetGAGOffsetFromGGP=(fn_off)dlsym(H,"GetGAGOffsetFromGGP");
    fn_off GetGAGSizeFromGGP=(fn_off)dlsym(H,"GetGAGSizeFromGGP");

    printf("ggp_Open=%p GetAllGGpInfo=%p loader=%p GetGAGOffset=%p\n",
        ggp_Open,GetAllGGpInfo,loader,GetGAGOffsetFromGGP);

    unsigned char* graw=(unsigned char*)(BASE+0x119730);

    printf("--- loader('%s') ret=",dat);
    int lr=loader(dat);
    printf("%d\n",lr);
    if(lr!=0){ printf("loader failed; abort\n"); return 3; }

    unsigned char* dir=*(unsigned char**)graw;   // [0x119730] -> dir struct
    printf("dir struct=%p\n",dir);
    printf("dir bytes [0x100..0x120]:\n"); hexdump(dir+0x100,0x20);
    void* rawarr=*(void**)(dir+0x118);
    uint32_t base_off=*(uint32_t*)(dir+0x110);
    uint32_t stride=*(uint32_t*)(dir+0x114);
    uint32_t cnt=*(uint8_t*)(dir+0x10c);
    printf("raw: arr=%p base_off=%u stride=%u count=%u\n",rawarr,base_off,stride,cnt);

    // Walk raw entries directly: each stride bytes; name at +0x10 (0x21 enc bytes),
    // offset at +0x40, size at +0x44  (from GetAllGGpInfo disasm).
    typedef void (*fn_dec)(void*);
    fn_dec dec=(fn_dec)dlsym(H,"decrypt");
    if(rawarr && cnt && cnt<100000){
        unsigned char* p=(unsigned char*)rawarr + base_off;
        int lim = cnt<400?cnt:400;
        for(int i=0;i<lim;i++){
            unsigned char namebuf[0x40]; memset(namebuf,0,sizeof namebuf);
            memcpy(namebuf, p+0x00, 0x20); // name field = entry[0..0x20)
            dec(namebuf); // in-place decrypt
            uint32_t off=*(uint32_t*)(p+0x40);
            uint32_t sz=*(uint32_t*)(p+0x44);
            printf("[%3d] off=%-10u size=%-8u name='%s'\n",i,off,sz,namebuf);
            p += stride;
        }
    }

    if(entry){
        int off=GetGAGOffsetFromGGP((char*)entry,(char*)dat);
        int sz=GetGAGSizeFromGGP((char*)entry,(char*)dat);
        printf("=== GAG '%s' off=%d size=%d\n",entry,off,sz);
        if(off>0 && sz>0){
            FILE* f=fopen(dat,"rb");
            unsigned char* buf=malloc(sz+1);
            fseek(f,off,SEEK_SET); size_t rd=fread(buf,1,sz,f); fclose(f);
            buf[sz]=0;
            printf("read %zu bytes. raw head:\n",rd);
            hexdump(buf,128);
            printf("raw head printable:\n"); dump_printable(buf,256);
            // save raw to file for pulling
            char outp[512]; snprintf(outp,sizeof outp,"%s.raw",dat);
            FILE* o=fopen(outp,"wb"); fwrite(buf,1,sz,o); fclose(o);
            printf("saved raw -> %s\n",outp);
            free(buf);
        }
    }
    return 0;
}
