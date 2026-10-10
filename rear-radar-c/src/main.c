/* Address-pinned BlueZ NUS receiver. All BLE/state updates run in the GLib loop. */
#include <gio/gio.h>
#include <glib-unix.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include "protocol.h"
#define SERVICE "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
#define NOTIFY "6e400003-b5a3-f393-e0a9-e50e24dcca9e"
static GDBusObjectManager *manager;
static GMainLoop *loop;
static GMutex lock;
static char *address, *device_path, *notify_path, *adapter_path;
static gboolean pending, subscribed, scanning, connected, have_frame, operation_error;
static guint64 connections, frames;
static gint64 received_mono, received_wall;
static struct radar_frame frame;
static struct radar_decoder decoder;

static void reset_link(void) {
    g_mutex_lock(&lock);
    connected=FALSE; have_frame=FALSE; received_mono=received_wall=0;
    decoder.used=0; decoder.discarding=false;
    g_mutex_unlock(&lock);
    subscribed=FALSE; g_clear_pointer(&notify_path,g_free);
}
static void accept_frame(const struct radar_frame *f,void *unused) {
    (void)unused;
    frame=*f; have_frame=TRUE; frames++;
    received_mono=g_get_monotonic_time(); received_wall=g_get_real_time()/1000;
    operation_error=FALSE;
}
static char *property_string(GDBusProxy *p,const char *name) {
    GVariant *v=g_dbus_proxy_get_cached_property(p,name);
    char *s=v?g_variant_dup_string(v,NULL):NULL;
    if(v)g_variant_unref(v);
    return s;
}
static gboolean property_bool(GDBusProxy *p,const char *name) {
    GVariant *v=g_dbus_proxy_get_cached_property(p,name);
    gboolean b=v && g_variant_get_boolean(v);
    if(v)g_variant_unref(v);
    return b;
}
static void operation_done(GObject *object,GAsyncResult *result,gpointer data) {
    const char *method=data;
    GError *error=NULL;
    GVariant *reply=g_dbus_proxy_call_finish(G_DBUS_PROXY(object),result,&error);
    pending=FALSE;
    if(error) {
        g_printerr("%s: %s\n",method,error->message);
        g_mutex_lock(&lock); operation_error=TRUE; g_mutex_unlock(&lock);
        g_error_free(error);
    } else {
        if(!strcmp(method,"StartNotify") && connected) subscribed=TRUE;
        if(!strcmp(method,"StartDiscovery")) scanning=TRUE;
        if(!strcmp(method,"StopDiscovery")) scanning=FALSE;
        g_variant_unref(reply);
    }
}
static void call(GDBusProxy *proxy,const char *method) {
    pending=TRUE;
    g_dbus_proxy_call(proxy,method,NULL,G_DBUS_CALL_FLAGS_NONE,10000,NULL,operation_done,(gpointer)method);
}
static GDBusProxy *interface_at(const char *path,const char *iface) {
    return path?G_DBUS_PROXY(g_dbus_object_manager_get_interface(manager,path,iface)):NULL;
}
static void properties_changed(GDBusObjectManagerClient *m,GDBusObjectProxy *obj,GDBusProxy *proxy,GVariant *changed,const gchar *const *invalidated,gpointer data) {
    (void)m;(void)obj;(void)invalidated;(void)data;
    const char *path=g_dbus_proxy_get_object_path(proxy);
    const char *iface=g_dbus_proxy_get_interface_name(proxy);
    if(device_path && !strcmp(path,device_path) && !strcmp(iface,"org.bluez.Device1")) {
        gboolean value;
        if(g_variant_lookup(changed,"Connected","b",&value) && !value) reset_link();
    }
    if(connected && notify_path && !strcmp(path,notify_path) && !strcmp(iface,"org.bluez.GattCharacteristic1")) {
        GVariant *v=g_variant_lookup_value(changed,"Value",G_VARIANT_TYPE("ay"));
        if(v) {
            gsize n;const guint8 *bytes=g_variant_get_fixed_array(v,&n,1);
            g_mutex_lock(&lock);radar_feed(&decoder,bytes,n,accept_frame,NULL);g_mutex_unlock(&lock);
            g_variant_unref(v);
        }
    }
}
static void object_removed(GDBusObjectManager *m,GDBusObject *obj,gpointer unused) {
    (void)m;(void)unused;
    const char *p=g_dbus_object_get_object_path(obj);
    if((device_path && !strcmp(p,device_path)) || (notify_path && !strcmp(p,notify_path))) reset_link();
}
static void owner_changed(GObject *object,GParamSpec *spec,gpointer unused) {
    (void)spec;(void)unused;
    gchar *owner=g_dbus_object_manager_client_get_name_owner(G_DBUS_OBJECT_MANAGER_CLIENT(object));
    if(!owner) { reset_link();scanning=FALSE; }
    g_free(owner);
}
static gboolean tick(gpointer unused) {
    (void)unused;
    if(pending) return G_SOURCE_CONTINUE;
    GList *objects=g_dbus_object_manager_get_objects(manager);
    GDBusProxy *device=NULL,*adapter=NULL;
    for(GList *it=objects;it;it=it->next) {
        GDBusObject *obj=it->data;
        GDBusProxy *p=G_DBUS_PROXY(g_dbus_object_get_interface(obj,"org.bluez.Adapter1"));
        if(p) { if(!adapter && property_bool(p,"Powered")) adapter=p;else g_object_unref(p); }
        p=G_DBUS_PROXY(g_dbus_object_get_interface(obj,"org.bluez.Device1"));
        if(p) {
            char *mac=property_string(p,"Address");
            if(!device && mac && !g_ascii_strcasecmp(mac,address)) device=p;else g_object_unref(p);
            g_free(mac);
        }
    }
    if(adapter) { g_free(adapter_path);adapter_path=g_strdup(g_dbus_proxy_get_object_path(adapter)); }
    if(!device) {
        if(connected) reset_link();
        if(adapter && !scanning) call(adapter,"StartDiscovery");
    } else {
        const char *path=g_dbus_proxy_get_object_path(device);
        if(g_strcmp0(device_path,path)) { reset_link();g_free(device_path);device_path=g_strdup(path); }
        if(!property_bool(device,"Connected")) {
            if(connected) reset_link();
            call(device,"Connect");
        } else {
            g_mutex_lock(&lock);
            if(!connected) { connected=TRUE;connections++;have_frame=FALSE; }
            g_mutex_unlock(&lock);
            if(scanning && adapter) call(adapter,"StopDiscovery");
            else if(!subscribed && property_bool(device,"ServicesResolved")) {
                for(GList *it=objects;it;it=it->next) {
                    GDBusProxy *p=G_DBUS_PROXY(g_dbus_object_get_interface(it->data,"org.bluez.GattCharacteristic1"));
                    if(!p)continue;
                    char *uuid=property_string(p,"UUID"),*service=property_string(p,"Service");
                    GDBusProxy *sp=interface_at(service,"org.bluez.GattService1");
                    char *suuid=sp?property_string(sp,"UUID"):NULL,*parent=sp?property_string(sp,"Device"):NULL;
                    gboolean match=uuid && !g_ascii_strcasecmp(uuid,NOTIFY) && suuid && !g_ascii_strcasecmp(suuid,SERVICE) && !g_strcmp0(parent,device_path);
                    if(match) { g_free(notify_path);notify_path=g_strdup(g_dbus_proxy_get_object_path(p));call(p,"StartNotify"); }
                    g_free(uuid);g_free(service);g_free(suuid);g_free(parent);if(sp)g_object_unref(sp);g_object_unref(p);
                    if(match)break;
                }
            }
        }
    }
    if(adapter)g_object_unref(adapter);
    if(device)g_object_unref(device);
    g_list_free_full(objects,g_object_unref);
    return G_SOURCE_CONTINUE;
}
static char *snapshot(gboolean *healthy) {
    g_mutex_lock(&lock);
    double age=have_frame?(g_get_monotonic_time()-received_mono)/1000000.0:-1;
    gboolean stale=age<0 || age>=2.0;
    const char *status=!connected?"disconnected":!have_frame?"waiting":stale?"stale":!frame.present?"radar_missing":"ok";
    gboolean ok=!strcmp(status,"ok");*healthy=ok;
    GString *targets=g_string_new("[");unsigned level=0;
    if(ok) for(unsigned i=0;i<frame.count;i++) {
        struct radar_target *t=&frame.targets[i];double ttc=-1;unsigned severity=0;
        if(t->direction==1 && t->speed>0) { ttc=t->distance*3.6/t->speed;severity=t->distance<=10 || ttc<=2?3:t->distance<=30 || ttc<=4?2:1; }
        if(severity>level)level=severity;
        g_string_append_printf(targets,"%s{\"angle_deg\":%d,\"distance_m\":%d,\"direction\":%d,\"speed_kmh\":%d,\"snr\":%d,\"ttc_seconds\":",i?",":"",t->angle,t->distance,t->direction,t->speed,t->snr);
        if(ttc<0)g_string_append(targets,"null}");else g_string_append_printf(targets,"%.3f}",ttc);
    }
    g_string_append(targets,"]");
    const char *warnings[]={"SAFE","CAUTION","WARNING","DANGER"};
    char *age_s=have_frame?g_strdup_printf("%.3f",age):g_strdup("null");
    char *time_s=have_frame?g_strdup_printf("%"G_GINT64_FORMAT,received_wall):g_strdup("null");
    char *sequence=have_frame?g_strdup_printf("%u",frame.sequence):g_strdup("null");
    char *alarm=ok?g_strdup_printf("%u",frame.alarm):g_strdup("null");
    char *count=ok?g_strdup_printf("%u",frame.count):g_strdup("null");
    char *result=g_strdup_printf("{\"schema_version\":1,\"source\":\"rear-radar\",\"sensor\":\"LD2451\",\"status\":\"%s\",\"connected\":%s,\"device_address\":\"%s\",\"stale\":%s,\"radar_present\":%s,\"received_at_ms\":%s,\"age_seconds\":%s,\"sequence\":%s,\"alarm\":%s,\"warning\":\"%s\",\"target_count\":%s,\"targets\":%s,\"frames_received\":%"G_GUINT64_FORMAT",\"invalid_frames\":%"G_GUINT64_FORMAT",\"connections\":%"G_GUINT64_FORMAT",\"last_error\":%s}\n",status,connected?"true":"false",address,stale?"true":"false",connected&&!stale?(frame.present?"true":"false"):"null",time_s,age_s,sequence,alarm,ok?warnings[level]:"UNKNOWN",count,targets->str,frames,(guint64)decoder.errors,connections,operation_error?"\"BLE operation failed\"":"null");
    g_free(age_s);g_free(time_s);g_free(sequence);g_free(alarm);g_free(count);g_string_free(targets,TRUE);
    g_mutex_unlock(&lock);return result;
}
static gboolean http_request(GThreadedSocketService *service,GSocketConnection *conn,GObject *source,gpointer data) {
    (void)service;(void)source;(void)data;
    g_socket_set_timeout(g_socket_connection_get_socket(conn),2);
    GInputStream *in=g_io_stream_get_input_stream(G_IO_STREAM(conn));
    char request[1024];gsize used=0;
    while(used<sizeof(request)-1) { gssize n=g_input_stream_read(in,request+used,1,NULL,NULL);if(n!=1)break;if(request[used++]=='\n')break; }
    request[used]=0;
    gboolean health=g_str_has_prefix(request,"GET /health ");
    gboolean known=health || g_str_has_prefix(request,"GET /latest ") || g_str_has_prefix(request,"GET /v1/rear-radar ");
    gboolean healthy=FALSE;char *body=known?snapshot(&healthy):g_strdup("{\"error\":\"not found\"}\n");
    int code=known?(health&&!healthy?503:200):404;
    char *response=g_strdup_printf("HTTP/1.1 %d %s\r\nContent-Type: application/json\r\nContent-Length: %zu\r\nConnection: close\r\nCache-Control: no-store\r\n\r\n%s",code,code==200?"OK":code==503?"Service Unavailable":"Not Found",strlen(body),body);
    g_output_stream_write_all(g_io_stream_get_output_stream(G_IO_STREAM(conn)),response,strlen(response),NULL,NULL,NULL);
    g_io_stream_close(G_IO_STREAM(conn),NULL,NULL);g_free(response);g_free(body);return TRUE;
}
static gboolean stop(gpointer unused) {(void)unused;g_main_loop_quit(loop);return G_SOURCE_REMOVE;}
int main(int argc,char **argv) {
    if(argc!=3 || strcmp(argv[1],"--address") || strlen(argv[2])!=17) { fprintf(stderr,"Usage: %s --address XX:XX:XX:XX:XX:XX\n",argv[0]);return 2; }
    for(int i=0;i<17;i++) if((i%3==2 && argv[2][i]!=':') || (i%3!=2 && !g_ascii_isxdigit(argv[2][i])))return 2;
    address=g_ascii_strup(argv[2],-1);g_mutex_init(&lock);signal(SIGPIPE,SIG_IGN);
    GError *error=NULL;
    manager=g_dbus_object_manager_client_new_for_bus_sync(G_BUS_TYPE_SYSTEM,G_DBUS_OBJECT_MANAGER_CLIENT_FLAGS_DO_NOT_AUTO_START,"org.bluez","/",NULL,NULL,NULL,NULL,&error);
    if(!manager) { g_printerr("BlueZ: %s\n",error->message);return 1; }
    g_signal_connect(manager,"interface-proxy-properties-changed",G_CALLBACK(properties_changed),NULL);
    g_signal_connect(manager,"object-removed",G_CALLBACK(object_removed),NULL);
    g_signal_connect(manager,"notify::name-owner",G_CALLBACK(owner_changed),NULL);
    GSocketService *server=g_threaded_socket_service_new(4);
    GInetAddress *ip=g_inet_address_new_from_string("127.0.0.1");
    GSocketAddress *bind=g_inet_socket_address_new(ip,8768);
    if(!g_socket_listener_add_address(G_SOCKET_LISTENER(server),bind,G_SOCKET_TYPE_STREAM,G_SOCKET_PROTOCOL_TCP,NULL,NULL,&error)) { g_printerr("HTTP: %s\n",error->message);return 1; }
    g_object_unref(bind);g_object_unref(ip);
    g_signal_connect(server,"run",G_CALLBACK(http_request),NULL);g_socket_service_start(server);
    loop=g_main_loop_new(NULL,FALSE);g_timeout_add_seconds(2,tick,NULL);
    g_unix_signal_add(SIGTERM,stop,NULL);g_unix_signal_add(SIGINT,stop,NULL);
    g_print("Address-pinned radar %s; API 127.0.0.1:8768\n",address);tick(NULL);g_main_loop_run(loop);
    /* Closing this client's D-Bus connection releases its discovery/notify sessions. */
    return 0;
}
