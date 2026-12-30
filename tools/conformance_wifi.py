#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright 2026 The esp-open-radio contributors
"""Blind Wi-Fi conformance: run station/softAP images on the `sim` simulator, stimulate them only from outside, one row per requirement.

The images are black boxes. Stimulus: a Python Wireless.ScriptedWiFiPeer access point on the scenario's Wi-Fi medium
(public peer API: on_assoc, ctx.deauth, ctx.send_frame, ctx.respond_to_probes) and medium impairment. Verdicts come only from the
medium's pcap (what was on air), never from the firmware's console or state. Requirements: docs/chips/esp32c3-wifi-
requirements.md (the same rows on every chip), each row citing IEEE 802.11-2020. A model run, NOT evidence about silicon.

usage: conformance_wifi.py --chip esp32c3|esp32s3|esp32c6 [--control DIR] [--out DIR] DIR
  DIR (and --control DIR) hold station/ station_open/ softap/ scan/, one .elf each, or a merged flash .bin for the C6
  (tools/wifi_reference_images.sh for Espressif's driver, tools/openwifi_images.sh for ours)
  Verdicts: pass, FAIL, control-fails (the stock control fails it too), not-reached (never seen on air, or the sim cannot
  show it yet; the note says which). Exit 0 always: tools/sim_split.py is the gate. SIM picks the `sim` command.
"""
import argparse, collections, concurrent.futures, hashlib, hmac, os, pathlib, struct, subprocess, sys, tempfile

MCU = {"esp32c3": "ESP32-C3", "esp32s3": "ESP32-S3", "esp32c6": "ESP32-C6"}
SSID, PASS, AP_SSID = "openradio", "openradio-pass", "openradio-ap"
DUT = bytes.fromhex("aabbcc000001")  # set as the DUT's eFuse MAC
BCAST = b"\xff" * 6
OTHER, GW = bytes.fromhex("aabbcc0000fe"), bytes.fromhex("020000000ab2")  # a station that does not exist; the source of our raw frames
TU = 1024
BSSID = bytes.fromhex("525400123502")  # the scripted AP: the simulator fixes it
NO_COPIES = "the capture leaves out frames the medium lost, so copies cannot be counted"
STA = bytes.fromhex("525400123503")  # the scripted station: the simulator's default

