/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef WUJI_DIAGNOSTIC_DISPLAY_H
#define WUJI_DIAGNOSTIC_DISPLAY_H

#include <stddef.h>

/* Draw frame 1 or 2 on simpledrm, and describe the result in status. */
int wuji_display_frame(unsigned frame, char *status, size_t status_size);

#endif
