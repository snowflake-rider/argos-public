#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <string.h>
#include <arpa/inet.h>
#include <sys/types.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <pthread.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <dirent.h>
#include <sys/time.h>
#include <time.h>
#include <errno.h>
#include <tailscale.h>
#include "tcp_tail_server.h"

#define ERRMSG_BUF 256
static char errmsg[ERRMSG_BUF];

int tcp_tail_server()
{
}

int err(tailscale ts)
{
    tailscale_errmsg(ts, errmsg, sizeof(errmsg));
    return 1;
}