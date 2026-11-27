#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Build and run the host-side firmware unit tests with gcc.
set -eu
cd "$(dirname "$0")"
out="$(mktemp -d)"
trap 'rm -rf "$out"' EXIT
gcc -Wall -Wextra -Werror -I../src ../src/zbb_format.c test_zbb_format.c -o "$out/zbb_test"
"$out/zbb_test"
