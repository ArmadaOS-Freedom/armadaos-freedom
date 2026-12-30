/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef WUJI_GT9976N_THP_H
#define WUJI_GT9976N_THP_H

#include "capture-wire.h"

#define WUJI_TX          28
#define WUJI_RX          44
#define WUJI_NODES       (WUJI_TX * WUJI_RX)
#define WUJI_SLOTS       10
#define WUJI_X_MAX       15999
#define WUJI_Y_MAX       25599
#define WUJI_FRAME_SIZE  3402
#define WUJI_FRAME_ADDR  0x10474U

struct wuji_finger {
	int x, y;
};

struct wuji_track {
	struct wuji_finger step, previous;
	int slot;
	bool isolated;
};

struct wuji_thp {
	struct wuji_track tracks[WUJI_SLOTS];
	int output_slot[WUJI_SLOTS];
	struct wuji_finger motion[2];
	unsigned int history;
	/* Q6 baseline, in the controller's TX-major wire order. */
	int base[WUJI_NODES];
	int signal[WUJI_NODES];
	unsigned short queue[WUJI_NODES];
	u8 seen[WUJI_NODES];
	struct wuji_finger last[WUJI_SLOTS];
	struct wuji_finger last_estimate[WUJI_SLOTS];
	unsigned int warmup, nlast;
	bool ready;
};

bool wuji_thp_profile(const u8 *version, const u8 *info);
/* Negative: invalid frame. Zero: valid, but no touch or still calibrating. */
int wuji_thp_decode(struct wuji_thp *state, const u8 *frame, size_t len,
		    struct wuji_finger out[WUJI_SLOTS]);

#endif
