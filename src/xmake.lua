add_rules("mode.debug", "mode.release")

option("gpsd_root")
    set_default("")
    set_showmenu(true)
    set_description("Optional user-local GPSD runtime prefix")
option_end()

-- Shared measurement contract; archived readers are never compiled.
add_includedirs("src")

-- Independent USB UWB tools; no GPSD, database, or Tailscale dependencies.
target("uwb-sensor")
    set_kind("binary")
    set_default(false)
    set_languages("c11")
    add_files("src/uwb_main.c", "src/uwb_sensor.c")
    set_warnings("all", "extra", "error")

target("test-uwb-sensor")
    set_kind("binary")
    set_default(false)
    set_languages("c11")
    add_files("tests/test_uwb_sensor.c", "src/uwb_sensor.c")
    set_warnings("all", "extra", "error")

target("test-uwb-recorder")
    set_kind("binary")
    set_default(false)
    set_languages("c11")
    add_files("tests/test_uwb_recorder.c", "src/uwb_recorder.c", "src/uwb_sensor.c")
    add_syslinks("sqlite3", "pthread")
    set_warnings("all", "extra", "error")

local function simulator()
    add_files("src/sim.c", "third_party/cjson/cJSON.c")
    add_includedirs("third_party/cjson")
    add_syslinks("m")
end

local function gpsd_library()
    add_syslinks("gps", "m")
    local root = get_config("gpsd_root")
    if root and #root > 0 then
        add_includedirs(path.join(root, "usr/include"))
        add_linkdirs(path.join(root, "usr/lib/aarch64-linux-gnu"))
        add_rpathdirs(path.join(root, "usr/lib/aarch64-linux-gnu"))
    end
end

local function gpsd_backend()
    add_files("src/gpsd_reader.c", "src/find_module.c")
    gpsd_library()
end

target("find-modules")
    set_kind("binary")
    set_default(false)
    set_languages("c11")
    add_files("src/find_module_main.c", "src/find_module.c")
    gpsd_library()
    set_warnings("all", "extra", "error")

target("test-find-module")
    set_kind("binary")
    set_default(false)
    set_languages("c11")
    add_files("tests/test_find_module.c", "src/find_module.c")
    gpsd_library()
    set_warnings("all", "extra", "error")
    add_cflags("-UNDEBUG")

target("nanopb")
    set_kind("static")
    set_default(false)
    add_files("third_party/nanopb/pb_common.c", "third_party/nanopb/pb_encode.c",
              "third_party/nanopb/pb_decode.c", "src/generated/gps.pb.c")
    add_includedirs("third_party/nanopb", "src/generated", {public = true})

target("osrm-client")
    set_kind("static")
    set_default(false)
    add_files("src/osrm_client.c")
    add_includedirs("src", {public = true})
    add_syslinks("m", {public = true})
    set_warnings("all", "extra", "error")

target("gps-sensor-c")
    set_kind("binary")
    add_files("src/main.c", "src/gps_protobuf.c",
              "src/gps_stream.c", "src/gps_session.c")
    simulator()
    add_deps("nanopb", "osrm-client")
    gpsd_backend()
    set_rundir("$(projectdir)")
    add_includedirs("third_party/libtailscale")
    add_linkdirs("third_party/libtailscale")
    add_links("tailscale")
    add_syslinks("pthread", "dl", "m")

    if is_mode("debug") then
        add_defines("DEBUG")
    elseif is_mode("check") then
        add_defines("CHECK")
    end
    

target("test-db-writer")
    set_kind("binary")
    set_default(false)
    add_files("tests/test_db_writer.c", "src/db_writer.c")
    add_includedirs("src")
    add_syslinks("sqlite3")
    set_warnings("all", "error")
    add_cflags("-UNDEBUG")

target("test-osrm-client")
    set_kind("binary")
    set_default(false)
    add_files("tests/test_osrm_client.c")
    add_deps("osrm-client")
    set_warnings("all", "extra", "error")
    add_cflags("-UNDEBUG")

target("test-gps-protobuf")
    set_kind("binary")
    set_default(false)
    add_files("tests/test_gps_protobuf.c", "src/gps_protobuf.c", "src/gps_stream.c",
              "src/gps_session.c")
    add_includedirs("src")
    add_deps("nanopb")
    set_warnings("all", "error")
    add_cflags("-UNDEBUG")

--
-- If you want to known more usage about xmake, please see https://xmake.io
--
-- ## FAQ
--
-- You can enter the project directory firstly before building project.
--
--   $ cd projectdir
--
-- 1. How to build project?
--
--   $ xmake
--
-- 2. How to configure project?
--
--   $ xmake f -p [macosx|linux|iphoneos ..] -a [x86_64|i386|arm64 ..] -m [debug|release]
--
-- 3. Where is the build output directory?
--
--   The default output directory is `./build` and you can configure the output directory.
--
--   $ xmake f -o outputdir
--   $ xmake
--
-- 4. How to run and debug target after building project?
--
--   $ xmake run [targetname]
--   $ xmake run -d [targetname]
--
-- 5. How to install target to the system directory or other output directory?
--
--   $ xmake install
--   $ xmake install -o installdir
--
-- 6. Add some frequently-used compilation flags in xmake.lua
--
-- @code
--    -- add debug and release modes
--    add_rules("mode.debug", "mode.release")
--
--    -- add macro definition
--    add_defines("NDEBUG", "_GNU_SOURCE=1")
--
--    -- set warning all as error
--    set_warnings("all", "error")
    add_cflags("-UNDEBUG")
--
--    -- set language: c99, c++11
--    set_languages("c99", "c++11")
--
--    -- set optimization: none, faster, fastest, smallest
--    set_optimize("fastest")
--
--    -- add include search directories
--    add_includedirs("/usr/include", "/usr/local/include")
--
--    -- add link libraries and search directories
--    add_links("tbox")
--    add_linkdirs("/usr/local/lib", "/usr/lib")
--
--    -- add system link libraries
--    add_syslinks("z", "pthread")
--
--    -- add compilation and link flags
--    add_cxflags("-stdnolib", "-fno-strict-aliasing")
--    add_ldflags("-L/usr/local/lib", "-lpthread", {force = true})
--
-- @endcode
--

-- Optional file recorder; kept separate from the no-file-write protobuf streamer.
target("gps-recorder")
    set_kind("binary")
    set_default(false)
    set_languages("c11")
    add_files("src/recorder.c", "src/recorder_db.c", "src/json_writer.c",
              "src/uwb_recorder.c", "src/uwb_sensor.c")
    simulator()
    add_syslinks("sqlite3", "pthread")
    gpsd_backend()
    set_rundir("$(projectdir)")

target("test-recorder-streaming")
    set_kind("binary")
    set_default(false)
    set_languages("c11")
    add_files("tests/test_recorder_streaming.c", "third_party/cjson/cJSON.c")
    add_includedirs("third_party/cjson")
    add_syslinks("sqlite3", "m")
    set_warnings("all", "extra", "error")
    add_cflags("-UNDEBUG")
    set_rundir("$(projectdir)")

target("test-gpsd")
    set_kind("binary")
    set_default(false)
    add_files("tests/test_gpsd.c")
    add_includedirs("src")
    gpsd_backend()
    set_warnings("all", "error")
    add_cflags("-UNDEBUG")

target("test-libtailscale")
    set_kind("binary")
    set_default(false)
    add_files("tests/test_libtailscale.c")
    add_includedirs("third_party/libtailscale")
    add_linkdirs("third_party/libtailscale")
    add_links("tailscale")
    add_syslinks("pthread", "dl", "m")
    set_warnings("all", "error")
