/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef WUJI_STOCK_REPORT_H
#define WUJI_STOCK_REPORT_H
#include <linux/types.h>

/* Full controller-oriented snapshot, not an evdev event stream. */
struct wuji_stock_report {
	__u32 sequence;
	__u32 active;
	struct {
		__u16 x, y;
	} pos[WUJI_SLOTS];
};

static inline bool wuji_stock_valid(const struct wuji_stock_report *r)
{
	unsigned int i;

	if (!r->sequence || (r->active >> WUJI_SLOTS))
		return false;
	for (i = 0; i < WUJI_SLOTS; i++) {
		if (r->active & (1U << i)) {
			if (r->pos[i].x > WUJI_X_MAX || r->pos[i].y > WUJI_Y_MAX)
				return false;
		} else if (r->pos[i].x || r->pos[i].y) {
			return false;
		}
	}
	return true;
}
#endif