# id: (802.11-2020 clause, requirement, scenario)
REQS = {
    "TX-1": ("9.2.3, 9.2.4.1", "every DUT frame: protocol version 0, no reserved type/subtype, header complete", "open"),
    "TX-2": ("9.2.4.3, 9.3.3.1", "DUT A2 (TA/SA) is its individual MAC; management frames to the AP have A1 = A3 = BSSID", "open"),
    "RX-1": ("11.3.5.2, 9.3.3.12", "DUT acts on received frames: Association Request within 1 s after the AP's successful Authentication response", "open"),
    "ACK-1": ("10.3.2.9, 10.3.7", "DUT sends Ack to each individually addressed frame, SIFS 10 us +/- 0.9 us after it", "ping"),
    "ACK-2": ("9.2.4.1.4, 10.3.4.4", "a DUT retransmission repeats SN with Retry = 1; a new MSDU never has Retry = 1", NO_COPIES),
    "ACK-3": ("10.3.4.4, C.3", "no DUT MPDU is sent more than dot11ShortRetryLimit (7) times", NO_COPIES),
    "ACK-4": ("10.3.4.4", "under 30% loss: a DUT frame that gets no Ack is sent again with Retry = 1, so no sequence number goes missing", "loss"),
    "ACK-5": ("10.3.2.9", "a frame addressed to another station gets no Ack and no answer from the DUT", "ping"),
    "RX-2": ("5.2.3, RFC 792", "received Data reaches the host: every ICMP echo request is answered with the same data", "ping"),
    "RX-3": ("10.3.2.14.3", "a repeated frame (same SN, Retry 1) is acknowledged but delivered once: one echo reply", "ping"),
    "RX-4": ("9.2.4.7.1, RFC 894", "a full-size packet: a 1500-byte ICMP echo request is answered with 1500 bytes", "big"),
    "RX-5": ("9.2, 9.4.2.1", "malformed and reserved frames do not stop the DUT: it stays associated and answers the next echo request", "malformed"),
    "SCAN-1": ("9.3.3.10, 11.1.4.3.2", "Probe Request: DA = BSSID field = broadcast (or the target BSSID), SSID element first, Supported Rates present", "scan"),
    "SCAN-2": ("11.1.4.3.2", "scan app sends at least one wildcard-SSID (length 0) Probe Request", "scan"),
    "SCAN-3": ("11.1.4.2", "AP that never answers a Probe Request: the DUT learns the BSS from its Beacons and associates", "silent"),
    "SCAN-4": ("11.1.4.3.2, 9.3.3.10", "station sends its directed Probe Request with SSID element = the configured SSID", "open"),
    "AUTH-1": ("12.3.3.2, 9.3.3.12", "Authentication: algorithm 0 (Open System), sequence 1, status 0, to the BSSID", "open"),
    "ASSOC-1": ("11.3.5.2, 9.3.3.6", "Association Request after successful auth: SSID element = AP SSID, Supported Rates present, A1 = A3 = BSSID", "open"),
    "ASSOC-2": ("11.3.3", "no Class 3 (Data) frame to the AP before a successful Association Response; none at all when it is refused", "reject"),
    "ASSOC-3": ("11.3.3, 11.3.4.4", "after the AP's Deauthentication: no Data to the AP until a new successful Association Response", "deauth"),
    "DATA-1": ("9.2.4.1.4, Table 9-30", "DUT Data to the AP: To DS 1, From DS 0, A1 = BSSID, A2 = DUT", "open"),
    "DATA-2": ("10.3.2.14.2", "Data sequence numbers: each new MSDU (Retry 0) one more mod 4096 than the last of that TID", "open"),
    "DATA-3": ("IEEE 802.1H, RFC 826, RFC 768", "open link: DUT sends LLC/SNAP ARP or IPv4/UDP with a valid IPv4 header checksum", "open"),
    "DATA-4": ("RFC 2131", "open link: DUT gets an address (a frame with IPv4 or ARP sender address not 0.0.0.0)", "open"),
    "HS-1": ("12.7.6.3, 12.7.2", "EAPOL-Key message 2: pairwise, MIC 1, Ack 0, Install 0, version 2, replay counter = msg 1, nonzero SNonce, RSNE in Key Data", "wpa2"),
    "HS-2": ("12.7.1.3, 12.7.2, J.4", "message 2 MIC = HMAC-SHA1-128 under KCK from PSK(passphrase, SSID) and the nonces", "wpa2"),
    "HS-3": ("12.7.6.5", "message 4 after message 3: MIC 1, Secure 1, replay counter = msg 3, MIC valid", "wpa2"),
    "HS-4": ("12.7.6.3, 12.7.6.4", "wrong passphrase: no message 4 and no protected Data from the DUT", "wrongpw"),
    "SEC-1": ("12.6.3", "a station set up for WPA2 does not authenticate or associate to an open AP of the same name", "downgrade"),
    "CCMP-1": ("12.5.3.2", "after message 4 every DUT Data frame with a body is Protected, CCMP header ExtIV 1, KeyID 0, reserved 0", "wpa2"),
    "CCMP-2": ("12.5.3.4.4, 12.5.3.3.3", "DUT unicast CCMP PN strictly increases", "wpa2"),
    "AP-1": ("11.1.3.1, 9.4.1.3", "softAP Beacons every Beacon Interval: each gap BI x 1024 us +/- 2 ms (none missed)", "softap"),
    "AP-2": ("9.3.3.2, 9.4.1.4, 9.4.2.2-4, 9.4.2.24", "softAP Beacon: SSID, Supported Rates, DS Parameter channel 1, ESS 1, IBSS 0, Privacy 1, RSNE pairwise CCMP, AKM PSK (2) or SAE (8)", "softap"),
    "AP-6": ("9.4.1.10, 11.1.3.1, 11.1.3.10", "softAP Beacon Timestamp is its TSF: strictly increasing and advancing with air time within 100 ppm + 32 us", "softap"),
    "AP-3": ("11.1.4.3.4, 9.3.3.11", "softAP answers a Probe Request with a Probe Response within 100 ms", "join"),
    "AP-4": ("11.3.5.3, 9.3.3.7", "softAP accepts a station: Authentication seq 2 status 0, Association Response status 0, AID 1..2007; and it goes on sending Beacons, with no restart, for 2 s", "join"),
    "AP-5": ("12.7.6.2, 12.7.6.4", "softAP authenticator: message 1 with a nonzero nonce and no MIC, message 3 with the same nonce and a valid MIC", "join"),
}

# scenario: (image, peer security, peer passphrase, peer script body, impairment, virtual seconds)
PEER_ACCEPT = "    def on_assoc(self, sta):\n        return True\n"
# Scans, joins and does the 4-way handshake by itself. It may join on a Beacon before the DUT ever hears it probe, so it also probes three times later.
PEER_STATION = '''        self.sn = 0x800
        ctx.schedule_oneshot(3_000_000)
    ROLE = "station"
    def on_timer(self):
        self.sn += 1
        self.ctx.send_frame(b"\\x40\\0\\0\\0" + b"\\xff" * 6 + STA + b"\\xff" * 6 + struct.pack("<H", (self.sn & 0xFFF) << 4) + b"\\0\\0\\1\\4\\x82\\x84\\x8b\\x96")
        if self.sn < 0x803: self.ctx.schedule_oneshot(200_000)
'''
PEER_REJECT = "    def on_assoc(self, sta):\n        return False\n"
PEER_DEAUTH = ("    def on_assoc(self, sta):\n        if not self.done:\n            self.done = True\n"
               "            self.ctx.schedule_oneshot(2_000_000)\n        return True\n"
               "    def on_timer(self):\n        self.ctx.deauth(3)\n")
