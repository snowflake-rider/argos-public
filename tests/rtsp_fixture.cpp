#include <gst/gst.h>
#include <gst/rtsp-server/rtsp-server.h>
#include <cstring>
int main(int argc, char **argv) {
    gst_init(&argc, &argv);
    const bool hevc = argc > 1 && std::strcmp(argv[1], "h265") == 0;
    auto *server = gst_rtsp_server_new();
    g_object_set(server, "address", "127.0.0.1", "service", "18554", nullptr);
    auto *mounts = gst_rtsp_server_get_mount_points(server);
    auto *factory = gst_rtsp_media_factory_new();
    gst_rtsp_media_factory_set_launch(factory, hevc
        ? "( videotestsrc is-live=true pattern=ball ! video/x-raw,width=640,height=360,framerate=15/1,format=I420 ! videoconvert ! x265enc tune=zerolatency speed-preset=ultrafast ! rtph265pay name=pay0 pt=96 )"
        : "( videotestsrc is-live=true pattern=ball ! video/x-raw,width=640,height=360,framerate=15/1,format=I420 ! videoconvert ! x264enc tune=zerolatency speed-preset=ultrafast ! rtph264pay name=pay0 pt=96 )");
    gst_rtsp_mount_points_add_factory(mounts, "/preview", factory);
    g_object_unref(mounts);
    if (!gst_rtsp_server_attach(server, nullptr)) return 1;
    auto *loop = g_main_loop_new(nullptr, FALSE);
    g_main_loop_run(loop);
    g_main_loop_unref(loop);
    g_object_unref(server);
}
