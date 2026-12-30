# Wi-Fi spec test coverage: stock control results

## 2026-12-29, simulator 0.12.1: an access point, and the rows that need a station

`fw/openwifi` has an access point (`ap.c`), and `AP-3`, `AP-4` and `AP-5` have a scenario: the simulator's scripted station joins with WPA2 and later sends three more probe requests. Ours on the C6 passes 31 of 37 rows. One run. Model run, not silicon evidence.

| Row | ours, C6 |
|---|---|
| `AP-1` | gaps 101946 to 103126 us at an interval of 102400 us |
| `AP-3` | 3 answers to 3 requests |
| `AP-4` | status 0, AID 1, beacons go on |
| `AP-5` | MIC verified |
| `AP-6` | fails: 4 of 29 timestamps off. Espressif's driver on the C6: 3 of 31 |

- The station also got an address by DHCP over the encrypted link.
- The control, Espressif's softAP example, is now built for plain WPA2-PSK. As shipped it offers WPA3 and requires protected management frames; the scripted station then uses SAE or PSK-SHA256 keys, which `AP-4` and `AP-5` do not judge.
- The first build crashed when the DHCP server gave out an address, after a correct handshake, and `AP-4` passed all the same. The row now also asks for 2 s of beacons without a restart: the crashing image fails it, the corrected one passes.

## 2026-12-29, simulator 0.12.1: 1500-byte packets and scanning

`fw/openwifi` on the C6 now passes 26 of 37 rows, up from 23: `RX-4`, `SCAN-1` and `SCAN-2` are new, and nothing that passed before fails. One run. Model run, not silicon evidence.

`ACK-4` (send again what was not acknowledged) stays open. With 30 % loss, the simulated C6 showed no difference between a lost and a delivered frame of ours: 6 lost and 9 delivered frames, the words `+0x000` to `+0x3ffc` of the Wi-Fi block read 400 us after each send, and the transmit descriptor. Espressif's driver does send again there, so the chip model reports it in some way that our send does not switch on. The way to it is #151, on a board.

## 2026-12-29, simulator 0.12.1: seven more rows, and our own station

37 rows. The control is Espressif's driver (ESP-IDF v5.4.4) on each chip; "ours" is `fw/openwifi` on the C6. One run each. Model run, not silicon evidence.

| | control C3 | control S3 | control C6 | ours, C6 |
|---|---|---|---|---|
| pass | 31 | 31 | 30 | 23 |
| fails | `ACK-5` | `ACK-5` | `ACK-5`, `AP-6` | `RX-3`, `RX-4`, `ACK-4`, `ACK-5` |
| not reached | 5 | 5 | 5 | 10 |

- `ACK-5` fails on every control: the simulator delivers a scripted frame that is addressed to another station. It judges nothing.
- `AP-6` on the C6 control: 3 of 31 beacon timestamps are off by up to 100 us; the row allows about 32 us. CI does not run this control.
- Do the rows catch a broken station? Four builds of ours, each broken on purpose: wrong direction bits (`DATA-1` and 6 more fail), a packet number that stands still (`CCMP-2`), an open network accepted in place of WPA2 (`SEC-1`), a deauthentication ignored (`ASSOC-3`). Nothing else changed in the last three.
- Can the open rows be reached? A trial build with a sequence number per traffic class and larger buffers passes `RX-3` and `RX-4`; nothing else changed.
- Left out: joining on another channel. Our image is fixed to channel 1 and still "joined" an access point on channel 11, so the simulator does not separate channels for it.
- Of the gaps below, W1, W3 and W5 are closed, and W2 is closed in the simulator but has no rows yet. W4: loss works with the simulator's own access point, not with a scripted one.

## 2026-12-02, simulator 0.11.0

`tools/conformance_wifi.py --chip <chip> <images>` run on the stock ESP-IDF v5.4.4 examples (getting_started/station,
station with an empty passphrase, getting_started/softAP, scan; built by `tools/wifi_reference_images.sh`), the `sim` simulator
0.11.0 (build 2a91e8b2), 2026-12-02. Verdicts come from the Wi-Fi medium's pcap only. A row the stock control fails is
`control-fails`: not judgeable against the open firmware until explained. Model run, not silicon evidence.

