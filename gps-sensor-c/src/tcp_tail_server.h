#pragma once

#define BUF_SIZE 100
#define MAX_CLNT 1
#define ID_SIZE 10
#define ARR_CNT 5

typedef struct
{
    char *fd;
    char *from;
    char *to;
    char *msg;
    int len;
} MSG;

typedef struct
{
    int index;
    int fd;
    char ip[20];
    char id[ID_SIZE];
    char pw[ID_SIZE];

} CLIENT;

int err(tailscale ts);