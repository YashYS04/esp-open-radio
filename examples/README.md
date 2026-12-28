# BLE firmware examples

Use an ESP32-C3 or ESP32-S3 devkit with ESP-IDF v5.4.4. The [release page](https://github.com/simantic-dev/esp-open-radio/releases)
has prebuilt NimBLE peripheral images and flashing instructions for both chips.

## Connect a phone

From the repository root in an ESP-IDF shell, build the NimBLE peripheral. Substitute `esp32s3`
for `esp32c3` on an S3. Flashing replaces the firmware on the connected board.

```sh
cd examples/nimble-peripheral
idf.py set-target esp32c3
idf.py build flash monitor
```

1. Scan in nRF Connect or LightBlue and connect to **OPENBLE-NIMBLE**.
2. Read characteristic `6f70656e-626c-6500-0000-000000000002` as text. Expect `hello from the open controller`.
3. Disconnect, reconnect and repeat the read. Keep the serial log for the [phone test sheet](../docs/test-matrix.md#phone-test-sheet).

## Other examples

| Directory | Behaviour |
| --- | --- |
| [blehr](blehr) | Espressif's Heart Rate example with the open controller. On a C3, connect to `blehr_sensor_1.0` and subscribe to Heart Rate Measurement notifications. |
| [trouble-peripheral](trouble-peripheral) | Rust [TrouBLE](https://github.com/embassy-rs/trouble) battery service on the C3. Advertises as `TrouBLE`. Requires stable Rust with the `riscv32imc-unknown-none-elf` target. |
| [nimble-central](nimble-central) | Scans through NimBLE by default. Set [`OPENBLE_CONNECT=1`](nimble-central/CMakeLists.txt) at build time for the connection test against [`S3-PERIPH`](../tools/bench-s3-periph). |
| [advertise](advertise), [scan](scan), [peripheral](peripheral) | Exercise advertising, scanning and peripheral connection events directly without a host stack. |

[Controller diagrams](../docs/visuals/) · [Board results](../docs/status.md)
