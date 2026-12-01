# Contributing to Argos

[한국어](CONTRIBUTING.md) · **English**

## Where code goes

Every folder at the top level has one job. New code goes into the group that matches
where it runs.

| Folder | Holds | Rule |
| --- | --- | --- |
| `devices/` | Code that runs on hardware: the Pi, the ESP32 and STM32 boards, the Jetson | One folder per device role |
| `apps/` | What riders look at: the iPhone app, the web app, the Pi dashboard | One folder per client |
| `server/` | Services that run on the Mac | One folder per service, each with its own start, stop and status command |
| `tools/` | Inspection and testing without hardware | Never needed for the system to run |
| `docs/` | Documents that span components: `hardware/`, `records/`, `presentation/` | Component docs stay in the component |
| `experiments/` | Work that is not part of the running system | Only `server/qwen-tts` reads from it (its reference voice) |

Within a group:

1. **Two READMEs per folder.** `README.md` is Korean and is the default; `README.en.md`
   is the English copy. Both carry the language switcher under the title. Other
   documents follow the same pattern (`X.md` and `X.en.md`).
2. **Paths across components.** Code that reaches another component computes the path
   from its own file location or from the repository root. It never relies on the
   working directory.
3. **Repository paths are not device paths.** `~/argos-pi` and `~/gps-api` on a Pi,
   `%h/...` in systemd units, and `~/.config/argos/` on the Mac are install locations.
   They do not change when folders here move.
4. **Records are history.** Files under `docs/records/` describe what was done on a
   given day. Do not edit them; add a new dated record instead.
5. **No secrets in Git.** Credentials live under `~/.config/argos/` or in ignored
   `*.env` files.

## Tests

Run the checks from the repository root:

| Command | What it runs |
| --- | --- |
| `make test` | Everything below except `make ios` |
| `make test-pi` | Pi C tests that need only a C compiler, and the Pi release allowlist |
| `make test-python` | Python services, the Pi phone API, the Jetson codec, and the tools |
| `make test-web` | Web app tests, lint and production build |
| `make test-osrm` | OSRM fixture generator tests |
| `make check-links` | Every relative link and heading anchor in the Markdown files |
| `make ios` | iPhone app build for the simulator (macOS with Xcode) |

GitHub Actions runs the same targets for every push to `main` and every pull request.

These need hardware or private setup and are not in `make test`:

| Part | How to check it |
| --- | --- |
| Full Pi tests (GPSD, NATS, GLib) | `make -C devices/pi test-sensors` on a Pi |
| STM32 firmware | `make` in `devices/stm32-display` with `arm-none-eabi-gcc` |
| ESP32 firmware | PlatformIO, see `devices/esp32-radar` |
| Pi dashboard | Qt 6 and CMake, see `apps/pi-dashboard` |
| Spoken ride summary | MLX on Apple silicon, see `server/qwen-tts` |
| Routing engine | The Korean map data, see `server/osrm` |
| Whole Mac pipeline | `tools/sim-stack/simctl start`, which needs the live database settings |

## Commits and pull requests

- Branch from `main` and open a pull request. CI must pass before merging.
- Write the commit subject as `Area: what changed`, for example
  `server/api: reject empty ride uploads`. Say why in the body.
- Keep each change focused on one thing. [AGENTS.md](AGENTS.md) has the working rules
  for the live system.

## License

Argos is under the [Apache License 2.0](LICENSE). Contributions are accepted under the
same license. Vendored third-party code keeps its own license:
`devices/pi/src/third_party/`, `devices/jetson-vision/vendor/` and
`server/reverse-geocoding/firmware/nanopb/`.
