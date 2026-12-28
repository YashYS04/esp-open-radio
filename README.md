# esp-open-radio

An open Bluetooth LE controller for the **ESP32-C3 and ESP32-S3**. The
[radio register reference](docs/open-phy-register-map.md) also covers the **ESP32-C5, C6 and S31**.

[`blecore`](components/blecore) replaces Espressif's `libbtdm_app` controller. It schedules radio events,
selects channels and handles retransmissions and encryption. The host talks to it over HCI through
the [NimBLE adapter](components/blecore_nimble) in C or the [TrouBLE adapter](components/blecore_bthci)
in Rust. RF calibration and baseband setup still use Espressif's `libphy` and `libbtbb`.

[Where to make changes](#where-to-make-changes) · [Build and test](#build-and-test) · [Contributing](CONTRIBUTING.md) · [Architecture](docs/architecture.md) · [Measurement log](docs/measured-behaviour.md)

## What works on each chip

The controller supports one connection on the LE 1M PHY. **Yes** marks a result measured with
`blecore` on a board. **Experiment** marks a result from separate firmware driving the radio directly.
**No** means we have no working result for that combination.

| Feature | ESP32-C3 | ESP32-S3 | ESP32-C5 | ESP32-C6 | ESP32-S31 |
|---|---|---|---|---|---|
| Radio registers | [C3 map](docs/open-phy-register-map.md#4-esp32-c3) | [S3 map](docs/open-phy-register-map.md#5-esp32-s3) | [C5 map](docs/open-phy-register-map.md#7-esp32-c5) | [C6 map](docs/open-phy-register-map.md#6-esp32-c6) | [S31 map](docs/open-phy-register-map.md#8-esp32-s31) |
| Advertising | **yes** | **yes** | experiment | [experiment](experiments/c6adv) | [experiment](experiments/s31conn) |
| Answers scan requests | **yes** | **yes** | experiment | not run | experiment |
| Holds a connection | **yes** | **yes**, [30 min idle](docs/reference/e222-s3-mac-30min.txt) | [experiment](docs/reference/e220-c5-probes.txt), 200 events per run | no | [experiment](docs/reference/e235-s31-connection.txt), 5 min |
| NimBLE host, GATT reads | **yes** | **yes** | no | no | no |
| Pairing and encryption | **yes** | **yes** | no | no | no |
| iPhone connect and read | **yes**, 6/6 on a test build | connects and reads | no | no | no |
| Mac connect and read | **yes**, 10/10 | **yes**, 23/23 | radio only | no | experimental GATT |
| Central role, one link | **yes**, 56/56 | link layer only | no | no | no |

The C3 and S3 share a Bluetooth event engine. The C5, C6 and S31 use a different core
(`libble_app` in ESP-IDF) and need a new radio driver. The C5 is the first target.
See the [chip comparison](docs/chips.md), [test matrix](docs/test-matrix.md) and [milestones](https://github.com/simantic-dev/esp-open-radio/milestones).

### Known issues

- Connections using channel selection algorithm 1 (CSA #1) usually get no response [#142](https://github.com/simantic-dev/esp-open-radio/issues/142).
- At a 30 ms interval the S3 failed to connect on the first attempt in 2 of 47 short runs [#94](https://github.com/simantic-dev/esp-open-radio/issues/94).
- An interval update from 500 ms to 10 ms can drop the link [#96](https://github.com/simantic-dev/esp-open-radio/issues/96).
- The C3 hung on 3 of 28 warm resets [#99](https://github.com/simantic-dev/esp-open-radio/issues/99).
- With `blecore` on both ends, about 3 in 15 links failed [#21](https://github.com/simantic-dev/esp-open-radio/issues/21).

[Detailed status](docs/status.md) covers the remaining failures, including [sequence number reuse](https://github.com/simantic-dev/esp-open-radio/issues/95)
and an unexplained encryption failure in E143. Android remains untested. LE 2M, LE Coded,
extended advertising, multiple links and sleep between events are [not implemented](docs/status.md#not-implemented).

## Where to make changes

| Area | Source |
| --- | --- |
| Host commands and events | [HCI interface](components/blecore/include/blecore_hci.h), [command handling](components/blecore/hci.c) |
| Radio scheduling | [Controller task](components/blecore/ctrl.c), [timebase](components/blecore/timebase.c) |
| Advertising and scanning | [adv.c](components/blecore/adv.c), [scan.c](components/blecore/scan.c) |
| Connection events | [Peripheral](components/blecore/conn.c), [central](components/blecore/master.c), [encryption](components/blecore/crypto.c) |
| Hardware setup | [Clocks and power](components/blecore/bringup.c), [core setup](components/blecore/core.c), [registers](components/blecore/blecore_regs.h), [exchange memory](components/blecore/em.c) |

For a new register or sequence, start with the [register reference](docs/open-phy-register-map.md)
and check the experiment cited there. The [C5, C6 and S31 notes](docs/provenance-gen2.md) link
individual findings to the tools and raw measurements behind them. See also the [architecture diagrams](docs/visuals/).

## Build and test

Run the [host tests](tests/host) from the repository root with Bash, a C compiler and Python 3.
These tests need no board or ESP-IDF installation.

```sh
tests/host/run.sh
```

To build the NimBLE peripheral with **ESP-IDF v5.4.4** and check that no vendor controller code
was linked, run the following from the repository root. Use `esp32s3` for an S3.

```sh
cd examples/nimble-peripheral
idf.py set-target esp32c3
idf.py build
../../tools/verify_no_bt_link.sh build/nimble-peripheral.map
```

See [examples](examples/README.md) for flashing instructions and expected results.
[Releases](https://github.com/simantic-dev/esp-open-radio/releases) include firmware images and the
register reference PDF. [`tools/datasheet.sh`](tools/datasheet.sh) builds the PDF from source.

## Contributing

Read [CONTRIBUTING.md](CONTRIBUTING.md) before changing the controller. We use the Bluetooth
specification, public documentation and measurements on our boards, including traces of register
accesses by Espressif's controller. Do not copy vendor controller code, binaries or disassembly into
the project or use simulator model source to infer register behaviour.

- **Fix a bug.** Pick a [good first issue](https://github.com/simantic-dev/esp-open-radio/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22)
  or [open bug](https://github.com/simantic-dev/esp-open-radio/issues?q=is%3Aissue+is%3Aopen+label%3Abug).
  Comment before starting and add a regression test. For a fix listed in `KNOWN` in
  [`sim_faults.py`](tools/sim_faults.py), remove that entry in the same PR.
- **Test a second board or phone.** Follow the [phone test sheet](docs/test-matrix.md#phone-test-sheet)
  and file a [hardware test report](https://github.com/simantic-dev/esp-open-radio/issues/new?template=hardware-test-report.md).
  Include the board revision, firmware commit, peer and pass/fail counts.
- **Document hardware behaviour.** Use the [measurement firmware](fw/README.md) or a focused
  [experiment](experiments/README.md). Record the setup, control run, observations and inferences
  separately in the [measurement log](docs/measured-behaviour.md). Attach captures or RF measurements
  to a [measurement report](https://github.com/simantic-dev/esp-open-radio/issues/new?template=measurement-report.md).

[Simulator CI](docs/simulator.md) checks for regressions under packet loss, corruption and clock drift.
Claims about silicon require a board result. See [small tasks](docs/good-first-issues.md) and
[help wanted](https://github.com/simantic-dev/esp-open-radio/issues?q=is%3Aissue+is%3Aopen+label%3A%22help+wanted%22) for other ways to contribute.

## Scope

We're focused on the BLE link layer for the five chips above. We have no current plans for
Bluetooth Classic, LE Audio, direction finding, channel sounding or replacing `libphy`. Wi-Fi
shares some radio hardware, but a Wi-Fi driver and coexistence are outside the current scope.
See [chip coverage](docs/chips.md) for other models, including the original ESP32.

## Author and citation

Designed, measured and written by **Ahnaf Shahriar** ([@ShahriarAhnaf](https://github.com/ShahriarAhnaf)), co-founder at [Simantic](https://simantic.com).

Shahriar, A. (2026). esp-open-radio: an open Bluetooth LE controller and radio register reference for ESP chips (Version 0.1.0) [Computer software]. https://github.com/simantic-dev/esp-open-radio

[Citation metadata](CITATION.cff) · [MIT license](LICENSE). Espressif's [Heart Rate example](examples/blehr) retains its Apache-2.0 license.
