# ESP32-C3 Wi-Fi station + basic softAP: requirements

Requirement IDs for an open Wi-Fi MAC/stack on the ESP32-C3 (2.4 GHz, 802.11b/g/n, 20 MHz, channel 1 in every test).
Every row is taken from IEEE Std 802.11-2020 (clause cited) or, for R5 payloads, the IETF/IEEE document named. Nothing
here is derived from any firmware: the rows say what must be on air, not how a stack gets there. Pass/fail rules:
[esp32c3-wifi-success-criteria.md](esp32c3-wifi-success-criteria.md). Runner: `tools/conformance_wifi.py --chip esp32c3`.
Results: [../test-coverage-wifi.md](../test-coverage-wifi.md).

The ESP32-C3 rows are identical to the ESP32-S3 rows: both chips carry the same
802.11b/g/n 1x1 2.4 GHz radio class, so the standard asks the same of both. Chip-specific rows will be added only
when the standard or Espressif's datasheet gives the two chips different obligations.

## R1 raw TX/RX of frames

| ID | 802.11-2020 | requirement | scenario |
|---|---|---|---|
| TX-1 | 9.2.3, 9.2.4.1 | every DUT frame: protocol version 0, no reserved type/subtype, header complete | open |
| TX-2 | 9.2.4.3, 9.3.3.1 | DUT A2 (TA/SA) is its individual MAC; management frames to the AP have A1 = A3 = BSSID | open |
| RX-1 | 11.3.5.2, 9.3.3.12 | DUT acts on received frames: Association Request within 1 s after the AP's successful Authentication response | open |

## R2 ACK timing (SIFS) and retries

| ID | 802.11-2020 | requirement | scenario |
|---|---|---|---|
| ACK-1 | 10.3.2.9, 10.3.7 | DUT sends Ack to each individually addressed frame, SIFS 10 us +/- 0.9 us after it | ping |
| ACK-2 | 9.2.4.1.4, 10.3.4.4 | a DUT retransmission repeats SN with Retry = 1; a new MSDU never has Retry = 1 | none yet: the capture leaves out frames the medium lost |
| ACK-3 | 10.3.4.4, C.3 | no DUT MPDU is sent more than dot11ShortRetryLimit (7) times | none yet: as ACK-2 |
| ACK-4 | 10.3.4.4 | under 30% loss: a DUT frame that gets no Ack is sent again with Retry = 1, so no sequence number goes missing | loss |
| ACK-5 | 10.3.2.9 | a frame addressed to another station gets no Ack and no answer from the DUT | ping |

## R2b receiving

| ID | 802.11-2020 | requirement | scenario |
|---|---|---|---|
| RX-2 | 5.2.3, RFC 792 | received Data reaches the host: every ICMP echo request is answered with the same data | ping |
| RX-3 | 10.3.2.14.3 | a repeated frame (same SN, Retry 1) is acknowledged but delivered once: one echo reply | ping |
| RX-4 | 9.2.4.7.1, RFC 894 | a full-size packet: a 1500-byte ICMP echo request is answered with 1500 bytes | big |
| RX-5 | 9.2, 9.4.2.1 | malformed and reserved frames do not stop the DUT: it stays associated and answers the next echo request | malformed |

## R3 beacon RX, passive and active scan

| ID | 802.11-2020 | requirement | scenario |
|---|---|---|---|
| SCAN-1 | 9.3.3.10, 11.1.4.3.2 | Probe Request: DA = BSSID field = broadcast (or the target BSSID), SSID element first, Supported Rates present | scan |
| SCAN-2 | 11.1.4.3.2 | scan app sends at least one wildcard-SSID (length 0) Probe Request | scan |
| SCAN-3 | 11.1.4.2 | AP that never answers a Probe Request: the DUT learns the BSS from its Beacons and associates | silent |
| SCAN-4 | 11.1.4.3.2, 9.3.3.10 | station sends its directed Probe Request with SSID element = the configured SSID | open |

## R4 Open System authentication and association to an open AP

