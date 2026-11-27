/*
 * SPDX-License-Identifier: GPL-3.0-or-later
 *
 * Host-side unit tests for zbb_format_line (plain C, no Zephyr).
 */

#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "zbb_format.h"

/**
 * Format @p levels into a fresh buffer and check the result.
 *
 * @param levels slot levels to format.
 * @param count number of entries in @p levels.
 * @param expected the exact line expected.
 */
static void check(const uint8_t *levels, size_t count, const char *expected) {
    char buf[64];
    int len = zbb_format_line(buf, sizeof(buf), levels, count);

    assert(strcmp(buf, expected) == 0);
    assert(len == (int)strlen(expected));
}

/** Two known levels. */
static void test_two_levels(void) {
    const uint8_t levels[] = {85, 72};
    char buf[64];

    assert(zbb_format_line(buf, sizeof(buf), levels, 2) == 15);
    assert(strcmp(buf, "ZBB1 0=85 1=72\n") == 0);
}

/** Level 0 means disconnected and is reported as '?'. */
static void test_zero_is_unknown(void) {
    const uint8_t levels[] = {0, 72};

    check(levels, 2, "ZBB1 0=? 1=72\n");
}

/** Bounds: 100 and 1 pass through, above 100 clamps to 100. */
static void test_bounds_and_clamp(void) {
    const uint8_t full[] = {100, 1};
    const uint8_t over[] = {150};

    check(full, 2, "ZBB1 0=100 1=1\n");
    check(over, 1, "ZBB1 0=100\n");
}

/** No slots yields just the version tag. */
static void test_no_slots(void) {
    check(NULL, 0, "ZBB1\n");
}

/** A too-small buffer returns -1 and writes nothing past its end. */
static void test_buffer_too_small(void) {
    const uint8_t levels[] = {85, 72};
    char buf[16];

    memset(buf, 'X', sizeof(buf));
    assert(zbb_format_line(buf, 8, levels, 2) == -1);
    for (size_t i = 8; i < sizeof(buf); i++) {
        assert(buf[i] == 'X');
    }
}

/** Run every test; any failure aborts via assert. */
int main(void) {
    test_two_levels();
    test_zero_is_unknown();
    test_bounds_and_clamp();
    test_no_slots();
    test_buffer_too_small();
    puts("zbb_format: all tests passed");
    return 0;
}
