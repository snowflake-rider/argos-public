# argosctl v0.1 validation — 2026-10-11 (KST)

[한국어](validation-20261011.md) · **English**

- Native fixture suite passed on macOS ARM64 and pi0805 Linux ARM64, compiled
  with `-Wall -Wextra -Werror`.
- AddressSanitizer and UndefinedBehaviorSanitizer passed the native fixture
  suite on macOS. The existing vendored cJSON object was compiled separately
  with its macOS `sprintf` deprecation warning disabled for this sanitizer run;
  warnings remained errors for the new CLI code.
- All 12 host tests passed, including command validation before connection,
  shell quoting, Tailscale-only selection, response validation, byte/time limits,
  partial failures, and matching native/host schemas.
- Sensor package membership/exclusion tests passed with the CLI sources,
  schema, documentation and native tests included. The host launcher and Python
  tests remain outside the Pi package.
- Live `schema`, `status`, `doctor`, `sensors list`, all three `sensors latest`
  variants, and bounded `logs` succeeded through the installed Mac command
  against pi0805. Remote requests completed in approximately 0.3–0.5 seconds
  during the staging smoke check; this is not a performance guarantee.
- Live observations distinguished fresh no-fix GPS, stale UWB, fresh radar,
  and intentionally inactive LoRa. Services were not restarted, serial ports
  were not opened, and no recorder/outbox data was reset. These observations
  do not validate an outdoor GPS fix, current UWB ranging, LoRa delivery, or
  downstream PostgreSQL commits.
- Live journal validation found that `--user` hid pi0805's shared journal.
  The collector now uses `--user-unit` and a regression check prevents
  reintroducing that file-source restriction. A bounded live radar query then
  returned three records with valid timestamps and messages. Logging
  configuration was unchanged.

Installed Mac command: `~/.local/bin/argosctl` points to the workspace launcher.
Installed Pi command: `~/argos-pi/cli/build/argosctl`, with its private discovery
companion at `~/argos-pi/cli/build/find-modules` and a `~/.local/bin/argosctl`
symlink. Only the new CLI directory and CLI agent instructions were installed;
existing sensor executables and service configurations were preserved.
