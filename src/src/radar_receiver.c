/* Address-pinned BlueZ NUS receiver. All BLE/state updates run in this
 * thread's GLib context; `lock` guards what the stream reads. */
#include "radar_receiver.h"
#include "radar_protocol.h"
#include <gio/gio.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#define SERVICE "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
#define NOTIFY "6e400003-b5a3-f393-e0a9-e50e24dcca9e"
static GDBusObjectManager *manager;
static GMainLoop *loop;
static GMutex lock;
static GMainContext *context;
static const atomic_bool *stopping;
static char *address, *device_path, *notify_path, *adapter_path;
static gboolean configured, pending, subscribed, scanning, connected, have_frame, operation_error;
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
cJSON *radar_receiver_snapshot(void) {
    g_mutex_lock(&lock);
    double age=have_frame?(g_get_monotonic_time()-received_mono)/1000000.0:-1;
    gboolean stale=age<0 || age>=2.0;
    const char *status=!configured?"disabled":!connected?"disconnected":!have_frame?"waiting":stale?"stale":!frame.present?"radar_missing":"ok";
    gboolean ok=!strcmp(status,"ok");
    cJSON *out=cJSON_CreateObject(),*targets=cJSON_CreateArray();unsigned level=0;
    if(ok) for(unsigned i=0;i<frame.count;i++) {
        struct radar_target *t=&frame.targets[i];double ttc=-1;unsigned severity=0;
        if(t->direction==1 && t->speed>0) { ttc=t->distance*3.6/t->speed;severity=t->distance<=10 || ttc<=2?3:t->distance<=30 || ttc<=4?2:1; }
        if(severity>level)level=severity;
        cJSON *target=cJSON_CreateObject();
        cJSON_AddNumberToObject(target,"angle_deg",t->angle);cJSON_AddNumberToObject(target,"distance_m",t->distance);
        cJSON_AddNumberToObject(target,"direction",t->direction);cJSON_AddNumberToObject(target,"speed_kmh",t->speed);
        cJSON_AddNumberToObject(target,"snr",t->snr);
        if(ttc<0)cJSON_AddNullToObject(target,"ttc_seconds");else cJSON_AddNumberToObject(target,"ttc_seconds",round(ttc*1000)/1000);
        cJSON_AddItemToArray(targets,target);
    }
    const char *warnings[]={"SAFE","CAUTION","WARNING","DANGER"};
    cJSON_AddNumberToObject(out,"schema_version",1);cJSON_AddStringToObject(out,"source","rear-radar");
    cJSON_AddStringToObject(out,"sensor","LD2451");cJSON_AddStringToObject(out,"status",status);
    cJSON_AddBoolToObject(out,"connected",connected);cJSON_AddStringToObject(out,"device_address",address?address:"");
    cJSON_AddBoolToObject(out,"stale",stale);
    if(connected&&!stale)cJSON_AddBoolToObject(out,"radar_present",frame.present);else cJSON_AddNullToObject(out,"radar_present");
    if(have_frame) {
        cJSON_AddNumberToObject(out,"received_at_ms",(double)received_wall);
        cJSON_AddNumberToObject(out,"age_seconds",round(age*1000)/1000);
        cJSON_AddNumberToObject(out,"sequence",frame.sequence);
    } else { cJSON_AddNullToObject(out,"received_at_ms");cJSON_AddNullToObject(out,"age_seconds");cJSON_AddNullToObject(out,"sequence"); }
    if(ok)cJSON_AddNumberToObject(out,"alarm",frame.alarm);else cJSON_AddNullToObject(out,"alarm");
    cJSON_AddStringToObject(out,"warning",ok?warnings[level]:"UNKNOWN");
    if(ok)cJSON_AddNumberToObject(out,"target_count",frame.count);else cJSON_AddNullToObject(out,"target_count");
    cJSON_AddItemToObject(out,"targets",targets);
    cJSON_AddNumberToObject(out,"frames_received",(double)frames);cJSON_AddNumberToObject(out,"invalid_frames",(double)decoder.errors);
    cJSON_AddNumberToObject(out,"connections",(double)connections);
    if(operation_error)cJSON_AddStringToObject(out,"last_error","BLE operation failed");else cJSON_AddNullToObject(out,"last_error");
    g_mutex_unlock(&lock);
    return out;
}
bool radar_address_valid(const char *text) {
    if(!text || strlen(text)!=17) return false;
    for(int i=0;i<17;i++) if((i%3==2 && text[i]!=':') || (i%3!=2 && !g_ascii_isxdigit(text[i]))) return false;
    return true;
}
static gboolean check_stop(gpointer unused) {
    (void)unused;
    if(!atomic_load(stopping)) return G_SOURCE_CONTINUE;
    g_main_loop_quit(loop);return G_SOURCE_REMOVE;
}
static void attach(GSource *source,GSourceFunc callback) {
    g_source_set_callback(source,callback,NULL,NULL);g_source_attach(source,context);g_source_unref(source);
}
void radar_receiver_run(const char *pinned,const atomic_bool *stop) {
    stopping=stop;
    context=g_main_context_new();g_main_context_push_thread_default(context);
    g_mutex_lock(&lock);address=g_ascii_strup(pinned,-1);configured=TRUE;g_mutex_unlock(&lock);
    loop=g_main_loop_new(context,FALSE);
    /* The client's signals and D-Bus replies are delivered to this thread's context. */
    for(gboolean reported=FALSE;!manager && !atomic_load(stop);) {
        GError *error=NULL;
        manager=g_dbus_object_manager_client_new_for_bus_sync(G_BUS_TYPE_SYSTEM,G_DBUS_OBJECT_MANAGER_CLIENT_FLAGS_DO_NOT_AUTO_START,"org.bluez","/",NULL,NULL,NULL,NULL,&error);
        if(manager) break;
        if(!reported) { fprintf(stderr,"Radar: BlueZ unavailable (%s); retrying every 5 s\n",error->message);reported=TRUE; }
        g_error_free(error);
        for(int i=0;i<50 && !atomic_load(stop);i++) g_usleep(100000);
    }
    if(manager) {
        g_signal_connect(manager,"interface-proxy-properties-changed",G_CALLBACK(properties_changed),NULL);
        g_signal_connect(manager,"object-removed",G_CALLBACK(object_removed),NULL);
        g_signal_connect(manager,"notify::name-owner",G_CALLBACK(owner_changed),NULL);
        attach(g_timeout_source_new_seconds(2),tick);
        attach(g_timeout_source_new(200),check_stop);
        fprintf(stderr,"Address-pinned radar %s\n",address);
        tick(NULL);g_main_loop_run(loop);
        /* Releasing this client's D-Bus connection ends its discovery/notify sessions. */
        g_clear_object(&manager);
    }
    reset_link();
    g_main_loop_unref(loop);loop=NULL;
    g_main_context_pop_thread_default(context);g_main_context_unref(context);context=NULL;
}
