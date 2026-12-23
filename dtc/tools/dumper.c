// Enumerate every record of a LAH-format GAG inside a GGP, using the real
// libSTD.so GagDecrypt + the search handle built by OpenFileIssueSearchID.
#include <dlfcn.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <stdlib.h>

typedef int   (*fn_i_s)(const char*);
typedef void* (*fn_p_s)(const char*);
typedef void  (*fn_gag)(void* buf,int len,int mode,void* ctx);

static uint32_t be32(const unsigned char*p){return (p[0]<<24)|(p[1]<<16)|(p[2]<<8)|p[3];}

int main(int argc,char**argv){
    if(argc<3){fprintf(stderr,"usage: %s libSTD.so standalone_gag [maxdump]\n",argv[0]);return 2;}
    const char* libpath=argv[1]; const char* gag=argv[2];
    int maxdump = argc>3?atoi(argv[3]):1000000;

    void* H=dlopen(libpath,RTLD_NOW|RTLD_GLOBAL);
    if(!H){printf("dlopen FAIL %s\n",dlerror());return 1;}
    fn_p_s OpenFileIssueSearchID=(fn_p_s)dlsym(H,"OpenFileIssueSearchID");
    fn_i_s CloseFileIssueSearchID=(fn_i_s)dlsym(H,"CloseFileIssueSearchID");
    fn_gag GagDecrypt=(fn_gag)dlsym(H,"GagDecrypt");
    if(!OpenFileIssueSearchID||!GagDecrypt){printf("missing syms\n");return 1;}

    // standalone mode: no ggp open -> OpenFileIssueSearchID fopens the file directly
    unsigned char* h=(unsigned char*)OpenFileIssueSearchID(gag);
    if(!h){printf("OpenFileIssueSearchID(%s) returned NULL\n",gag);return 4;}

    uint32_t base=*(uint32_t*)(h+0x120);
    int32_t  dirstart=*(int32_t*)(h+0x8);
    uint32_t gagsize=*(uint32_t*)(h+0x124);
    fprintf(stderr,"handle=%p base=%u dirstart=%d gagsize=%u\n",h,base,dirstart,gagsize);
    fprintf(stderr,"handle[0x00..0x18]: ");
    for(int k=0;k<0x18;k++) fprintf(stderr,"%02x ",h[k]); fprintf(stderr,"\n");

    FILE* f=fopen(gag,"rb");
    if(!f){printf("fopen ggp fail\n");return 5;}

    // directory header: 5 bytes at base + max(dirstart,0)
    unsigned char hdr[5];
    long doff = base + (dirstart>0?dirstart:0);
    fseek(f,doff,SEEK_SET); fread(hdr,1,5,f);
    GagDecrypt(hdr,5,12,h);
    uint32_t N=be32(hdr); int keylen=hdr[4]; int stride=keylen+4;
    fprintf(stderr,"records N=%u keylen=%d stride=%d (hdr %02x %02x %02x %02x %02x)\n",
        N,keylen,stride,hdr[0],hdr[1],hdr[2],hdr[3],hdr[4]);
    if(N>5000000){printf("N implausible, abort\n");return 6;}

    unsigned char* rec=malloc(stride);
    unsigned char* txt=malloc(1<<20);
    int dumped=0;
    for(uint32_t i=0;i<N && dumped<maxdump;i++){
        // record i at base + 5 + i*stride (dir data starts right after 5-byte header)
        long roff = base + (dirstart>0?dirstart:0) + 5 + (long)i*stride;
        fseek(f,roff,SEEK_SET);
        if(fread(rec,1,stride,f)!=(size_t)stride) break;
        // key = rec[0..keylen) still EncryptNumber-encoded; dataptr = rec[keylen..keylen+4)
        unsigned char dp[4]; memcpy(dp,rec+keylen,4);
        GagDecrypt(dp,4,11,h);
        uint32_t dataoff=be32(dp);   // big-endian 32-bit offset of text within GAG
        // text at base + dataoff : 2-byte len (mode12) then text (mode1)
        fseek(f, base + dataoff, SEEK_SET);
        unsigned char lb[2]; if(fread(lb,1,2,f)!=2) continue;
        GagDecrypt(lb,2,12,h);
        int tlen=((lb[0]<<8)|lb[1]) - 2;
        if(tlen<0) tlen=0; if(tlen>(1<<20)-1) tlen=(1<<20)-1;
        if(tlen>0){ if(fread(txt,1,tlen,f)!=(size_t)tlen){} GagDecrypt(txt,tlen,1,h); }
        txt[tlen]=0;
        // record text is a sequence of NUL-separated fields: id \0 "CODE desc" \0 ...
        // emit one line; replace internal NULs with TAB so fields stay on one row
        for(int z=0;z<tlen;z++) if(txt[z]==0) txt[z]='\t';
        // trim trailing tabs
        int e=tlen; while(e>0 && (txt[e-1]=='\t'||txt[e-1]=='\n'||txt[e-1]=='\r')) txt[--e]=0;
        printf("%s\n",txt);
        dumped++;
    }
    fprintf(stderr,"dumped %d records\n",dumped);
    fclose(f);
    CloseFileIssueSearchID((const char*)h);
    return 0;
}
