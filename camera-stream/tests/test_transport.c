#define _POSIX_C_SOURCE 200809L
#include "../src/transport.h"
#include <arpa/inet.h>
#include <assert.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/wait.h>
#include <unistd.h>

static void read_exact(int fd,unsigned char *buf,size_t n) {
    while (n) { ssize_t k=read(fd,buf,n); assert(k>0); buf+=k; n-=(size_t)k; }
}
static void scenario(int kind) {
    int server=socket(AF_INET,SOCK_STREAM,0); assert(server>=0);
    struct sockaddr_in addr={.sin_family=AF_INET,.sin_addr.s_addr=htonl(0x7f000001UL)};
    assert(!bind(server,(struct sockaddr *)&addr,sizeof addr)); assert(!listen(server,1));
    socklen_t len=sizeof addr; assert(!getsockname(server,(struct sockaddr *)&addr,&len));
    char port[8]; snprintf(port,sizeof port,"%u",ntohs(addr.sin_port));
    pid_t child=fork(); assert(child>=0);
    if (!child) {
        alarm(10);
        int fd=accept(server,NULL,NULL); assert(fd>=0);
        unsigned char buf[64]; read_exact(fd,buf,12); assert(!memcmp(buf,"ARGOS1 test\n",12));
        if (kind==2) { assert(write(fd,"NO\n",3)==3); close(fd); _exit(0); }
        assert(write(fd,"O",1)==1); assert(write(fd,"K\n",2)==2);
        read_exact(fd,buf,16);
        const unsigned char expected[]={0,0,0,4,0,0,0,0,0,0,0,1,255,216,255,217};
        assert(!memcmp(buf,expected,sizeof expected)); assert(read(fd,buf,1)==0);
        const char *reply=kind==1 ? "DONE 0\n" : "DONE 1\n";
        for (size_t i=0;i<strlen(reply);++i) assert(write(fd,reply+i,1)==1);
        close(fd); _exit(0);
    }
    if (kind==2) assert(localcloud_open(port,"test")==-1);
    else {
        assert(!localcloud_open(port,"test"));
        const unsigned char jpeg[]={255,216,255,217};
        assert(!localcloud_frame(jpeg,sizeof jpeg,1));
        assert(localcloud_close()==(kind==1 ? -1 : 0));
    }
    close(server); int status; assert(waitpid(child,&status,0)==child);
    assert(WIFEXITED(status) && !WEXITSTATUS(status));
}
int main(void) {
    signal(SIGPIPE,SIG_IGN);
    assert(localcloud_open("0","test")==-1);
    assert(localcloud_open("65536","test")==-1);
    assert(localcloud_open("invalid","test")==-1);
    scenario(0); scenario(1); scenario(2);
    puts("PASS: framed TCP bytes, fragmented replies, rejected handshake, rejected incomplete acknowledgement, invalid ports");
    return 0;
}
