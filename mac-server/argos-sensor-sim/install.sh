#!/bin/sh
set -eu
sim_root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
sim_bin_dir=${ARGOS_SIM_BIN_DIR:-"$HOME/.local/bin"}
mkdir -p "$sim_bin_dir"
if [ -L "$sim_bin_dir/argos-sensor-sim" ] && [ "$(readlink "$sim_bin_dir/argos-sensor-sim")" = "$sim_root/argos-sensor-sim" ]; then
    printf '%s\n' 'argos-sensor-sim is already installed.'
    exit 0
fi
# ln without -f refuses to overwrite an existing command.
ln -s "$sim_root/argos-sensor-sim" "$sim_bin_dir/argos-sensor-sim"
printf '%s\n' "Installed $sim_bin_dir/argos-sensor-sim"
