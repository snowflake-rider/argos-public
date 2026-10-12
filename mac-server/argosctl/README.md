# argosctl Mac launcher

Runs the native Argos inspection command through SSH over Tailscale. Requires
Python 3.11+ and SSH; uses only the Python standard library. The checkout must
retain the sibling `argos-pi/cli/schema.json`. No Python is deployed to the Pi.

From the Argos workspace:

```sh
mac-server/argosctl/argosctl schema --json
mac-server/argosctl/argosctl --host pi0805 status --json
mac-server/argosctl/argosctl --host pi0805 doctor --json
mac-server/argosctl/argosctl --host pi0805 sensors list --json
mac-server/argosctl/argosctl --host pi0805 sensors latest gps --json
mac-server/argosctl/argosctl --host pi0805 logs radar --since 5m --limit 50 --json
```

Build the Pi components first with `make cli` in `argos-pi`; see the native
`argos-pi/cli/README.md` for the complete contract and limitations. The default
remote helper is `$HOME/argos-pi/cli/build/argosctl`. `--remote-bin` can select
another absolute helper path. Source data and its discovery companion default
to `$HOME/argos-pi`; use `--root` to select another absolute path on
the Pi. The launcher does not upload files, build code or manage services.

For a convenient `argosctl` command, symlink this executable into a directory
already on PATH (e.g. `~/.local/bin`) after checking the name is unused. Symlinks
are supported; the launcher resolves its actual source location.

`pi0805` and `pi2304` retain their existing SSH aliases for user/key selection and
pin their documented `pi0805.example-tailnet.ts.net` / `pi2304.example-tailnet.ts.net`
destinations. This also supports the Mac sensor bridge running under launchd,
without requiring the Tailscale GUI CLI to produce JSON in a service environment.
Other devices must resolve
unambiguously through `tailscale status --json` to a Tailscale IP. There is no
LAN fallback. SSH requires an existing trusted host key and key authentication;
it will not prompt, accept new host keys, run configured local commands, reuse
multiplexed connections, or enable configured forwards/proxies. `schema` is
always local and does not connect even if `--host` is supplied.

JSON is the default, including errors. Native exit 0/1/2 is preserved; host
transport/helper/protocol failures use exit 3. `ok` describes collection success,
not sensor health. No remote action is automatically retried. SSH receives up
to 8 seconds to connect, with a total native-budget-plus-10-second host deadline.
Remote stdout is capped at 2 MiB and raw SSH stderr is not exposed in JSON.

Tests from the workspace root:

```sh
make -C argos-pi test-cli
python3 -m unittest discover -s mac-server/argosctl/tests -v
```

Tests use fixture databases and mock transports; no live SSH connection is
required. They cover one-request SSH dispatch, safe quoting, tailnet selection,
argument validation before network access, time/output bounds, partial failures,
JSON protocol validation, and schema agreement with the native helper.

For development, `--local-bin /absolute/path/to/argosctl` runs the native helper
locally. Host fixture tests belong here, outside the Pi deployment package.
