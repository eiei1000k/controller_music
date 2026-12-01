/* Test-only HIDAPI implementation. Never opens a physical controller. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

struct info {
    char *path; unsigned short vendor_id,product_id; wchar_t *serial;
    unsigned short release; wchar_t *manufacturer,*product;
    unsigned short usage_page,usage; int interface_number; struct info *next;
};
static struct info entries[3];
static void log_event(const char *event,char side) {
    const char *path=getenv("CM_MOCK_LOG"); if(!path)return;
    FILE *f=fopen(path,"a"); if(f){fprintf(f,"%s %c\n",event,side);fclose(f);}
}
int hid_init(void){return 0;}
int hid_exit(void){return 0;}
struct info *hid_enumerate(unsigned short vendor,unsigned short product){
    (void)vendor;(void)product;
    const char *paths[]={"mock-L","mock-R","mock-P"};
    const unsigned short products[]={0x2006,0x2007,0x2009};
    memset(entries,0,sizeof(entries));
    for(int i=0;i<3;i++){entries[i].path=(char *)paths[i];entries[i].vendor_id=0x057e;entries[i].product_id=products[i];entries[i].next=i<2?&entries[i+1]:NULL;}
    return entries;
}
void hid_free_enumeration(struct info *head){(void)head;}
void *hid_open_path(const char *path){
    char side=path[strlen(path)-1];
    if(getenv("CM_MOCK_FAIL_OPEN")&&side=='R')return NULL;
    char *handle=malloc(1);*handle=side;log_event("OPEN",side);return handle;
}
int hid_write(void *handle,const unsigned char *data,size_t len){
    if(len==10){
        unsigned char neutral[]={0,1,0x40,0x40,0,1,0x40,0x40};
        int stop=memcmp(data+2,neutral,8)==0;
        log_event(stop?"STOP":"RUMBLE",*(char *)handle);
        if(!stop){
            const char *path=getenv("CM_MOCK_LOG");
            FILE *f=path?fopen(path,"a"):NULL;
            if(f){fprintf(f,"PACKET %c ",*(char *)handle);for(int i=2;i<6;i++)fprintf(f,"%02x",data[i]);fprintf(f,"\n");fclose(f);}
        }
        if(!stop&&getenv("CM_MOCK_FAIL_WRITE"))return -1;
    }
    return (int)len;
}
void hid_close(void *handle){log_event("CLOSE",*(char *)handle);free(handle);}
