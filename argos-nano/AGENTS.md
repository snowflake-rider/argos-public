# Jetson Nano vision code

- This repository owns Nano detection, its launcher, tests, and protocol copy.
- Keep host deployment and video sender scripts in the sibling `mac-server/`.
- Pi receiver code belongs in `argos-pi/vision-telemetry`; do not add a Pi runtime here.
- Preserve the existing JetPack container, TensorRT engine, CUDA dependencies,
  and uv environment on Nano. Do not install into system Python.
- Never commit video, model binaries, local environments, credentials, or live state.
- Keep the codec, C bridge, and generated schema compatible with the Pi copy.
  Rebuild `build/libcounts.so` on each architecture; do not copy it between hosts.
- Run `sh build.sh` and the local unittest suite after code changes.
