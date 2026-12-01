# Pinned renderer and dependency licenses

[한국어](DEPENDENCIES.md) · **English**

| Component | Version / immutable revision | License / notes |
|---|---|---|
| MapLibre Native Qt | v3.0.0, `d929c783737120787b43417d9ef05da88da75dfd` | C++ core BSD-2-Clause. Qt Location/QML plugin LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only; not linked by this app. |
| MapLibre Native engine | gitlink `0a4e5a4474b54a36ffbe331a0f058124b5a4783a` | BSD-2-Clause; vendored dependencies have their own notices. The submodule tree is pinned transitively. |
| Qt | Debian 13 Qt 6.8.2 (application minimum 6.8) | Qt Quick/Core/Network/Concurrent/OpenGL: LGPL-3.0/GPL/commercial options; review module-specific notices and dynamic-linking obligations. |
| GStreamer | Debian 13 1.26.2, existing video path | LGPL-2.1-or-later core; plugin and codec licenses vary. No decoder bundling/license grant implied. |
| SQLite | Debian 13 3.46.1 | Public domain; WAL durability needs working local storage fsync. |
| ICU | Debian 13 76.1 | Unicode/ICU license; renderer dependency. |
| Local demo style/geometry/GPX | this repository's `assets/demo/` | CC0-1.0; created fictional fixture, no third-party cartography. |

`build-maplibre.sh` checks out the exact Qt release commit, and `git submodule update --init --recursive` checks out its exact engine/vendor commits. It disables Qt Location (avoids private Qt Location ABI) and enables the upstream widgets option solely to satisfy the v3.0.0 unconditional test configuration reference to `Qt::OpenGLWidgets`. The application links `QMapLibre::Core`, not the widget or Qt Location plugin. `find_package(QMapLibre 3.0.0 EXACT)` rejects a mismatched renderer. Do not delete upstream LICENSES/NOTICE files when redistributing dependency sources/binaries. Audit transitive `vendor/*/LICENSE*` for a distribution; this table is not a replacement for those notices.

Compatibility: upstream declares Qt >=6.5, including 6.8; the portable Qt backend uses the system C++ compiler, Qt network/SQL, ICU and OpenGL/GLES. `docs/TRACKING_VALIDATION.md` records actual x86_64 and ARM64 build evidence. Cloud build success does not validate Raspberry Pi V3D, physical touch, or real camera acceleration.

OS security package revisions may advance; use Debian's security updates and record `dpkg-query -W` with each deployment. The existing `dependency-versions.txt` belongs to the prior Pi measurement, not this cloud run. No redistribution license is assigned to the application as a whole by this milestone; preserve existing source ownership and review obligations before distributing binaries.
