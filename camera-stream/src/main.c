/* Pi webcam publisher. FFmpeg only captures native MJPEG; C owns framing,
 * transport selection, backpressure, signal handling and child lifecycle. */
#define _POSIX_C_SOURCE 200809L
#include "transport.h"
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#define MAX_JPEG (4 * 1024 * 1024)
static volatile sig_atomic_t stopping;
static void stop(int sig) { (void)sig; stopping = 1; }
static double now(void) {
    struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec/1e9;
}
static void usage(void) {
    puts("argos-camera [--transport tcp|nats] [--run ID] [--seconds N]\n"
         "  [--size 640x480] [--fps 30] [--device /dev/video0]\n"
         "  [--port 18091] [--check] [--nats-url nats://127.0.0.1:14223]\n"
         "TCP is the default. Port is the Pi loopback Mesh/SSH tunnel to the\n"
         "Mac recorder. MP4 references are published by the recorder to JetStream.\n"
         "--check does not capture. localcloud remains an alias for tcp.");
}
int main(int argc, char **argv) {
    const char *transport="tcp", *port="18091", *run=NULL;
    const char *size="640x480", *fps="30", *device="/dev/video0";
#ifdef ARGOS_ENABLE_LEGACY_NATS
    const char *nats_url="nats://127.0.0.1:14223";
#endif
    double seconds=600; bool check=false;
    for (int i=1; i<argc; ++i) {
        const char *key=argv[i];
        if (!strcmp(key,"--help")) { usage(); return 0; }
        if (!strcmp(key,"--check")) { check=true; continue; }
        if (i+1 == argc) { fprintf(stderr,"Missing value: %s\n",key); return 2; }
        const char *value=argv[++i];
        if (!strcmp(key,"--transport")) transport=value;
        else if (!strcmp(key,"--port")) port=value;
        else if (!strcmp(key,"--run")) run=value;
        else if (!strcmp(key,"--device")) device=value;
        else if (!strcmp(key,"--size")) size=value;
        else if (!strcmp(key,"--fps")) fps=value;
        else if (!strcmp(key,"--seconds")) {
            char *end; seconds=strtod(value,&end);
            if (*end || !isfinite(seconds) || seconds<=0) { fprintf(stderr,"Invalid seconds\n"); return 2; }
        }
#ifdef ARGOS_ENABLE_LEGACY_NATS
        else if (!strcmp(key,"--nats-url")) nats_url=value;
#endif
        else { fprintf(stderr,"Unknown option: %s\n",key); return 2; }
    }
    unsigned int width,height; char tail;
    char *end; long rate=strtol(fps,&end,10);
    if (*end || rate<1 || rate>120 || sscanf(size,"%ux%u%c",&width,&height,&tail)!=2 ||
        width<16 || height<16 || width>4096 || height>2160) {
        fprintf(stderr,"Invalid size or fps\n"); return 2;
    }
    char generated[40];
    if (!run) {
        struct timespec ts; clock_gettime(CLOCK_REALTIME,&ts);
        snprintf(generated,sizeof(generated),"pi%lx%lx%lx",(unsigned long)ts.tv_sec,
                 (unsigned long)ts.tv_nsec,(unsigned long)getpid()); run=generated;
    }
    if (!*run || strlen(run)>100) { fprintf(stderr,"Invalid run ID\n"); return 2; }
    for (const char *p=run; *p; ++p) if (!isalnum((unsigned char)*p) && *p!='-' && *p!='_') {
        fprintf(stderr,"Invalid run ID\n"); return 2;
    }
    int (*publish)(const unsigned char *,size_t,uint64_t)=localcloud_frame;
    int (*close_transport)(void)=localcloud_close;
    signal(SIGPIPE,SIG_IGN);
    struct sigaction action={0}; action.sa_handler=stop; sigemptyset(&action.sa_mask);
    sigaction(SIGINT,&action,NULL); sigaction(SIGTERM,&action,NULL);
    int opened;
    if (!strcmp(transport,"tcp") || !strcmp(transport,"localcloud")) opened=localcloud_open(port,run);
    else if (!strcmp(transport,"nats")) {
#ifdef ARGOS_ENABLE_LEGACY_NATS
        publish=legacy_nats_frame; close_transport=legacy_nats_close;
        opened=legacy_nats_open(nats_url,run);
#else
        fprintf(stderr,"Legacy NATS is excluded from this build. Use make ENABLE_LEGACY_NATS=1.\n"); return 2;
#endif
    } else { fprintf(stderr,"Unknown transport\n"); return 2; }
    if (opened) { fprintf(stderr,"Cannot connect to %s; check adapter/receiver and SSH tunnel.\n",transport); return 1; }
    if (check) { printf("{\"check\":\"ok\",\"transport\":\"%s\"}\n",transport); return close_transport() ? 1 : 0; }
    int pipes[2];
    if (pipe(pipes)) { perror("pipe"); close_transport(); return 1; }
    pid_t child=fork();
    if (child==0) {
        close(pipes[0]); dup2(pipes[1],STDOUT_FILENO); close(pipes[1]);
        execlp("ffmpeg","ffmpeg","-hide_banner","-loglevel","error","-nostdin",
               "-f","v4l2","-input_format","mjpeg","-video_size",size,"-framerate",fps,
               "-i",device,"-an","-c:v","copy","-f","image2pipe","-flush_packets","1","pipe:1",(char *)NULL);
        perror("ffmpeg"); _exit(127);
    }
    close(pipes[1]);
    if (child<0) { perror("fork"); close(pipes[0]); close_transport(); return 1; }
    unsigned char *jpeg=malloc(MAX_JPEG); size_t used=0;
    uint64_t sequence=0; bool inside=false; int previous=-1, result=0;
    double deadline=now()+seconds;
    if (!jpeg) { result=1; stopping=1; }
    while (!stopping && now()<deadline) {
        struct pollfd fd={.fd=pipes[0],.events=POLLIN};
        int ready=poll(&fd,1,200);
        if (ready<0 && errno==EINTR) continue;
        if (ready<0) { perror("poll"); result=1; break; }
        if (!ready) continue;
        unsigned char chunk[65536]; ssize_t count=read(pipes[0],chunk,sizeof(chunk));
        if (count<0 && errno==EINTR) continue;
        if (count<=0) { fprintf(stderr,"Camera capture ended unexpectedly\n"); result=1; break; }
        for (ssize_t i=0; i<count && !stopping; ++i) {
            unsigned char byte=chunk[i];
            if (!inside) {
                if (previous==0xff && byte==0xd8) { jpeg[0]=0xff; jpeg[1]=0xd8; used=2; inside=true; }
            } else {
                if (used==MAX_JPEG) { fprintf(stderr,"JPEG exceeds 4 MiB\n"); result=1; stopping=1; break; }
                jpeg[used++]=byte;
                if (previous==0xff && byte==0xd9) {
                    if (publish(jpeg,used,++sequence)) { fprintf(stderr,"Transport failed; recording may have pending clips\n"); result=1; stopping=1; break; }
                    inside=false; used=0;
                }
            }
            previous=byte;
        }
    }
    free(jpeg); kill(child,SIGTERM);
    fcntl(pipes[0],F_SETFL,O_NONBLOCK);
    unsigned char discard[65536];
    int status; double reap_deadline=now()+3;
    while (waitpid(child,&status,WNOHANG)==0) {
        while (read(pipes[0],discard,sizeof(discard))>0) {}
        if (now()>reap_deadline) { kill(child,SIGKILL); while (waitpid(child,&status,0)<0 && errno==EINTR) {} break; }
        struct timespec pause={.tv_nsec=20000000}; nanosleep(&pause,NULL);
    }
    close(pipes[0]);
    if (close_transport()) {
        fprintf(stderr,"Adapter did not confirm all frames before disconnect\n"); result=1;
    }
    if (!sequence && !result) { fprintf(stderr,"No webcam frames captured\n"); result=1; }
    printf("{\"transport\":\"%s\",\"run\":\"%s\",\"frames_sent\":%llu}\n",transport,run,(unsigned long long)sequence);
    return result;
}
