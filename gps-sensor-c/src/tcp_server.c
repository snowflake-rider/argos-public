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
#include "tcp_server.h"

// dfdf
void error_handling(char *msg);

int tcp_server()
{
}

void error_handling(char *msg)
{
    fputs(msg, stderr);
    fputs('\n', stderr);
    exit(1);
}