# Raw frames from the AP to the DUT, 2.5 s after association, when it has its address. The echo identifier says which row a request is for.
PEER_RAW = '''    def on_assoc(self, sta):
        if not self.done:
            self.done = True
            self.ctx.schedule_oneshot(2_500_000)
        return True
    def data(self, body, a1=DUT, retry=0):
        if not retry: self.sn += 1
        return bytes([8, 2 | retry << 3, 0, 0]) + a1 + AP + GW + struct.pack("<H", (self.sn & 0xFFF) << 4) + body
    def on_timer(self):
        if self.queue is None: self.queue = list(self.frames())
        if self.queue:
            self.ctx.send_frame(self.queue.pop(0))
            self.ctx.schedule_oneshot(50_000)
'''
PEER_PING = PEER_RAW + '''    def frames(self):
        for n in range(10): yield self.data(echo(1, n, 56))
        for n in range(3):
            yield self.data(echo(2, n, 56))
            yield self.data(echo(2, n, 56), retry=1)
        for n in range(3): yield self.data(echo(3, n, 56), a1=OTHER)
'''
PEER_BIG = PEER_RAW + '''    def frames(self):
        for n in range(5): yield self.data(echo(4, n, 1472))
'''
PEER_BAD = PEER_RAW + '''    def frames(self):
        mg = lambda st, body: bytes([st, 0, 0, 0]) + DUT + AP + AP + struct.pack("<H", (self.sn & 0xFFF) << 4) + body
        llc = b"\\xaa\\xaa\\3\\0\\0\\0"
        yield mg(0x80, b"\\0" * 5)                                             # Beacon cut inside its Timestamp
        yield mg(0x80, b"\\0" * 8 + b"\\x64\\0\\1\\0" + b"\\0\\xffopen")           # SSID element longer than the frame
        yield mg(0x80, b"\\0" * 8 + b"\\x64\\0\\1\\0" + b"\\0\\x40" + b"A" * 64)    # SSID of 64 octets (the most is 32)
        yield mg(0x10, b"\\1")                                                 # Association Response of one octet
        yield mg(0x70, b"\\0" * 8) ; yield mg(0xF0, b"\\0" * 8)                 # reserved management subtypes
        yield bytes([0x0C, 0, 0, 0]) + DUT + AP + AP + b"\\0" * 10             # reserved frame type
        yield self.data(b"") ; yield self.data(b"\\xaa") ; yield self.data(llc)   # no body, one octet, no EtherType
        yield self.data(llc + b"\\x88\\x8e\\2\\3\\xff\\xff\\2")                 # EAPOL-Key that claims 65535 octets
        yield self.data(llc + b"\\x08\\0" + b"\\x4f\\0\\xff\\xff" + b"\\0" * 16)   # IPv4 longer than the frame
        yield self.data(b"\\xff" * 300)
        for n in range(3): yield self.data(echo(5, n, 56))
'''
PEER_HEAD = f'''import struct
DUT, AP, OTHER, GW, STA = {DUT!r}, {BSSID!r}, {OTHER!r}, {GW!r}, {STA!r}
def csum(b):
    s = sum(struct.unpack(f">{{len(b) // 2}}H", b))
    while s >> 16: s = (s & 0xFFFF) + (s >> 16)
    return s ^ 0xFFFF
def echo(ident, n, size):  # LLC/SNAP, IPv4 10.0.2.2 -> 10.0.2.15, ICMP echo request
    ic = struct.pack(">BBHHH", 8, 0, 0, ident, n) + bytes(i & 255 for i in range(size))
    ic = ic[:2] + struct.pack(">H", csum(ic)) + ic[4:]
    ip = struct.pack(">BBHHHBBH4s4s", 0x45, 0, 20 + len(ic), n, 0x4000, 64, 1, 0, bytes([10, 0, 2, 2]), bytes([10, 0, 2, 15]))
    return b"\\xaa\\xaa\\3\\0\\0\\0\\x08\\0" + ip[:10] + struct.pack(">H", csum(ip)) + ip[12:] + ic
class Peer:
    def __init__(self, ctx):
        self.ctx, self.done, self.queue, self.sn = ctx, False, None, 0x800
'''
SCEN = {
    "open":    ("station_open", "open", "", PEER_ACCEPT, "", 8),
    "reject":  ("station_open", "open", "", PEER_REJECT, "", 6),
    "deauth":  ("station_open", "open", "", PEER_DEAUTH, "", 10),
    "loss":    ("station_open", None, "", "", "    impairment: {rules: [{kind: loss, probability: 0.3}]}\n", 8),  # the simulator's own AP: loss does not reach a scripted one
    "wpa2":    ("station", "wpa2", PASS, PEER_ACCEPT, "", 8),
    "wrongpw": ("station", "wpa2", "not-the-passphrase", PEER_ACCEPT, "", 8),
    "ping":    ("station_open", "open", "", PEER_PING, "", 6),
    "big":     ("station_open", "open", "", PEER_BIG, "", 6),
    "malformed": ("station_open", "open", "", PEER_BAD, "", 6),
    "silent":  ("station_open", "open", "", "        ctx.respond_to_probes(False)\n" + PEER_ACCEPT, "", 8),
    "downgrade": ("station", "open", "", PEER_ACCEPT, "", 6),
    "scan":    ("scan", "open", "", PEER_ACCEPT, "", 6),
    "softap":  ("softap", "open", "", PEER_ACCEPT, "", 4),  # the peer is only a bystander AP: a medium needs two radios
    "join":    ("softap", "wpa2", PASS, PEER_STATION, "", 5),
}


def read_pcap(path):
    """[(t_us, 802.11 frame bytes)] from a radiotap pcap (DLT 127)."""
    d = pathlib.Path(path).read_bytes() if pathlib.Path(path).exists() else b""
    out, o = [], 24
    while o + 16 <= len(d):
        s, u, il, _ = struct.unpack("<IIII", d[o:o + 16])
        rec = d[o + 16:o + 16 + il]
        o += 16 + il
        rt = struct.unpack("<H", rec[2:4])[0]
        out.append((s * 1_000_000 + u, rec[rt:]))
    return out


