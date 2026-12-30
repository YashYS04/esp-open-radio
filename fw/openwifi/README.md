# openwifi: our own Wi-Fi station and access point on the ESP32-C6

The station joins an open or WPA2-PSK network, gets an address by DHCP and pings the gateway, without Espressif's Wi-Fi driver. Another build is an access point.
**Only the simulator has run the whole of it (E265, E266).** On a board, the receive and transmit writes alone are proven (E264).

| Part | Whose |
|---|---|
| `radio.c`: receive ring, transmit slot | ours, C6 only |
| `sta.c`, `wpa.c`: join, handshakes, data frames | ours, host-tested in `tests/host/test_sta.c` |
| `ap.c`: access point, open or WPA2 | ours, host-tested in `tests/host/test_ap.c`, against `sta.c` too |
| cryptography, IP | `wpa_supplicant` and lwIP, both open source, from ESP-IDF |
| PHY, channel | **closed**: `libphy`, `libbtbb`, `librftest` through ESP-IDF's public RF-test calls |

## Goalposts: what a pull request is judged by

CI builds the station and the access point and runs them in the simulator against 802.11 requirements ([list](../../docs/chips/esp32c3-wifi-requirements.md), the same on every chip). It reads only what is on the simulated air, so write the code any way you like. This works for pull requests from forks too.

**These rows are open. Make one pass, delete its line in [`docs/simulator.md`](../../docs/simulator.md), and it stays passing from then on.**

| Row | Missing today | Issue |
|---|---|---|
| `RX-3` | a repeated frame is delivered once | #175, good first issue |
| `ACK-4` | a frame that gets no acknowledgement is sent again | #151 |
| `AP-6` | beacon timestamps within about 32 us of the time on air | Espressif's driver on the C6 misses it here too |

Every other row already passes and must keep passing. Run it yourself, with ESP-IDF v5.4.4 activated and `sim` installed and logged in (about 3 minutes):

```sh
tools/openwifi_images.sh build/ow esp32c6
tools/conformance_wifi.py --chip esp32c6 --out build/wifi build/ow/esp32c6 | tee rows.txt
tools/sim_split.py openwifi-esp32c6 rows.txt
```

`build/wifi/dut/<scenario>/air.pcap` opens in Wireshark.

**What a pass does not show.** The simulator acknowledges frames by itself, hears every channel and has no output power, so #151 (does the chip acknowledge), #152 (power, rate, channel) and the first join on a board (#153) still need a C6.

**Packet size.** The simulator build carries 1500-byte packets. A board build still receives at most 920 bytes per frame and offers an MTU of 576, until #159 has measured what the chip accepts.

## List the networks in range

Build with `'-DOPENWIFI_SSID=""'`, or send the console command `j` alone. It prints one line per network and never joins: `NET 52:54:00:12:35:02 channel 1 open "openradio"`. It hears only the channel it was built for (#238).

## Access point

```sh
idf.py -DIDF_TARGET=esp32c6 -DOPENWIFI_AP=1 '-DOPENWIFI_SSID="openradio-ap"' '-DOPENWIFI_PASSWORD="openradio-pass"' build
```

Without a password it is an open network. Its address is 192.168.4.1; a DHCP server gives out the rest, and the console prints `LEASE`.
It takes four stations. It does not hold frames for a station that sleeps, does not pass frames from one station to another, and keeps one group key until it restarts.
**No board has run it.** It depends on acknowledgements (#151).

## On two boards

1. C5: build `fw/wifipeer` with ESP-IDF v6.1.1 (`-DSDKCONFIG_DEFAULTS=sdkconfig.usbjtag` for its USB port), flash it, and send `A` for the open access point `openradio` on channel 6 (`W`: WPA2, password `openradio1`).
2. C6, ESP-IDF v5.4.4: `idf.py -DIDF_TARGET=esp32c6 build flash`; add `'-DOPENWIFI_PASSWORD="openradio1"'` for WPA2.
3. Expected on the C6 console: `STATE ... -> up`, `IP ...`, `PING ... ok 20 lost 0`. Null arm: the console command `j othername` must stay in `scan`.

## In the simulator

Add `-DOPENWIFI_SIM=1 -DOPENWIFI_CHANNEL=1`; the differences this covers are listed in E265.