| ID | rung | ESP32-C3 | ESP32-S3 | observation (C3; S3 where it differs) |
|---|---|---|---|---|
| TX-1 | R1 | pass | pass | 18 frames |
| TX-2 | R1 | pass | pass | 17 frames to AP |
| RX-1 | R1 | pass | pass | C3: 2916 us; S3: 2603 us |
| ACK-1 | R2 | not-reached | not-reached | not on the medium pcap: no ACK/control frames are logged (sim gap W1) |
| ACK-2 | R2 | not-reached | not-reached | no DUT retransmission on air under medium loss (sim gap W4) |
| ACK-3 | R2 | not-reached | not-reached | no DUT retransmission on air under medium loss (sim gap W4) |
| SCAN-1 | R3 | pass | pass | 11 Probe Requests |
| SCAN-2 | R3 | pass | pass | 11 of 11 |
| SCAN-3 | R3 | not-reached | not-reached | the scripted AP always answers probe requests; no knob to stay silent (sim gap W3) |
| SCAN-4 | R3 | pass | pass | 1 of 1 |
| AUTH-1 | R4 | pass | pass | 1 Authentication frames |
| ASSOC-1 | R4 | pass | pass | 1 requests |
| ASSOC-2 | R4 | pass | pass | no Class 3 frames; AP did not answer |
| ASSOC-3 | R4 | pass | pass | re-associated |
| DATA-1 | R5 | pass | pass | 8 Data frames |
| DATA-2 | R5 | pass | pass | 8 MSDUs |
| DATA-3 | R5 | pass | pass | 6 ARP, 2 UDP |
| DATA-4 | R5 | pass | pass | 10.0.2.15 |
| HS-1 | R6 | pass | pass | key info 0x010a |
| HS-2 | R6 | pass | pass | MIC verified |
| HS-3 | R6 | pass | pass | key info 0x030a, MIC verified |
| HS-4 | R6 | pass | pass | no msg 4, no protected Data |
| CCMP-1 | R6 | pass | pass | 8 protected |
| CCMP-2 | R6 | pass | pass | 8 PNs increasing |
| AP-1 | R7 | pass | pass | C3: BI 102400 us, gaps 101830..102957 us; S3: BI 102400 us, gaps 101908..103016 us |
| AP-2 | R7 | pass | pass | cap 0x0431, ssid b'openradio-ap', ch 01, rsne 0100000fac040100000fac040100000fac08c000 |
| AP-6 | R7 | control-fails | control-fails | C3: 33 of 33 beacons off; Timestamps [0, 0, 0]; S3: 31 of 31 beacons off; Timestamps [0, 0, 0] |
| AP-3 | R7 | not-reached | not-reached | no Python station peer exists (sim gap W2) |
| AP-4 | R7 | not-reached | not-reached | no Python station peer exists (sim gap W2) |
| AP-5 | R7 | not-reached | not-reached | no Python station peer exists (sim gap W2) |

ESP32-C3: 22 pass, 1 control-fails, 7 not-reached of 30.

ESP32-S3: 22 pass, 1 control-fails, 7 not-reached of 30.

## Simulator gaps (rows not-reached or control-fails because of the sim, not the firmware)

- **W1** The Wi-Fi medium pcap carries no control frames (Ack, RTS/CTS); no Ack appears for any unicast frame in
  any run, so SIFS timing (ACK-1) cannot be observed.
- **W2** There is no Python station peer: `Wireless.ScriptedWiFiPeer` is AP-only (attributes `Ssid`, `Passphrase`,
  `Channel`, `Security` open|wpa2|wpa3, `mac`; hooks `on_assoc`, `on_frame`, `on_handshake_done`; ctx `deauth`,
  `beacon_loss`, `wrong_password`, `set_rssi`). The medium's `station:` is in-engine (Rust), which this suite may not
  use as a peer. AP-3/4/5 wait on it.
- **W3** The scripted AP cannot be told to ignore Probe Requests, so passive scanning (SCAN-3) cannot be isolated.
  There is also no raw-frame TX from a Python peer (`ctx` has no send), so no crafted/malformed frame tests.
- **W4** `impairment: {rules: [{kind: loss, probability: 0.2}]}` with `seed: 1` is accepted but produces no MAC
  retransmission: the loss run's pcap has the same frames as the unimpaired run (100 vs 102 records, 0 repeated
  (TA, SN) pairs). Retry behaviour (ACK-2/3) is unobservable.
- **W5** Beacons the ESP32-C3 and ESP32-S3 softAP send carry Timestamp = 0 in every beacon (33 C3, 31 S3; on
  silicon the MAC writes the TSF into the field at transmit). AP-6 is control-fails on both chips for this reason.
- The Wi-Fi peer `ctx` has no `now_us`, and `--frames` does not log Wi-Fi; the pcap (`media[].pcap`) is the only
  timed air log. Its timestamps are microseconds; whether they mark frame start or end is undocumented.

Logs, pcaps and scenarios of this run: `captures/2026-12-02/wifi-tests/` (not in the repo).