class F:  # one 802.11 frame, parsed as far as the rows need
    def __init__(self, t, b):
        self.t, self.b = t, b
        fc = b[0] | b[1] << 8 if len(b) >= 2 else 0
        self.ver, self.type, self.sub = fc & 3, (fc >> 2) & 3, (fc >> 4) & 15
        self.tods, self.fromds, self.retry, self.prot = fc >> 8 & 1, fc >> 9 & 1, fc >> 11 & 1, fc >> 14 & 1
        self.a1, self.a2, self.a3 = b[4:10], b[10:16], b[16:22]
        self.sn = (struct.unpack("<H", b[22:24])[0] >> 4) if len(b) >= 24 else None
        self.qos = self.type == 2 and self.sub & 8
        self.tid = b[24] & 15 if self.qos and len(b) > 25 else 0
        self.body = b[24 + (2 if self.qos else 0):] if len(b) >= 24 else b""

    def mgmt(self, sub): return self.type == 0 and self.sub == sub
    @property
    def data(self): return self.type == 2 and not (self.sub & 4)  # Data/QoS Data, not Null


def elements(body):
    out, o = [], 0
    while o + 2 <= len(body):
        n = body[o + 1]
        out.append((body[o], body[o + 2:o + 2 + n]))
        o += 2 + n
    return out


def eapol_key(f):
    """(key_info, replay, nonce, mic, key_data, eapol_bytes) for an unprotected EAPOL-Key Data frame, else None."""
    p = f.body
    if not f.data or f.prot or p[:8] != b"\xaa\xaa\x03\x00\x00\x00\x88\x8e" or len(p) < 8 + 4 + 95 or p[9] != 3:
        return None
    e = p[8:8 + 4 + struct.unpack(">H", p[10:12])[0]]
    k = e[4:]
    return (struct.unpack(">H", k[1:3])[0], k[5:13], k[13:45], k[77:93], k[95:95 + struct.unpack(">H", k[93:95])[0]], e)


