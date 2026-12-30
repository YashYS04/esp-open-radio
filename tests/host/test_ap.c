/* SPDX-License-Identifier: MIT */
/* Copyright 2026 The esp-open-radio contributors */
/* fw/openwifi/main/ap.c: against frames written out by hand from IEEE 802.11-2020, and with our own station (sta.c) as the other side. */
#undef NDEBUG
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "ap.h"
#include "sta.h"
#include "wpa_crypto_fake.h"

static uint8_t air[STA_FRAME_MAX], eth[STA_FRAME_MAX]; static size_t air_len; static int count;
static struct ap a; static struct sta s; static bool linked; static uint8_t up_eth[STA_FRAME_MAX], down_eth[STA_FRAME_MAX]; static size_t up_len, down_len;
/* the two sides hear each other at once when linked */
void ap_tx(const uint8_t *f, size_t n)
{
    memcpy(air, f, n); air_len = n; count++;
    if (linked) { size_t e = sta_rx(&s, f, n, eth); if (e) { memcpy(down_eth, eth, e); down_len = e; } }
}
void sta_tx(const uint8_t *f, size_t n)
{
    uint8_t copy[STA_FRAME_MAX], e[STA_FRAME_MAX]; memcpy(copy, f, n);
    if (linked) { size_t l = ap_rx(&a, copy, n, 5000, e); if (l) { memcpy(up_eth, e, l); up_len = l; } }
}
void sta_found(const uint8_t *n, size_t l, const uint8_t b[6], int c, const char *k) { (void)n; (void)l; (void)b; (void)c; (void)k; }

#define US 2, 0, 0, 0, 0, 9
#define ST 2, 0, 0, 0, 0, 1
#define ALL 255, 255, 255, 255, 255, 255
#define BODY 0xaa, 0xaa, 3, 0, 0, 0, 8, 0, 'h', 'i'
static const uint8_t us[6] = { US }, st[6] = { ST };
#define RX(...) (count = 0, ap_rx(&a, (const uint8_t[]){ __VA_ARGS__ }, sizeof((const uint8_t[]){ __VA_ARGS__ }), now, eth))
#define SENT(...) (count == 1 && air_len == sizeof((const uint8_t[]){ __VA_ARGS__ }) && !memcmp(air, (const uint8_t[]){ __VA_ARGS__ }, air_len))
#define NET 100, 0, 1, 0, 0, 2, 'a', 'p', 1, 4, 0x82, 0x84, 0x8b, 0x96, 3, 1, 6
#define AUTH(b6, sn) RX(0xb0, 0, 0, 0, US, 2, 0, 0, 0, 0, b6, US, sn, 0, 0, 0, 1, 0, 0, 0)

