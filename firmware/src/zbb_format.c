/*
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include "zbb_format.h"

#include <stdarg.h>
#include <stdio.h>

/** Highest valid state of charge in percent. */
#define ZBB_LEVEL_MAX 100

/**
 * Append formatted text at @p pos, tracking overflow.
 *
 * @param buf destination buffer.
 * @param buf_len size of @p buf.
 * @param pos current length; advanced on success, set to -1 on overflow.
 * @param fmt printf-style format, followed by its arguments.
 */
static void zbb_append(char *buf, size_t buf_len, int *pos, const char *fmt, ...) {
    if (*pos < 0) {
        return;
    }
    size_t room = buf_len - (size_t)*pos;
    va_list args;

    va_start(args, fmt);
    int n = vsnprintf(buf + *pos, room, fmt, args);
    va_end(args);

    *pos = (n < 0 || (size_t)n >= room) ? -1 : *pos + n;
}

int zbb_format_line(char *buf, size_t buf_len, const uint8_t *levels, size_t count) {
    int pos = 0;

    if (buf == NULL || buf_len == 0) {
        return -1;
    }
    zbb_append(buf, buf_len, &pos, "ZBB1");
    for (size_t i = 0; i < count; i++) {
        uint8_t level = levels[i] > ZBB_LEVEL_MAX ? ZBB_LEVEL_MAX : levels[i];

        zbb_append(buf, buf_len, &pos, " %u=", (unsigned)i);
        if (level == 0) {
            zbb_append(buf, buf_len, &pos, "?");
        } else {
            zbb_append(buf, buf_len, &pos, "%u", level);
        }
    }
    zbb_append(buf, buf_len, &pos, "\n");
    return pos;
}