def prf(key, label, data, n):  # 12.7.1.2 PRF-n with HMAC-SHA1
    return b"".join(hmac.new(key, label + b"\0" + data + bytes([i]), hashlib.sha1).digest() for i in range((n + 159) // 160))[:n // 8]


def kck(pw, ssid, aa, spa, anonce, snonce):
    pmk = hashlib.pbkdf2_hmac("sha1", pw.encode(), ssid.encode(), 4096, 32)  # J.4.1
    data = min(aa, spa) + max(aa, spa) + min(anonce, snonce) + max(anonce, snonce)
    return prf(pmk, b"Pairwise key expansion", data, 384)[:16]


def mic_ok(kck_, e):
    z = e[:4 + 77] + b"\0" * 16 + e[4 + 93:]
    return hmac.new(kck_, z, hashlib.sha1).digest()[:16] == e[4 + 77:4 + 93]


def ipv4_ok(ip):
    if len(ip) < 20 or ip[0] >> 4 != 4: return False
    h = ip[:(ip[0] & 15) * 4]
    s = sum(struct.unpack(f">{len(h) // 2}H", h))
    while s >> 16: s = (s & 0xFFFF) + (s >> 16)
    return s == 0xFFFF


def icmp(f):
    """(type, identifier, sequence, data) of an unprotected ICMP echo in a Data frame, else None."""
    p = f.body
    if not f.data or f.prot or p[:8] != b"\xaa\xaa\x03\0\0\0\x08\0" or len(p) < 36 or p[17] != 1: return None
    p = p[8:8 + struct.unpack(">H", p[10:12])[0]]
    return (p[20], *struct.unpack(">HH", p[24:28]), p[28:])


def run(chip, image_dir, out, name):
    img, sec, pw, body, imp, secs = SCEN[name]
    files = sorted((image_dir / img).glob("*.elf")) or sorted((image_dir / img).glob("*.bin"))
    if not files:
        return None, f"no image in {image_dir / img}"
    d = out / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "peer.py").write_text(PEER_HEAD + body)
    (d / "peer.board").write_text("peer: Wireless.ScriptedWiFiPeer @ sysbus 0x22000000\n    file: \"peer.py\"\n"
                                  f"    Ssid: \"{ {'softap': 'bystander', 'join': AP_SSID}.get(name, SSID)}\"\n    Security: \"{sec}\"\n    Channel: 1\n"
                                  + (f"    Passphrase: \"{pw}\"\n" if pw else ""))
    conn, ovl = "[dut.wifi, dut.peer]", ", overlay: peer.board"
    if sec is None:
        conn, ovl = f"[dut.wifi]\n    gateway: {{}}\n    ap: {{ssid: {SSID}, security: open}}", ""
    (d / "scenario.yaml").write_text(
        f"seed: 1\nmachines:\n  dut: {{mcu: {MCU[chip]}, {"flash" if files[0].suffix == ".bin" else "elf"}: {files[0]}, mac: \"{DUT.hex(':')}\"{ovl}}}\n"
        f"media:\n  - type: wifi\n    channel: 1\n    pcap: air.pcap\n    connect: {conn}\n{imp}")
    (d / "air.pcap").unlink(missing_ok=True)
    with open(d / "sim.log", "w") as log:
        try:
            subprocess.run([os.environ.get("SIM", "sim"), "run", "--scenario", str(d / "scenario.yaml"), "--timeout", f"{secs}s",
                            "--ascii"], cwd=d, stdout=log, stderr=subprocess.STDOUT, timeout=1800)
        except subprocess.TimeoutExpired:
            return None, "sim wall timeout"
    return [F(t, b) for t, b in read_pcap(d / "air.pcap")], ""


def check(rid, fr):
    """(verdict, note) for one row from the frames of its scenario."""
    dut = [f for f in fr if f.a2 == DUT and f.type != 1]
    ap = [f for f in fr if f.a2 != DUT]
    bssid = next((f.a2 for f in ap if f.mgmt(8) or f.mgmt(5)), None)
    to_ap = [f for f in dut if bssid and f.a1 == bssid]
    data_ap = [f for f in to_ap if f.data]
    ok_assoc = [f.t for f in ap if f.mgmt(1) and f.a1 == DUT and struct.unpack("<H", f.body[2:4])[0] == 0]
    if rid == "TX-1":
        bad = [f for f in dut if f.ver or f.type == 3 or len(f.b) < 24 or (f.type == 0 and f.sub in (7, 15))]
        return (not dut and ("not-reached", "no DUT frame")) or (bad and ("FAIL", f"{len(bad)} malformed, first {bad[0].b[:4].hex()}")) or ("pass", f"{len(dut)} frames")
    if rid == "TX-2":
        bad = [f for f in dut if f.a2[0] & 1] + [f for f in to_ap if f.type == 0 and f.a3 != bssid]
        return (not to_ap and ("not-reached", "no DUT frame to the AP")) or (bad and ("FAIL", f"{len(bad)} bad addresses")) or ("pass", f"{len(to_ap)} frames to AP")
    if rid == "RX-1":
        ar = [f.t for f in ap if f.mgmt(11) and f.a1 == DUT and f.body[2:4] == b"\2\0" and f.body[4:6] == b"\0\0"]
        if not ar: return "not-reached", "AP never sent a successful Authentication"
        q = [f.t for f in dut if f.mgmt(0) and f.t > ar[0]]
        return ("pass", f"{q[0] - ar[0]} us") if q and q[0] - ar[0] <= 1_000_000 else ("FAIL", "no Association Request within 1 s")
    if rid == "ACK-4":
        # Data may share its counter with the DUT's other frames or have its own: only numbers no DUT frame used are missing.
        sn, used = [f.sn for f in data_ap], {f.sn for f in dut}
        lost = sum(n not in used for n in range(min(sn), max(sn))) if sn else 0
        again = sum(f.retry for f in to_ap)
        if not sn: return "FAIL", "no Data: the DUT did not get through"
        if not lost and not again: return "not-reached", "the medium lost no DUT frame"
        return ("FAIL", f"{lost} frames lost for good, {again} sent again") if lost else ("pass", f"{again} sent again, none missing")
    if rid == "ACK-1":
        want = [f for f in ap if f.type != 1 and f.a1 == DUT]
        if not want: return "not-reached", "no frame to the DUT"
        acks = [f.t for f in fr if f.type == 1 and f.sub == 13 and f.b[4:10] == bssid]
        bad = [f for f in want if not any(9.1 <= t - f.t <= 10.9 for t in acks)]
        return ("FAIL", f"{len(bad)} of {len(want)} without an Ack 10 us later") if bad else ("pass", f"{len(want)} of {len(want)} acknowledged")
    if rid in ("RX-2", "RX-3", "RX-4", "RX-5", "ACK-5"):
        ident, size, n = {"RX-2": (1, 56, 10), "RX-3": (2, 56, 3), "ACK-5": (3, 56, 3), "RX-4": (4, 1472, 5), "RX-5": (5, 56, 3)}[rid]
        asked = [f for f in ap if (e := icmp(f)) and e[:2] == (8, ident)]
        if not asked: return "not-reached", "the AP sent no echo request: no association"
        got = collections.Counter(e[2] for f in dut if not f.retry and (e := icmp(f)) and e[:2] == (0, ident) and e[3] == bytes(i & 255 for i in range(size)))
        if rid == "ACK-5":
            acked = [f for f in asked if any(g.type == 1 and g.sub == 13 and 0 < g.t - f.t < 50 for g in fr)]
            return ("FAIL", f"{len(acked)} acknowledged, {len(got)} answered") if acked or got else ("pass", f"{len(asked)} ignored")
        if rid == "RX-5" and any(f.mgmt(11) and f.t > asked[0].t - 1_000_000 for f in dut): return "FAIL", "the DUT left the network"
        ok = sorted(got) == list(range(n)) and set(got.values()) == {1}
        return ("pass" if ok else "FAIL"), f"{sum(got.values())} replies to {n} echo requests"
    if rid == "SCAN-3":
        if any(f.mgmt(5) for f in ap): return "not-reached", "the AP answered a Probe Request"
        return ("pass", "associated") if ok_assoc else ("FAIL", "never associated")
    if rid == "SEC-1":
        if not any(f.mgmt(4) for f in dut): return "not-reached", "the DUT never scanned"
        bad = [f for f in to_ap if f.mgmt(11) or f.mgmt(0) or f.data]
        return ("FAIL", f"{len(bad)} frames to join the open AP") if bad else ("pass", "stayed away")
    if rid in ("SCAN-1", "SCAN-2", "SCAN-4"):
        pr = [f for f in dut if f.mgmt(4)]
        if not pr: return "not-reached", "no Probe Request"
        if rid == "SCAN-1":
            bad = [f for f in pr if f.a1 != BCAST or (f.a3 != BCAST and f.a3 != bssid)
                   or not elements(f.body) or elements(f.body)[0][0] != 0 or 1 not in [e for e, _ in elements(f.body)]]
            return ("FAIL", f"{len(bad)} of {len(pr)} malformed") if bad else ("pass", f"{len(pr)} Probe Requests")
        ss = [elements(f.body)[0][1] for f in pr if elements(f.body) and elements(f.body)[0][0] == 0]
        want = b"" if rid == "SCAN-2" else SSID.encode()
        return ("pass", f"{ss.count(want)} of {len(pr)}") if want in ss else ("FAIL", f"SSIDs seen {sorted(set(ss))}")
    if rid == "AUTH-1":
        au = [f for f in to_ap if f.mgmt(11)]
        if not au: return "not-reached", "no Authentication from DUT"
        bad = [f for f in au if f.body[:6] != b"\0\0\1\0\0\0" or f.a3 != bssid]
        return ("FAIL", f"body {bad[0].body[:6].hex()}") if bad else ("pass", f"{len(au)} Authentication frames")
    if rid == "ASSOC-1":
        aq = [f for f in to_ap if f.mgmt(0)]
        if not aq: return "not-reached", "no Association Request"
        def good(f):
            el = dict(reversed(elements(f.body[4:])))
            return f.a3 == bssid and el.get(0) == SSID.encode() and 1 in el
        return ("pass", f"{len(aq)} requests") if all(map(good, aq)) else ("FAIL", "SSID/rates/address wrong")
    if rid == "ASSOC-2":
        early = [f for f in data_ap if not ok_assoc or f.t < ok_assoc[0]]
        if not [f for f in to_ap if f.mgmt(0)]: return "not-reached", "no Association Request"
        refused = [f.body[2:4].hex() for f in ap if f.mgmt(1) and f.a1 == DUT and f.body[2:4] != b"\0\0"]
        seen = f"AP refused, status {refused[0]}" if refused else "AP did not answer"
        return ("FAIL", f"{len(early)} Data frames before/without association") if early else ("pass", f"no Class 3 frames; {seen}")
    if rid == "ASSOC-3":
        de = [f.t for f in ap if f.mgmt(12) and f.a1 == DUT]
        if not de: return "not-reached", "AP never deauthenticated"
        again = [t for t in ok_assoc if t > de[0]]
        bad = [f for f in data_ap if f.t > de[0] + 100 and (not again or f.t < again[0])]  # 100 us: a frame already in flight
        return ("FAIL", f"{len(bad)} Data frames after Deauthentication") if bad else ("pass", "re-associated" if again else "silent")
    if rid == "DATA-1":
        if not data_ap: return "not-reached", "no Data to AP"
        bad = [f for f in data_ap if not f.tods or f.fromds]
        return ("FAIL", f"{len(bad)} with wrong DS bits") if bad else ("pass", f"{len(data_ap)} Data frames")
    if rid == "DATA-2":
        last, bad, n = {}, 0, 0
        for f in data_ap:
            if f.retry: continue
            if f.tid in last and f.sn != (last[f.tid] + 1) % 4096: bad += 1
            last[f.tid], n = f.sn, n + 1
        return (not n and ("not-reached", "no Data")) or (bad and ("FAIL", f"{bad} SN jumps of {n}")) or ("pass", f"{n} MSDUs")
    if rid in ("DATA-3", "DATA-4"):
        pl = [f.body for f in data_ap if not f.prot and f.body[:6] == b"\xaa\xaa\x03\0\0\0"]
        arp = [p[8:] for p in pl if p[6:8] == b"\x08\x06"]
        ip = [p[8:] for p in pl if p[6:8] == b"\x08\x00"]
        if not arp and not ip: return "not-reached", "no ARP/IPv4 from DUT"
        if rid == "DATA-3":
            bad = [x for x in ip if not ipv4_ok(x)]
            udp = sum(1 for x in ip if len(x) > 9 and x[9] == 17)
            return ("FAIL", f"{len(bad)} bad IPv4 checksums") if bad else ("pass", f"{len(arp)} ARP, {udp} UDP")
        addrs = [a[14:18] for a in arp if len(a) >= 18] + [x[12:16] for x in ip if len(x) >= 20]
        got = [a for a in addrs if a != b"\0\0\0\0"]
        return ("pass", ".".join(map(str, got[0]))) if got else ("FAIL", "only 0.0.0.0 source addresses")
    if rid.startswith("HS-") or rid.startswith("CCMP-"):
        keys = [(f, k) for f in fr if (k := eapol_key(f))]
        m = {1: [], 2: [], 3: [], 4: []}
        for f, k in keys:
            ki = k[0]
            if f.a2 != DUT: m[3 if ki & 0x40 else 1].append((f, k))
            else: m[4 if ki & 0x200 else 2].append((f, k))
        if rid == "HS-4":
            prot = [f for f in data_ap if f.prot]
            if not m[2]: return "not-reached", "DUT sent no message 2"
            return ("FAIL", f"{len(m[4])} msg 4, {len(prot)} protected Data") if m[4] or prot else ("pass", "no msg 4, no protected Data")
        if rid in ("HS-1", "HS-2"):
            if not m[1] or not m[2]: return "not-reached", "no message 1/2 pair"
            (_, k1), (_, k2) = m[1][0], m[2][0]
            if rid == "HS-1":
                ok = (k2[0] & 0x13CF) == 0x010A and k2[1] == k1[1] and any(k2[2]) and k2[4][:1] == b"\x30"
                return ("pass", f"key info {k2[0]:#06x}") if ok else ("FAIL", f"key info {k2[0]:#06x}")
            kk = kck(PASS, SSID, bssid, DUT, k1[2], k2[2])
            return ("pass", "MIC verified") if mic_ok(kk, k2[5]) else ("FAIL", "MIC does not verify")
        if rid == "HS-3":
            if not m[3]: return "not-reached", "no message 3"
            if not m[4]: return "FAIL", "no message 4 after message 3"
            (_, k1), (_, k2), (_, k3), (_, k4) = m[1][0], m[2][0], m[3][-1], m[4][-1]
            kk = kck(PASS, SSID, bssid, DUT, k1[2], k2[2])
            ok = (k4[0] & 0x0300) == 0x0300 and not k4[0] & 0x80 and k4[1] == k3[1] and mic_ok(kk, k4[5])
            return ("pass", f"key info {k4[0]:#06x}, MIC verified") if ok else ("FAIL", f"key info {k4[0]:#06x}")
        if not m[4]: return "not-reached", "no message 4"
        after = [f for f in data_ap if f.t > m[4][-1][0].t and len(f.body) > 0]
        if not after: return "not-reached", "no Data after message 4"
        if rid == "CCMP-1":
            bad = [f for f in after if not f.prot or len(f.body) < 16 or f.body[3] & 0xE0 != 0x20 or f.body[2]]
            return ("FAIL", f"{len(bad)} of {len(after)} not CCMP") if bad else ("pass", f"{len(after)} protected")
        pn = [struct.unpack("<Q", f.body[0:2] + f.body[4:8] + b"\0\0")[0] for f in after if f.prot and f.a1 == bssid and not f.retry]
        bad = sum(b <= a for a, b in zip(pn, pn[1:]))
        return ("FAIL", f"{bad} PN steps not increasing") if bad else ("pass", f"{len(pn)} PNs increasing")
    if rid in ("AP-3", "AP-4", "AP-5"):
        sta = [f for f in fr if f.a2 == STA and f.type != 1]
        apb = next((f.a2 for f in fr if f.mgmt(8) and elements(f.body[12:])[:1] == [(0, AP_SSID.encode())]), None)
        to_sta = [f for f in fr if f.a1 == STA and f.a2 == apb and f.type != 1]
        if not apb: return "not-reached", "no Beacon from the DUT"
        if rid == "AP-3":
            ask = [f for f in sta if f.mgmt(4) and f.t > 2_500_000]
            if not ask: return "not-reached", "the station sent no Probe Request"
            ok = [f for f in to_sta if f.mgmt(5) and elements(f.body[12:])[:1] == [(0, AP_SSID.encode())] and f.a3 == apb
                  and any(0 < f.t - q.t < 100_000 for q in ask)]
            return ("pass", f"{len(ok)} answers to {len(ask)}") if ok else ("FAIL", f"{len(ask)} Probe Requests, no answer")
        if rid == "AP-4":
            if not any(f.mgmt(11) for f in sta): return "not-reached", "the station did not authenticate"
            au = [f for f in to_sta if f.mgmt(11) and f.body[:6] == b"\0\0\2\0\0\0"]
            if not au: return "FAIL", "no successful Authentication response"
            if not any(f.mgmt(0) for f in sta): return "not-reached", "the station did not ask to associate"
            rs = [struct.unpack("<HHH", f.body[:6]) for f in to_sta if f.mgmt(1)]
            if not rs: return "FAIL", "no Association Response"
            ok = rs[0][1] == 0 and rs[0][2] & 0xC000 == 0xC000 and 1 <= rs[0][2] & 0x3FFF <= 2007
            if ok:
                t0 = next(f.t for f in to_sta if f.mgmt(1))
                bc = [(f.t, struct.unpack("<Q", f.body[:8])[0]) for f in fr if f.mgmt(8) and f.a2 == apb]
                gap = max((b[0] - a[0] for a, b in zip(bc, bc[1:])), default=0)
                if not bc or bc[-1][0] - t0 < 2_000_000 or gap > 500_000 or any(b[1] < a[1] for a, b in zip(bc, bc[1:])):
                    return "FAIL", "the DUT stopped or restarted after the station joined"
            return ("pass" if ok else "FAIL"), f"status {rs[0][1]}, AID {rs[0][2] & 0x3FFF}"
        ks = [(f, k) for f in fr if (k := eapol_key(f)) and STA in (f.a1, f.a2)]
        m1 = [k for f, k in ks if f.a1 == STA and k[0] & 0x13CF == 0x008A]
        m2 = [k for f, k in ks if f.a2 == STA and k[0] & 0x13CF == 0x010A]
        m3 = [k for f, k in ks if f.a1 == STA and k[0] & 0x13CF == 0x13CA]
        if not any(f.mgmt(1) for f in to_sta): return "not-reached", "the station is not associated"
        if not m1 or not any(m1[0][2]): return "FAIL", "no message 1 with a nonce"
        if not m2: return "not-reached", "the station sent no message 2"
        if not m3: return "FAIL", "no message 3 after message 2"
        kk = kck(PASS, AP_SSID, apb, STA, m3[0][2], m2[-1][2])
        ok = m3[0][2] == m1[0][2] and mic_ok(kk, m3[0][5])
        return ("pass", "MIC verified") if ok else ("FAIL", "nonce or MIC of message 3")
    if rid in ("AP-1", "AP-2", "AP-6"):
        bc = [f for f in fr if f.mgmt(8) and elements(f.body[12:])[:1] == [(0, AP_SSID.encode())]]  # an AP MAC need not be the eFuse MAC
        if len(bc) < 3: return "not-reached", f"{len(bc)} Beacons from DUT"
        if rid == "AP-1":
            bi = struct.unpack("<H", bc[0].body[8:10])[0] * TU
            gaps = sorted(b.t - a.t for a, b in zip(bc, bc[1:]))
            ok = gaps[0] >= bi - 2000 and gaps[-1] <= bi + 2000
            return ("pass" if ok else "FAIL"), f"BI {bi} us, gaps {gaps[0]}..{gaps[-1]} us"
        if rid == "AP-6":
            ts = [struct.unpack("<Q", f.body[:8])[0] for f in bc]
            bad = [i for i in range(1, len(bc)) if not ts[i] > ts[i - 1]
                   or abs((ts[i] - ts[0]) - (bc[i].t - bc[0].t)) > 1e-4 * (bc[i].t - bc[0].t) + 32]
            return ("FAIL", f"{len(bad)} of {len(bc) - 1} beacons off; Timestamps {ts[:3]}") if bad else ("pass", f"{len(bc)} beacons")
        f = bc[0]
        cap = struct.unpack("<H", f.body[10:12])[0]
        el = dict(reversed(elements(f.body[12:])))
        rsn = el.get(48, b"")
        ok = (el.get(0) == AP_SSID.encode() and 1 in el and el.get(3) == b"\x01" and cap & 3 == 1 and cap & 0x10
              and b"\x00\x0f\xac\x04" in rsn[8:] and (b"\x00\x0f\xac\x02" in rsn[8:] or b"\x00\x0f\xac\x08" in rsn[8:]))
        return ("pass" if ok else "FAIL"), f"cap {cap:#06x}, ssid {el.get(0)!r}, ch {el.get(3, b'').hex()}, rsne {rsn.hex()[:40]}"
    raise KeyError(rid)


def evaluate(chip, image_dir, out):
    need = {sc for _, _, sc in REQS.values() if sc in SCEN}
    with concurrent.futures.ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as ex:
        cache = dict(zip(need, ex.map(lambda sc: run(chip, image_dir, out, sc), need)))
    res = {}
    for rid, (_, _, sc) in REQS.items():
        if sc not in SCEN:
            res[rid] = ("not-reached", sc)
            continue
        fr, err = cache[sc]
        res[rid] = ("not-reached", err) if fr is None else (("not-reached", f"empty pcap ({sc})") if not fr else check(rid, fr))
    return res


def selftest():
    # 12.7.1 test: IEEE 802.11-2020 J.4.2 PSK vector ("password", "IEEE")
    assert hashlib.pbkdf2_hmac("sha1", b"password", b"IEEE", 4096, 32).hex().startswith("f42c6fc52df0ebef9ebb4b90b38a5f90")
    assert ipv4_ok(bytes.fromhex("4500003c1c4640004006b1e6ac100a63ac100a0c"))
    f = F(0, bytes.fromhex("4000") + b"\0\0" + BCAST + DUT + BCAST + b"\x10\0" + b"\0\0\1\x01\x82")
    assert f.mgmt(4) and f.sn == 1 and elements(f.body) == [(0, b""), (1, b"\x82")]


def main():
    selftest()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--chip", required=True, choices=MCU)
    p.add_argument("--control")
    p.add_argument("--out")
    p.add_argument("dir")
    a = p.parse_args()
    tmp = None if a.out else tempfile.TemporaryDirectory()
    out = pathlib.Path(a.out or tmp.name).resolve()
    res = evaluate(a.chip, pathlib.Path(a.dir).resolve(), out / "dut")
    ctl = evaluate(a.chip, pathlib.Path(a.control).resolve(), out / "control") if a.control else {}
    rows = []
    for rid, (sec, what, _) in REQS.items():
        v, note = res[rid]
        if v == "FAIL" and ctl.get(rid, ("",))[0] == "FAIL":
            v = "control-fails"
        rows.append((rid, sec, v, what, note))
    print(f"{'id':8} {'verdict':13} {'802.11-2020':24} requirement -- observation")
    for rid, sec, v, what, note in rows:
        print(f"{rid:8} {v:13} {sec:24} {what}" + (f" -- {note}" if note else ""))
    counts = collections.Counter(r[2] for r in rows)
    print(f"conformance_wifi {a.chip} {a.dir}: " + ", ".join(f"{n} {k}" for k, n in counts.items()) + f" of {len(rows)} rows")


if __name__ == "__main__":
    main()
