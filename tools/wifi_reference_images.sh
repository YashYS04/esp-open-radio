#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Copyright 2026 The esp-open-radio contributors
# Build the stock Wi-Fi control images tools/conformance_wifi.py judges itself against: unmodified ESP-IDF v5.4.4
# examples on Espressif's own Wi-Fi stack. Needs ESP-IDF activated; no simulator. The ELFs stay out of the repo
# (Espressif blobs); this script records exactly how each one was made. SSID/passphrase match conformance_wifi.py.
# usage: wifi_reference_images.sh OUTDIR esp32c3|esp32s3|esp32c6  ->  OUTDIR/<target>/<name>/<app>.elf
set -euo pipefail
[ $# -eq 2 ] || { echo "usage: wifi_reference_images.sh OUTDIR esp32c3|esp32s3|esp32c6"; exit 2; }
target="$2"
[ -n "${IDF_PATH:-}" ] || { echo "IDF_PATH is unset -- activate ESP-IDF first"; exit 2; }
mkdir -p "$1/$target"; out="$(cd "$1/$target" && pwd)"
ex="$IDF_PATH/examples/wifi"
build() {  # name app-dir [extra sdkconfig line...]
    local name="$1" app="$2"; shift 2
    local extra="$out/$name.defaults"; printf '%s\n' "$@" > "$extra"
    local defs="$app/sdkconfig.defaults"; [ -f "$defs" ] || defs=""
    ( cd "$app" && python "$IDF_PATH/tools/idf.py" -B "$out/$name" -DSDKCONFIG="$out/$name.sdkconfig" \
        -DSDKCONFIG_DEFAULTS="${defs:+$defs;}$extra" set-target "$target" >/dev/null \
      && python "$IDF_PATH/tools/idf.py" -B "$out/$name" -DSDKCONFIG="$out/$name.sdkconfig" \
        -DSDKCONFIG_DEFAULTS="${defs:+$defs;}$extra" build >/dev/null )
    if [ "$target" = esp32c6 ]; then   # the simulator boots a C6 from flash: one merged image in place of the ELF
        ( cd "$out/$name" && python -m esptool --chip "$target" merge_bin --fill-flash-size 2MB -o "$out/$name.bin" @flash_args >/dev/null )
        rm "$out/$name"/*.elf; find "$out/$name" -maxdepth 1 -name '*.bin' -delete; mv "$out/$name.bin" "$out/$name/$name.bin"
    fi
    echo "$name: $(ls "$out/$name"/*.elf "$out/$name"/*.bin 2>/dev/null | tail -1)"
}
build station      "$ex/getting_started/station" 'CONFIG_ESP_WIFI_SSID="openradio"' 'CONFIG_ESP_WIFI_PASSWORD="openradio-pass"'
build station_open "$ex/getting_started/station" 'CONFIG_ESP_WIFI_SSID="openradio"' 'CONFIG_ESP_WIFI_PASSWORD=""' \
    CONFIG_ESP_WIFI_AUTH_OPEN=y
# WPA2-PSK only. The example offers WPA3 and requires protected management frames; the scripted station then picks key types
# that AP-4 and AP-5 do not judge.
rm -rf "$out/softap-src"; cp -R "$ex/getting_started/softAP" "$out/softap-src"
sed -i.orig 's/\.required = true/.required = false/' "$out/softap-src/main/softap_example_main.c"
! cmp -s "$out/softap-src/main/softap_example_main.c"{,.orig} || { echo "softAP example changed: .required = true not found"; exit 1; }
build softap       "$out/softap-src" 'CONFIG_ESP_WIFI_SSID="openradio-ap"' 'CONFIG_ESP_WIFI_PASSWORD="openradio-pass"' \
    CONFIG_ESP_WIFI_CHANNEL=1 CONFIG_ESP_WIFI_SOFTAP_SAE_SUPPORT=n
build scan         "$ex/scan"
git -C "$IDF_PATH" describe --tags --always > "$out/IDF_VERSION"
