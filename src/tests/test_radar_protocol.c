#include "radar_protocol.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
static int accepted;
static struct radar_frame last;
static void receive(const struct radar_frame *f,void *ctx) {(void)ctx;last=*f;accepted++;}
int main(void) {
 struct radar_frame f;
 assert(radar_parse("T,4294967295,1,1,-12,30,1,45,100",&f));
 assert(f.sequence==UINT32_MAX && f.present && f.targets[0].angle==-12);
 assert(radar_parse("N,0",&f) && !f.present);
 assert(radar_parse("T,1,0,0\r",&f) && f.present && f.count==0);
 const char *bad[]={"T,0,1,0","N,1,0","T,0,11,0","N,4294967296","N,-1","N,+1","N, 1","N,1,","T,1,1,0,0,10,2,5,1","T,1,1,0,-129,10,1,5,1","N,9999999999999999999999999"};
 for(unsigned i=0;i<sizeof(bad)/sizeof(bad[0]);i++) assert(!radar_parse(bad[i],&f));
 struct radar_decoder d={0};
 radar_feed(&d,(const unsigned char *)"T,5,0,",6,receive,NULL);
 assert(accepted==0);
 const char *tail="0\nN,6\n";
 radar_feed(&d,(const unsigned char *)tail,strlen(tail),receive,NULL);
 assert(accepted==2 && !last.present && last.sequence==6);
 unsigned char oversized[520];memset(oversized,'1',sizeof(oversized));
 radar_feed(&d,oversized,sizeof(oversized),receive,NULL);
 radar_feed(&d,(const unsigned char *)"N,7\nN,8\n",8,receive,NULL);
 assert(d.errors==1 && accepted==3 && last.sequence==8);
 const unsigned char nul[]={ 'N',',','9',0,'1','\n' };
 radar_feed(&d,nul,sizeof(nul),receive,NULL);
 assert(d.errors==2 && accepted==3);
 puts("protocol checks passed");
}