int main(void)
{
    uint64_t now = 1000;
    ap_init(&a, us, "ap", NULL, 6);
    ap_beacon(&a, 0x0102030405060708);
    assert(SENT(0x80, 0, 0, 0, ALL, US, US, 0, 0, 8, 7, 6, 5, 4, 3, 2, 1, NET, 5, 4, 0, 1, 0, 0));
    RX(0x40, 0, 0, 0, ALL, ST, ALL, 0, 0, 0, 0, 1, 1, 0x82);
    assert(SENT(0x50, 0, 0, 0, ST, US, US, 0x10, 0, 0xe8, 3, 0, 0, 0, 0, 0, 0, NET));             /* any network: answered */
    RX(0x40, 0, 0, 0, ALL, ST, ALL, 0, 0, 0, 2, 'a', 'p'); assert(count == 1);
    RX(0x40, 0, 0, 0, ALL, ST, ALL, 0, 0, 0, 2, 'a', 'q'); assert(!count);                        /* another network */
    RX(0x40, 0, 0, 0, ALL, ST, ALL, 0, 0, 0, 200, 'a'); assert(!count);                           /* element longer than the frame */

    RX(0x08, 1, 0, 0, US, ST, US, 0, 0, BODY);
    assert(SENT(0xc0, 0, 0, 0, ST, US, US, 0x30, 0, 6, 0));                                        /* data from a stranger: deauthenticated */
    RX(0x00, 0, 0, 0, US, ST, US, 0, 0, 1, 0, 10, 0, 0, 2, 'a', 'p', 1, 1, 0x82); assert(count == 1 && air[0] == 0xc0);     /* so is an association */
    RX(0xb0, 0, 0, 0, US, ST, US, 0, 0, 1, 0, 1, 0, 0, 0); assert(count == 1 && air[28] == 13);    /* shared key: not supported */
    RX(0xb0, 0, 0, 0, US, ST, US, 0x10, 0, 0, 0, 3, 0, 0, 0); assert(count == 1 && air[28] == 14);
    a.seq = 0; AUTH(1, 0x20);
    assert(SENT(0xb0, 0, 0, 0, ST, US, US, 0, 0, 0, 0, 2, 0, 0, 0));
    RX(0xb0, 8, 0, 0, US, ST, US, 0x20, 0, 0, 0, 1, 0, 0, 0); assert(count == 1);        /* sent again before it had our answer */
    RX(0x08, 1, 0, 0, US, ST, US, 0, 0, BODY); assert(count == 1 && air[0] == 0xa0 && air[24] == 7);                       /* authenticated only */
    RX(0x00, 0, 0, 0, US, ST, US, 0x30, 0, 1, 0, 10, 0, 0, 2, 'a', 'q', 1, 1, 0x82); assert(!count);
    RX(0x00, 0, 0, 0, US, ST, US, 0x40, 0, 1, 0, 10, 0, 0, 2, 'a', 'p'); assert(count == 1 && air[26] == 18);              /* no rates */
    a.seq = 0; RX(0x00, 0, 0, 0, US, ST, US, 0x50, 0, 1, 0, 10, 0, 0, 2, 'a', 'p', 1, 1, 0x82);
    assert(SENT(0x10, 0, 0, 0, ST, US, US, 0, 0, 1, 0, 0, 0, 1, 0xc0, 1, 4, 0x82, 0x84, 0x8b, 0x96));

    static const uint8_t in[] = { ST, 2, 0, 0, 0, 0, 5, 8, 0, 'h', 'i' }, to[] = { 2, 0, 0, 0, 0, 5, ST, 8, 0, 'h', 'i' };
    assert(RX(0x08, 1, 0, 0, US, ST, 2, 0, 0, 0, 0, 5, 0x60, 0, BODY) == sizeof to && !memcmp(eth, to, sizeof to));
    assert(!RX(0x08, 9, 0, 0, US, ST, 2, 0, 0, 0, 0, 5, 0x60, 0, BODY));                          /* repeated */
    assert(RX(0x88, 1, 0, 0, US, ST, 2, 0, 0, 0, 0, 5, 0x70, 0, 0, 0, BODY) == sizeof to);        /* QoS */
    assert(!RX(0x08, 9, 0, 0, US, ST, 2, 0, 0, 0, 0, 5, 0x60, 0, BODY));                          /* repeated, with another class in between */
    assert(!RX(0x88, 1, 0, 0, US, ST, 2, 0, 0, 0, 0, 5, 0x80, 0, 0x80, 0, BODY));                 /* A-MSDU */
    assert(!RX(0x48, 1, 0, 0, US, ST, 2, 0, 0, 0, 0, 5, 0x90, 0) && !count);                      /* null */
    assert(!RX(0x08, 0x41, 0, 0, US, ST, 2, 0, 0, 0, 0, 5, 0xa0, 0, BODY) && !RX(0x08, 1, 0, 0, US, ST, 2, 0, 0, 0, 0, 5, 0xb0, 0, 0xaa));   /* encrypted; cut short */
    count = 0; a.seq = 0; assert(!ap_send_eth(&a, in, sizeof in));
    assert(SENT(0x08, 2, 0, 0, ST, US, 2, 0, 0, 0, 0, 5, 0, 0, BODY));
    assert(ap_send_eth(&a, to, sizeof to) == -1);                                                  /* a station that is not here */
    static uint8_t big[14 + STA_MTU + 1] = { ALL }; assert(!ap_send_eth(&a, big, 14 + STA_MTU) && ap_send_eth(&a, big, sizeof big) == -1);

    for (int i = 2; i <= AP_STA_MAX; i++) { AUTH(i, 0); assert(count == 1 && air[28] == 0); }
    AUTH(20, 0); assert(count == 1 && air[28] == 17);                                              /* full */
    now += AP_IDLE_US + 1; assert(RX(0x08, 1, 0, 0, US, ST, 2, 0, 0, 0, 0, 5, 0xc0, 0, BODY));
    AUTH(20, 0x10); assert(count == 1 && air[28] == 0 && a.sta[0].joined);                         /* a silent station makes room, a busy one stays */
    RX(0xa0, 0, 0, 0, US, ST, US, 0xd0, 0, 8, 0); assert(!count && ap_send_eth(&a, in, sizeof in) == -1);     /* disassociation */
    RX(0xc0, 0, 0, 0, US, ST, US, 0xe0, 0, 3, 0); assert(!a.sta[0].used);

    /* every cut and every damaged byte of the frames a station sends: the sanitizers are the check */
    static const uint8_t seed[][48] = { { 0x40, 0, 0, 0, ALL, ST, ALL, 0, 0, 0, 2, 'a', 'p', 1, 1, 0x82 }, { 0xb0, 0, 0, 0, US, ST, US, 0, 0, 0, 0, 1, 0, 0, 0 },
        { 0x00, 0, 0, 0, US, ST, US, 0, 0, 1, 0, 10, 0, 0, 2, 'a', 'p', 1, 1, 0x82 }, { 0x20, 0, 0, 0, US, ST, US, 0, 0, 1, 0, 10, 0, US, 0, 2, 'a', 'p', 1, 1, 0x82 }, { 0x88, 1, 0, 0, US, ST, US, 0, 0, 0, 0, BODY } };
    for (size_t i = 0; i < sizeof seed / sizeof *seed; i++) for (size_t n = 0; n <= 48; n++) for (size_t at = 0; at < (n ? n : 1); at++) for (int v = 0; v < 256; v += 15) {
        uint8_t *f = malloc(n + !n); memcpy(f, seed[i], n); if (n) f[at] = v;
        size_t e = ap_rx(&a, f, n, now, eth); assert(e <= sizeof eth); free(f);
    }

    /* our own station: join, data both ways, leave, join again */
    ap_init(&a, us, "ap", NULL, 6); sta_init(&s, st, "ap", NULL); linked = true;
    for (int round = 0; round < 2; round++) {
        for (uint32_t t = 1000; t < 2000 && s.state != STA_UP; t += 10) sta_tick(&s, t);
        assert(s.state == STA_UP && s.aid == 1 && a.sta[0].joined);
        static uint8_t up[14 + STA_MTU] = { US, ST, 8, 0, 1, 2 }, down[14 + STA_MTU] = { ST, US, 8, 0, 3, 4 }, all[60] = { ALL, US, 8, 6 };
        up_len = down_len = 0; assert(!sta_send_eth(&s, up, sizeof up) && up_len == sizeof up && !memcmp(up_eth, up, sizeof up));
        assert(!ap_send_eth(&a, down, sizeof down) && down_len == sizeof down && !memcmp(down_eth, down, sizeof down));
        assert(!ap_send_eth(&a, all, sizeof all) && down_len == sizeof all && !memcmp(down_eth, all, sizeof all));
        a.sta[0].used = a.sta[0].joined = false;                    /* the access point restarts: the next frame gets a deauthentication */
        sta_send_eth(&s, up, 60); assert(s.state == STA_SCAN && s.status == 6);
    }

    /* WPA2 with our own station */
    now = 1; ap_init(&a, us, "ap", "password", 6); sta_init(&s, st, "ap", "password");
    linked = false; ap_beacon(&a, 0); assert(air[34] == 0x11 && !memcmp(air + air_len - 22, WPA_RSNE, 22)); linked = true;
    for (uint32_t t = 1000; t < 2000 && s.state != STA_UP; t += 10) sta_tick(&s, t);
    assert(s.state == STA_UP && ap_ready(&a, 0) && !memcmp(s.wpa.ptk, a.sta[0].wpa.ptk, 48) && !memcmp(s.wpa.gtk, a.group.gtk, 16));
    static uint8_t up[14 + STA_MTU] = { US, ST, 8, 0, 1, 2 }, down[14 + STA_MTU] = { ST, US, 8, 0, 3, 4 }, all[60] = { ALL, US, 8, 6 };
    up_len = down_len = 0; assert(!sta_send_eth(&s, up, sizeof up) && up_len == sizeof up && !memcmp(up_eth, up, sizeof up));
    assert(!ap_send_eth(&a, down, sizeof down) && down_len == sizeof down && !memcmp(down_eth, down, sizeof down) && air[1] == 0x42 && air[27] == 0x20);
    assert(!ap_send_eth(&a, all, sizeof all) && down_len == sizeof all && !memcmp(down_eth, all, sizeof all) && air[1] == 0x42 && air[27] == 0x60);
    assert(!RX(0x08, 1, 0, 0, US, ST, 2, 0, 0, 0, 0, 5, 0xf0, 0xf, BODY));                        /* in the clear: dropped */

    /* a wrong password: message 1 four times, then deauthentication; no data in between */
    sta_init(&s, st, "ap", "passw0rd"); ap_init(&a, us, "ap", "password", 6);
    for (uint32_t t = 1000; t < 1300; t += 10) sta_tick(&s, t);
    assert(s.state == STA_KEYS && a.sta[0].step == 1 && !ap_ready(&a, 0) && ap_send_eth(&a, down, sizeof down) == -1);
    count = 0; ap_tick(&a, 5000 + 999999); assert(!count);
    for (int i = 1; i <= 4; i++) ap_tick(&a, 6000 + i * 1000000ull);
    assert(count == 4 && air[0] == 0xc0 && air[24] == 15 && !a.sta[0].used && s.state == STA_SCAN);
    linked = false;
    AUTH(1, 0); RX(0x00, 0, 0, 0, US, ST, US, 0x10, 0, 0x11, 0, 10, 0, 0, 2, 'a', 'p', 1, 1, 0x82);
    assert(count == 1 && air[26] == 40 && !a.sta[0].joined);                                      /* no RSN element: refused */
    printf("ap: all passed\n");
}
