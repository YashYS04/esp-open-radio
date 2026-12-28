# ESP32 Bluetooth LE controller diagrams

[Read the eight-page overview (PDF)](esp-open-radio.pdf) for the v0.1.0 bench results, connection failures and ESP32-C3 flash instructions. The numbered SVG files are the editable pages. See [status](../status.md) for current results.

## ESP32-C3 and S3

![On the C3 and S3, blecore replaces libbtdm_app between NimBLE and the radio. Espressif’s libphy still handles RF calibration.](../assets/stack-comparison.svg)

- [Controller comparison](../assets/stack-comparison.svg) shows where `blecore` replaces `libbtdm_app` and where Espressif still handles RF calibration.
- [Host adapters](../assets/host-adapters.svg) shows how NimBLE and TrouBLE reach the same HCI interface.
- [C3 event engine](../assets/c3-event-engine.svg) shows how firmware schedules the radio through exchange memory.

## ESP32-C5 radio experiment

The C5 answered 200 of 200 events in each of three connections to a Mac. This experiment sent empty replies without running `blecore`. See E220 in the [measurement log](../measured-behaviour.md) and [Table 7-41](../open-phy-register-map.md#7665-connection-event-peripheral) for the register writes.

![The C5 sets the channel, arms a reply, starts receiving 400 microseconds before the expected packet and transmits an empty reply.](../assets/c5-radio-event.svg)

[Register reference for all five chips (PDF)](https://github.com/simantic-dev/esp-open-radio/releases/download/v0.1.0/esp32-radio-register-reference-v0.1.0.pdf) · [Cover image](register-reference-cover.png)

## Citation

Shahriar, A. (2026). esp-open-radio: an open Bluetooth LE controller and radio register reference for ESP chips (Version 0.1.0) [Computer software]. https://github.com/simantic-dev/esp-open-radio