| ID | 802.11-2020 | requirement | scenario |
|---|---|---|---|
| AUTH-1 | 12.3.3.2, 9.3.3.12 | Authentication: algorithm 0 (Open System), sequence 1, status 0, to the BSSID | open |
| ASSOC-1 | 11.3.5.2, 9.3.3.6 | Association Request after successful auth: SSID element = AP SSID, Supported Rates present, A1 = A3 = BSSID | open |
| ASSOC-2 | 11.3.3 | no Class 3 (Data) frame to the AP before a successful Association Response; none at all when it is refused | reject |
| ASSOC-3 | 11.3.3, 11.3.4.4 | after the AP's Deauthentication: no Data to the AP until a new successful Association Response | deauth |

## R5 data frames, ARP/UDP

| ID | 802.11-2020 | requirement | scenario |
|---|---|---|---|
| DATA-1 | 9.2.4.1.4, Table 9-30 | DUT Data to the AP: To DS 1, From DS 0, A1 = BSSID, A2 = DUT | open |
| DATA-2 | 10.3.2.14.2 | Data sequence numbers: each new MSDU (Retry 0) one more mod 4096 than the last of that TID | open |
| DATA-3 | IEEE 802.1H, RFC 826, RFC 768 | open link: DUT sends LLC/SNAP ARP or IPv4/UDP with a valid IPv4 header checksum | open |
| DATA-4 | RFC 2131 | open link: DUT gets an address (a frame with IPv4 or ARP sender address not 0.0.0.0) | open |

## R6 WPA2-PSK 4-way handshake and CCMP

| ID | 802.11-2020 | requirement | scenario |
|---|---|---|---|
| HS-1 | 12.7.6.3, 12.7.2 | EAPOL-Key message 2: pairwise, MIC 1, Ack 0, Install 0, version 2, replay counter = msg 1, nonzero SNonce, RSNE in Key Data | wpa2 |
| HS-2 | 12.7.1.3, 12.7.2, J.4 | message 2 MIC = HMAC-SHA1-128 under KCK from PSK(passphrase, SSID) and the nonces | wpa2 |
| HS-3 | 12.7.6.5 | message 4 after message 3: MIC 1, Secure 1, replay counter = msg 3, MIC valid | wpa2 |
| HS-4 | 12.7.6.3, 12.7.6.4 | wrong passphrase: no message 4 and no protected Data from the DUT | wrongpw |
| SEC-1 | 12.6.3 | a station set up for WPA2 does not authenticate or associate to an open AP of the same name | downgrade |
| CCMP-1 | 12.5.3.2 | after message 4 every DUT Data frame with a body is Protected, CCMP header ExtIV 1, KeyID 0, reserved 0 | wpa2 |
| CCMP-2 | 12.5.3.4.4, 12.5.3.3.3 | DUT unicast CCMP PN strictly increases | wpa2 |

## R7 softAP beaconing and accepting a station

| ID | 802.11-2020 | requirement | scenario |
|---|---|---|---|
| AP-1 | 11.1.3.1, 9.4.1.3 | softAP Beacons every Beacon Interval: each gap BI x 1024 us +/- 2 ms (none missed) | softap |
| AP-2 | 9.3.3.2, 9.4.1.4, 9.4.2.2-4, 9.4.2.24 | softAP Beacon: SSID, Supported Rates, DS Parameter channel 1, ESS 1, IBSS 0, Privacy 1, RSNE pairwise CCMP, AKM PSK (2) or SAE (8) | softap |
| AP-6 | 9.4.1.10, 11.1.3.1, 11.1.3.10 | softAP Beacon Timestamp is its TSF: strictly increasing and advancing with air time within 100 ppm + 32 us | softap |
| AP-3 | 11.1.4.3.4, 9.3.3.11 | softAP answers a Probe Request with a Probe Response within 100 ms | scripted station (`join`) |
| AP-4 | 11.3.5.3, 9.3.3.7 | softAP accepts a station: Authentication seq 2 status 0, Association Response status 0, AID 1..2007; and it goes on sending Beacons, with no restart, for 2 s | scripted station (`join`) |
| AP-5 | 12.7.6.2, 12.7.6.4 | softAP authenticator: message 1 with a nonzero nonce and no MIC, message 3 with the same nonce and a valid MIC | scripted station (`join`) |

Total: 37 requirement IDs.
