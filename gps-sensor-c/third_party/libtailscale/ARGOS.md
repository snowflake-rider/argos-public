# Vendored libtailscale

Upstream: https://github.com/tailscale/libtailscale
Revision: 59d4bb82744915815178e0f0776d60026a397ee7
License: BSD-3-Clause (LICENSE).
Verified against upstream HEAD on 2026-10-08.

Rebuilt on pi0805 with Go 1.25.5, Linux ARM64:
    make -B c-archive

The generated libtailscale.a is architecture-specific and ignored by upstream's
.gitignore. Rebuild after a clean checkout:
    sh tools/build-libtailscale.sh

Use tailscale.h from C; Xmake has the include/link paths and pthread/dl/m.
Run: xmake build test-libtailscale && xmake run test-libtailscale

This is an embedded Go-backed C API. Installing/linking it does not connect the
GPS streamer to a tailnet. The streamer still uses its explicit dry-run callback.
The Pi's existing system Tailscale/SSH connection is independent and unchanged.
