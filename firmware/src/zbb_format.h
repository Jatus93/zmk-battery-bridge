/*
 * SPDX-License-Identifier: GPL-3.0-or-later
 *
 * ZBB1 line formatting, kept free of Zephyr headers so it is unit-testable
 * on the host.
 */

#pragma once

#include <stddef.h>
#include <stdint.h>

/**
 * Format one protocol line, e.g. "ZBB1 0=85 1=?\n".
 *
 * A level of 0 means the slot is disconnected or unknown and is written as
 * '?'; levels above 100 are clamped to 100.
 *
 * @param buf destination buffer, NUL-terminated on success.
 * @param buf_len size of @p buf in bytes.
 * @param levels per-slot state of charge; may be NULL when @p count is 0.
 * @param count number of slots in @p levels.
 * @return length written excluding the NUL, or -1 if @p buf_len is too small.
 */
int zbb_format_line(char *buf, size_t buf_len, const uint8_t *levels, size_t count);
