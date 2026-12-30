/* SPDX-License-Identifier: MIT */
/* Copyright 2026 The esp-open-radio contributors */
#pragma once
#include <stddef.h>
#include <stdint.h>
void radio_on(int channel);                               /* clocks, PHY in receive on the channel, receive ring running */
size_t radio_rx(uint8_t *frame, size_t max);              /* one received frame without FCS, or 0 */
#ifdef OPENWIFI_SIM
#define RADIO_MTU 1500
#else
#define RADIO_MTU 576           /* what a board has been shown to receive is one 1024-byte buffer (#159) */
#endif
int radio_tx(const uint8_t *frame, size_t len);           /* 0 when the MAC says sent; not whether anyone acknowledged it */
extern uint32_t radio_rx_count, radio_rx_dropped, radio_tx_count, radio_tx_failed;
