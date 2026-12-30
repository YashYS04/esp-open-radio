#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Copyright 2026 The esp-open-radio contributors
# Build our own Wi-Fi station (fw/openwifi) for tools/conformance_wifi.py: station_open/, station/ (WPA2), scan/ (only
# lists the networks) and softap/ (a WPA2 access point), each a merged flash image. Needs ESP-IDF v5.4.4 activated; no simulator. The network names match conformance_wifi.py.
# usage: openwifi_images.sh OUTDIR esp32c6  ->  OUTDIR/<target>/<name>/openwifi.bin
set -euo pipefail
[ $# -eq 2 ] || { echo "usage: openwifi_images.sh OUTDIR esp32c6"; exit 2; }
[ -n "${IDF_PATH:-}" ] || { echo "IDF_PATH is unset -- activate ESP-IDF first"; exit 2; }
target="$2"; mkdir -p "$1/$target"; out="$(cd "$1/$target" && pwd)"
app="$(cd "$(dirname "$0")/../fw/openwifi" && pwd)"
build() {  # name [extra -D...]
    local name="$1"; shift
    python "$IDF_PATH/tools/idf.py" -C "$app" -B "$out/build-$name" -DSDKCONFIG="$out/$name.sdkconfig" -DIDF_TARGET="$target" \
        -DOPENWIFI_SIM=1 -DOPENWIFI_CHANNEL=1 "$@" build > "$out/$name.log" 2>&1 || { tail -40 "$out/$name.log"; exit 1; }
    mkdir -p "$out/$name"
    ( cd "$out/build-$name" && python -m esptool --chip "$target" merge_bin --fill-flash-size 2MB -o "$out/$name/openwifi.bin" @flash_args > /dev/null )
    echo "$name: $out/$name/openwifi.bin"
}
build station_open
build scan '-DOPENWIFI_SSID=""'
build softap -DOPENWIFI_AP=1 '-DOPENWIFI_SSID="openradio-ap"' '-DOPENWIFI_PASSWORD="openradio-pass"'
build station '-DOPENWIFI_PASSWORD="openradio-pass"'
