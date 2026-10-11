#define _GNU_SOURCE
#include "protocol.h"
#include "gpsd_reader.h"
#include "cJSON.h"
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <math.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/ioctl.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

static volatile sig_atomic_t stopped;
static atomic_bool gps_stop;
static pthread_mutex_t gps_lock=PTHREAD_MUTEX_INITIALIZER;
static gps_data_point gps_latest;
static int64_t gps_at;
static int serial_fd=-1;
static unsigned rider, peer_rider, peer_address;
static uint64_t session, sequence, tx_count, ack_count;
static int64_t last_ack_ms, last_ack_mono, pending_at;
static struct lora_peer peer;
static struct lora_packet ack_due;
static char serial_buffer[2048];
static size_t serial_size;
static bool serial_discard;
static bool radio_running, radio_reset;
static unsigned command_failures;
static int64_t ms(clockid_t clock) {
    struct timespec now; clock_gettime(clock,&now); return now.tv_sec*1000LL+now.tv_nsec/1000000;
}
static void stop(int signal) { (void)signal; stopped=1; }
static void *gps_worker(void *unused) {
    (void)unused;
    while (!atomic_load(&gps_stop)) {
        gps_data_point point={0};
        if (read_gpsd(&point)!=0) memset(&point,0,sizeof point);
        pthread_mutex_lock(&gps_lock); gps_latest=point; gps_at=ms(CLOCK_MONOTONIC); pthread_mutex_unlock(&gps_lock);
    }
    close_gpsd_reader(); return NULL;
}
static bool write_all(const char *bytes, size_t count) {
    int64_t deadline=ms(CLOCK_MONOTONIC)+1000;
    while (count && !stopped) {
        ssize_t sent=write(serial_fd,bytes,count);
        if (sent>0) { bytes+=sent; count-=(size_t)sent; }
        else if (sent<0 && errno!=EINTR && errno!=EAGAIN) return false;
        else { struct pollfd p={.fd=serial_fd,.events=POLLOUT}; (void)poll(&p,1,20); }
        if (ms(CLOCK_MONOTONIC)>=deadline) return false;
    }
    return count==0;
}
/* Returns a complete bounded line; overflow is discarded until the next newline. */
static bool line_read(char *out, size_t capacity, int timeout) {
    struct pollfd p={.fd=serial_fd,.events=POLLIN};
    if (poll(&p,1,timeout)<=0) return false;
    char byte;
    while (read(serial_fd,&byte,1)==1) {
        if (byte=='\n') {
            if (!serial_discard) {
                while (serial_size && serial_buffer[serial_size-1]=='\r') serial_size--;
                if (serial_size<capacity) { memcpy(out,serial_buffer,serial_size); out[serial_size]=0; serial_size=0; return true; }
            }
            serial_size=0; serial_discard=false;
        } else if (!serial_discard) {
            if (serial_size<sizeof serial_buffer-1) serial_buffer[serial_size++]=byte;
            else { serial_size=0; serial_discard=true; }
        }
    }
    return false;
}
static void received(const char *line) {
    if (radio_running && (!strcmp(line,"+READY") || !strcmp(line,"+RESET"))) {
        radio_reset=true;
        return;
    }
    struct lora_packet packet; int rssi,snr; int64_t now=ms(CLOCK_REALTIME), mono=ms(CLOCK_MONOTONIC);
    if (!lora_receive(line,peer_address,peer_rider,now,&packet,&rssi,&snr)) return;
    if (packet.kind=='A') {
        if (packet.session==session && packet.sequence==sequence && pending_at>0 && mono-pending_at<LORA_FRESH_MS) {
            if (last_ack_mono<pending_at) ack_count++;
            last_ack_ms=now; last_ack_mono=mono;
        }
    } else if (lora_accept(&peer,&packet,now,mono)) {
        peer.rssi=rssi; peer.snr=snr;
        ack_due=(struct lora_packet){.kind='A',.rider=rider,.session=packet.session,.sequence=packet.sequence};
    }
}
static bool command(const char *text, const char *prefix, char *reply, size_t size) {
    char bytes[512]; int n=snprintf(bytes,sizeof bytes,"%s\r\n",text);
    if (n<0 || n>=(int)sizeof bytes || !write_all(bytes,(size_t)n)) return false;
    int64_t deadline=ms(CLOCK_MONOTONIC)+3000;
    while (!stopped && ms(CLOCK_MONOTONIC)<deadline) {
        char line[2048]; if (!line_read(line,sizeof line,100)) continue;
        if (radio_running && (!strcmp(line,"+READY") || !strcmp(line,"+RESET"))) {
            radio_reset=true; return false;
        }
        if (!strncmp(line,"+RCV=",5)) { received(line); continue; }
        if (!strncmp(line,"+ERR=",5)) return false;
        if (!strncmp(line,prefix,strlen(prefix))) {
            if (reply && size) {
                if (strlen(line)>=size) return false;
                memcpy(reply,line,strlen(line)+1);
            }
            return true;
        }
    }
    return false;
}
static bool setting(const char *key, const char *value, bool configure) {
    char query[96],expected[96],reply[128];
    snprintf(query,sizeof query,"AT+%s?",key); snprintf(expected,sizeof expected,"+%s=%s",key,value);
    char prefix[48]; snprintf(prefix,sizeof prefix,"+%s=",key);
    if (!command(query,prefix,reply,sizeof reply)) return false;
    if (!strcmp(reply,expected)) return true;
    if (!configure) { fprintf(stderr,"LoRa %s differs from paired configuration\n",key); return false; }
    snprintf(query,sizeof query,"AT+%s=%s",key,value);
    if (!command(query,"+OK",NULL,0)) return false;
    snprintf(query,sizeof query,"AT+%s?",key);
    return command(query,prefix,reply,sizeof reply) && !strcmp(reply,expected);
}
static bool send_packet(struct lora_packet *packet) {
    if (stopped || radio_reset || command_failures>=3) return false;
    char payload[241],text[300]; packet->sent_ms=ms(CLOCK_REALTIME);
    int length=lora_encode(payload,sizeof payload,packet); if (length<0) return false;
    snprintf(text,sizeof text,"AT+SEND=%u,%d,%s",peer_address,length,payload);
    return command(text,"+OK",NULL,0);
}
static void save_status(const char *path) {
    int64_t now=ms(CLOCK_REALTIME),mono=ms(CLOCK_MONOTONIC);
    bool fresh=lora_peer_fresh(&peer,now,mono);
    cJSON *out=cJSON_CreateObject();
    cJSON_AddNumberToObject(out,"schema_version",1); cJSON_AddNumberToObject(out,"rider_id",rider);
    cJSON_AddNumberToObject(out,"peer_rider_id",peer_rider); cJSON_AddNumberToObject(out,"observed_at_ms",(double)now);
    cJSON_AddStringToObject(out,"transport","lora"); cJSON_AddBoolToObject(out,"connected",fresh);
    cJSON_AddNumberToObject(out,"sent_count",(double)tx_count); cJSON_AddNumberToObject(out,"received_count",(double)peer.count);
    cJSON_AddNumberToObject(out,"ack_count",(double)ack_count);
    cJSON_AddBoolToObject(out,"delivery_confirmed",last_ack_ms && now>=last_ack_ms && now-last_ack_ms<LORA_FRESH_MS && mono-last_ack_mono<LORA_FRESH_MS);
    cJSON_AddNumberToObject(out,"last_ack_ms",(double)last_ack_ms);
    if (peer.count) {
        cJSON_AddNumberToObject(out,"received_at_ms",(double)peer.received_ms);
        cJSON_AddNumberToObject(out,"age_ms",(double)(mono-peer.received_mono));
        cJSON_AddNumberToObject(out,"sent_at_ms",(double)peer.packet.sent_ms);
        cJSON_AddNumberToObject(out,"rssi_dbm",peer.rssi); cJSON_AddNumberToObject(out,"snr_reported",peer.snr);
    }
    bool fix=fresh && peer.packet.fix_ms>0 && peer.packet.fix_ms<=now+2000 && now-peer.packet.fix_ms<LORA_FRESH_MS;
    cJSON_AddBoolToObject(out,"fix_valid",fix);
    if (fix) {
        cJSON_AddNumberToObject(out,"latitude",peer.packet.lat); cJSON_AddNumberToObject(out,"longitude",peer.packet.lng);
        cJSON_AddNumberToObject(out,"fix_at_ms",(double)peer.packet.fix_ms);
    }
    char *json=cJSON_PrintUnformatted(out); cJSON_Delete(out);
    if (!json) return;
    char temporary[4096]; int n=snprintf(temporary,sizeof temporary,"%s.tmp",path);
    if (n>0 && n<(int)sizeof temporary) {
        FILE *file=fopen(temporary,"w");
        if (file) {
            bool ok=fputs(json,file)>=0;
            if (fclose(file)!=0) ok=false;
            if (ok) (void)rename(temporary,path);
        }
    }
    free(json);
}
int main(int argc, char **argv) {
    const char *port=NULL,*gps_device=NULL,*status=NULL,*key_file=NULL; bool probe=false,configure=false;
    for (int i=1;i<argc;i++) {
        if (!strcmp(argv[i],"--probe")) probe=true;
        else if (!strcmp(argv[i],"--configure")) configure=true;
        else if (i+1<argc && !strcmp(argv[i],"--port")) port=argv[++i];
        else if (i+1<argc && !strcmp(argv[i],"--gps-device")) gps_device=argv[++i];
        else if (i+1<argc && !strcmp(argv[i],"--status")) status=argv[++i];
        else if (i+1<argc && !strcmp(argv[i],"--key-file")) key_file=argv[++i];
        else if (i+1<argc && !strcmp(argv[i],"--rider")) { const char *s=argv[++i]; rider=!strcmp(s,"1")?1:!strcmp(s,"2")?2:0; }
        else { fprintf(stderr,"Invalid arguments\n"); return 2; }
    }
    if (!port || (!probe && ((rider!=1 && rider!=2) || !gps_device || !status || !key_file))) {
        fprintf(stderr,"Usage: argos-lora --port UART [--probe | --rider 1|2 --gps-device GPSD_DEVICE --status FILE --key-file FILE [--configure]]\n"); return 2;
    }
    signal(SIGINT,stop); signal(SIGTERM,stop); signal(SIGPIPE,SIG_IGN);
    serial_fd=open(port,O_RDWR|O_NOCTTY|O_NONBLOCK|O_CLOEXEC);
    if (serial_fd<0 || flock(serial_fd,LOCK_EX|LOCK_NB)<0 || ioctl(serial_fd,TIOCEXCL)<0) { perror("LoRa UART unavailable or busy"); return 1; }
    struct termios tty;
    if (tcgetattr(serial_fd,&tty)<0) return 1;
    cfmakeraw(&tty); cfsetispeed(&tty,B115200); cfsetospeed(&tty,B115200);
    tty.c_cflag|=CLOCAL|CREAD; tty.c_cflag&=~CRTSCTS; tty.c_cc[VMIN]=0; tty.c_cc[VTIME]=0;
    if (tcsetattr(serial_fd,TCSANOW,&tty)<0 || tcflush(serial_fd,TCIFLUSH)<0) return 1;
    if (!command("AT","+OK",NULL,0)) { fprintf(stderr,"No LoRa AT response at 115200 baud\n"); return 1; }
    if (probe) {
        const char *keys[]={"ADDRESS","NETWORKID","BAND","PARAMETER","MODE","CRFOP"};
        for (size_t i=0;i<sizeof keys/sizeof *keys;i++) {
            char query[64],prefix[64],reply[256]; snprintf(query,sizeof query,"AT+%s?",keys[i]); snprintf(prefix,sizeof prefix,"+%s=",keys[i]);
            if (!command(query,prefix,reply,sizeof reply)) return 1;
            puts(reply);
        }
        close(serial_fd); return 0;
    }
    peer_rider=3-rider; peer_address=200+peer_rider;
    char address[16]; snprintf(address,sizeof address,"%u",200+rider);
    if (!setting("ADDRESS",address,configure) || !setting("NETWORKID","6",configure) ||
        !setting("BAND","920900000",configure) || !setting("PARAMETER","9,7,1,4",configure) || !setting("MODE","0",configure)) {
        fprintf(stderr,"LoRa paired configuration unavailable\n"); return 1;
    }
    /* The module encryption key is reset at boot and never logged. */
    char key[34]={0}; FILE *secret=fopen(key_file,"r");
    if (!secret || fread(key,1,33,secret)!=32) { if(secret) fclose(secret); fprintf(stderr,"Invalid LoRa key file\n"); return 1; }
    fclose(secret);
    for (int i=0;i<32;i++) if (!((key[i]>='0' && key[i]<='9') || (key[i]>='A' && key[i]<='F'))) { fprintf(stderr,"Invalid LoRa key format\n"); return 1; }
    char crypt[48]; snprintf(crypt,sizeof crypt,"AT+CPIN=%s",key); memset(key,0,sizeof key);
    bool encrypted=command(crypt,"+OK",NULL,0); memset(crypt,0,sizeof crypt);
    if (!encrypted) { fprintf(stderr,"LoRa encryption setup failed\n"); return 1; }
    int random=open("/dev/urandom",O_RDONLY|O_CLOEXEC);
    if (random<0 || read(random,&session,sizeof session)!=(ssize_t)sizeof session || !session) return 1;
    close(random);
    if (prepare_gpsd_reader("2947",gps_device)!=0) return 1;
    pthread_t worker; if (pthread_create(&worker,NULL,gps_worker,NULL)) return 1;
    int64_t now=ms(CLOCK_REALTIME), next=ms(CLOCK_MONOTONIC)+5000-((now-(rider-1)*2500)%5000), saved=0;
    fprintf(stderr,"LoRa GPS exchange running for rider %u, peer %u\n",rider,peer_rider);
    radio_running=true;
    while (!stopped && !radio_reset && command_failures<3) {
        char line[2048]; if (line_read(line,sizeof line,50)) received(line);
        if (stopped || radio_reset) break;
        if (ack_due.sequence) {
            struct lora_packet ack=ack_due; ack_due.sequence=0;
            command_failures=send_packet(&ack) ? 0 : command_failures+1;
        }
        if (stopped || radio_reset || command_failures>=3) break;
        int64_t mono=ms(CLOCK_MONOTONIC);
        if (mono>=next) {
            next=mono+5000;
            gps_data_point point; int64_t measured;
            pthread_mutex_lock(&gps_lock); point=gps_latest; measured=gps_at; pthread_mutex_unlock(&gps_lock);
            struct lora_packet packet={.kind='G',.rider=rider,.session=session,.sequence=++sequence};
            now=ms(CLOCK_REALTIME);
            if (point.position_valid && point.datetime_valid && measured>0 && mono>=measured && mono-measured<3000) {
                struct tm utc={.tm_year=point.year-1900,.tm_mon=point.month-1,.tm_mday=point.day,.tm_hour=point.hour,.tm_min=point.minute,.tm_sec=(int)point.second};
                int64_t stamp=(int64_t)timegm(&utc)*1000+(int64_t)((point.second-floor(point.second))*1000);
                if (stamp>0 && stamp<=now+2000 && now-stamp<3000) { packet.fix_ms=stamp; packet.lat=point.latitude_deg; packet.lng=point.longitude_deg; }
            }
            pending_at=mono;
            if (send_packet(&packet)) { tx_count++; command_failures=0; }
            else command_failures++;
        }
        if (stopped || radio_reset || command_failures>=3) break;
        if (mono-saved>=250) { save_status(status); saved=mono; }
    }
    atomic_store(&gps_stop,true); pthread_join(worker,NULL);
    (void)unlink(status); close(serial_fd);
    if (radio_reset || command_failures>=3) {
        fprintf(stderr,"LoRa module reset or repeated command failures; reinitialization required\n"); return 1;
    }
    return 0;
}
