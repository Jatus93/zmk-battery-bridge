/*
 * SPDX-License-Identifier: GPL-3.0-or-later
 *
 * Battery bridge: writes split peripheral battery levels as ASCII lines on a
 * dedicated USB CDC ACM port (devicetree chosen `zmk,battery-bridge-uart`).
 * Output is non-blocking and dropped while no host holds the port open.
 */

#include <string.h>

#include <zephyr/device.h>
#include <zephyr/drivers/uart.h>
#include <zephyr/init.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/sys/ring_buffer.h>

#include <zmk/event_manager.h>
#include <zmk/events/battery_state_changed.h>

#include "zbb_format.h"

LOG_MODULE_REGISTER(zmk_battery_bridge, CONFIG_ZMK_LOG_LEVEL);

/** Size in bytes of the TX ring buffer shared with the UART ISR. */
#define BRIDGE_TX_BUF_SIZE 256

/** The CDC ACM instance dedicated to the bridge. */
static const struct device *const bridge_uart = DEVICE_DT_GET(DT_CHOSEN(zmk_battery_bridge_uart));

RING_BUF_DECLARE(bridge_tx_ring, BRIDGE_TX_BUF_SIZE);

/** Serialises producers writing into bridge_tx_ring. */
static struct k_spinlock bridge_tx_lock;

/** Room for "ZBB1", a " N=100" per slot, and the trailing "\n". */
#define BRIDGE_LINE_MAX (8 + 8 * CONFIG_ZMK_SPLIT_BLE_CENTRAL_PERIPHERALS)

/**
 * Last known state of charge per peripheral slot; 0 means unknown.
 *
 * Written by the event listener and read by the heartbeat; both run on the
 * system workqueue, so no lock is needed.
 */
static uint8_t bridge_levels[CONFIG_ZMK_SPLIT_BLE_CENTRAL_PERIPHERALS];

/** Periodic heartbeat work item. */
static struct k_work_delayable bridge_heartbeat_work;

/**
 * Report whether a host currently holds the bridge port open.
 *
 * @return true if DTR is asserted, false if it is not or cannot be read.
 */
static bool bridge_host_present(void) {
    uint32_t dtr = 0;

    if (uart_line_ctrl_get(bridge_uart, UART_LINE_CTRL_DTR, &dtr) != 0) {
        return false;
    }
    return dtr != 0;
}

/**
 * Queue one complete line for transmission without blocking.
 *
 * The whole line is dropped if no host is connected or the ring buffer
 * lacks room for all of it, so a host never receives a partial line.
 *
 * @param line bytes to send, normally ending in '\n'.
 * @param len number of bytes in @p line.
 * @return 0 if queued, -ENOTCONN without a host, -ENOSPC if the ring is full.
 */
static int bridge_send(const char *line, size_t len) {
    if (!bridge_host_present()) {
        return -ENOTCONN;
    }

    k_spinlock_key_t key = k_spin_lock(&bridge_tx_lock);
    bool fits = ring_buf_space_get(&bridge_tx_ring) >= len;

    if (fits) {
        ring_buf_put(&bridge_tx_ring, (const uint8_t *)line, len);
    }
    k_spin_unlock(&bridge_tx_lock, key);

    if (!fits) {
        return -ENOSPC;
    }
    uart_irq_tx_enable(bridge_uart);
    return 0;
}

/**
 * Move queued bytes into the UART FIFO; disable TX once the ring is empty.
 *
 * @param dev the bridge UART.
 */
static void bridge_fill_fifo(const struct device *dev) {
    uint8_t *data;
    uint32_t claimed = ring_buf_get_claim(&bridge_tx_ring, &data, BRIDGE_TX_BUF_SIZE);

    if (claimed == 0) {
        uart_irq_tx_disable(dev);
        return;
    }

    int sent = uart_fifo_fill(dev, data, claimed);

    ring_buf_get_finish(&bridge_tx_ring, sent > 0 ? sent : 0);
}

/**
 * UART interrupt callback: feed the TX FIFO, discard any received bytes.
 *
 * @param dev the bridge UART.
 * @param user_data unused.
 */
static void bridge_uart_isr(const struct device *dev, void *user_data) {
    ARG_UNUSED(user_data);

    while (uart_irq_update(dev) && uart_irq_is_pending(dev)) {
        if (uart_irq_rx_ready(dev)) {
            uint8_t discard[16];

            (void)uart_fifo_read(dev, discard, sizeof(discard));
        }
        if (uart_irq_tx_ready(dev)) {
            bridge_fill_fifo(dev);
        }
    }
}

/** Format the current levels as one line and queue it for the host. */
static void bridge_report(void) {
    char line[BRIDGE_LINE_MAX];
    int len = zbb_format_line(line, sizeof(line), bridge_levels, ARRAY_SIZE(bridge_levels));

    if (len > 0) {
        (void)bridge_send(line, (size_t)len);
    }
}

/**
 * Heartbeat: send the current report line and reschedule itself.
 *
 * @param work the heartbeat work item.
 */
static void bridge_heartbeat(struct k_work *work) {
    ARG_UNUSED(work);
    bridge_report();
    k_work_reschedule(&bridge_heartbeat_work, K_SECONDS(CONFIG_ZMK_BATTERY_BRIDGE_HEARTBEAT_SECONDS));
}

/**
 * Store a peripheral's new battery level and report it right away.
 *
 * @param eh the event; only zmk_peripheral_battery_state_changed is subscribed.
 * @return ZMK_EV_EVENT_BUBBLE so other listeners still see the event.
 */
static int bridge_battery_listener(const zmk_event_t *eh) {
    const struct zmk_peripheral_battery_state_changed *ev =
        as_zmk_peripheral_battery_state_changed(eh);

    if (ev == NULL || ev->source >= ARRAY_SIZE(bridge_levels)) {
        return ZMK_EV_EVENT_BUBBLE;
    }
    bridge_levels[ev->source] = ev->state_of_charge;
    bridge_report();
    return ZMK_EV_EVENT_BUBBLE;
}

ZMK_LISTENER(zmk_battery_bridge, bridge_battery_listener);
ZMK_SUBSCRIPTION(zmk_battery_bridge, zmk_peripheral_battery_state_changed);

/**
 * Install the UART callback and start the heartbeat.
 *
 * @return 0 on success, -ENODEV if the bridge UART is not ready.
 */
static int bridge_init(void) {
    if (!device_is_ready(bridge_uart)) {
        LOG_ERR("battery bridge UART not ready");
        return -ENODEV;
    }

    uart_irq_callback_user_data_set(bridge_uart, bridge_uart_isr, NULL);
    uart_irq_rx_enable(bridge_uart);
    k_work_init_delayable(&bridge_heartbeat_work, bridge_heartbeat);
    k_work_schedule(&bridge_heartbeat_work, K_SECONDS(CONFIG_ZMK_BATTERY_BRIDGE_HEARTBEAT_SECONDS));
    return 0;
}

SYS_INIT(bridge_init, APPLICATION, CONFIG_APPLICATION_INIT_PRIORITY);
