/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef WUJI_TOUCH_TYPE_B_H
#define WUJI_TOUCH_TYPE_B_H
#include <linux/input.h>
#include <stdbool.h>
#include <stddef.h>

#define WUJI_MT_SLOTS 10
#define WUJI_MT_MAX_EVENTS (2 + 4 * WUJI_MT_SLOTS)
#define WUJI_MT_X_MAX 15999U
#define WUJI_MT_Y_MAX 25599U
#define WUJI_MT_ID_MAX 65535U

struct wuji_slots {
	int id[WUJI_MT_SLOTS];
	unsigned int next;
};

struct wuji_point {
	bool active;
	unsigned int x, y;
};

static inline void wuji_event(struct input_event *events, int *n,
			      unsigned int type, unsigned int code, int value)
{
	events[(*n)++] = (struct input_event){.type = type, .code = code, .value = value};
}

static inline int wuji_tracking_id(struct wuji_slots *state)
{
	unsigned int i;

	for (;;) {
		state->next = state->next % WUJI_MT_ID_MAX + 1;
		for (i = 0; i < WUJI_MT_SLOTS; i++)
			if (state->id[i] == (int)state->next)
				break;
		if (i == WUJI_MT_SLOTS)
			return state->next;
	}
}

/* Input is a complete set of finger contacts in controller orientation. */
static inline int wuji_mt_frame(struct wuji_slots *state, const struct wuji_point *points,
				struct input_event *events)
{
	bool old_touch = false, new_touch = false;
	unsigned int i;
	int n = 0;

	for (i = 0; i < WUJI_MT_SLOTS; i++) {
		if (points[i].active && (points[i].x > WUJI_MT_X_MAX || points[i].y > WUJI_MT_Y_MAX))
			return -1;
		new_touch |= points[i].active;
		old_touch |= state->id[i] != 0;
	}
	if (old_touch != new_touch)
		wuji_event(events, &n, EV_KEY, BTN_TOUCH, new_touch);
	for (i = 0; i < WUJI_MT_SLOTS; i++) {
		const struct wuji_point *p = &points[i];

		if (!p->active && !state->id[i])
			continue;
		wuji_event(events, &n, EV_ABS, ABS_MT_SLOT, i);
		if (!p->active) {
			wuji_event(events, &n, EV_ABS, ABS_MT_TRACKING_ID, -1);
			state->id[i] = 0;
			continue;
		}
		if (!state->id[i]) {
			state->id[i] = wuji_tracking_id(state);
			wuji_event(events, &n, EV_ABS, ABS_MT_TRACKING_ID, state->id[i]);
		}
		wuji_event(events, &n, EV_ABS, ABS_MT_POSITION_X, p->x);
		wuji_event(events, &n, EV_ABS, ABS_MT_POSITION_Y, p->y);
	}
	if (n)
		wuji_event(events, &n, EV_SYN, SYN_REPORT, 0);
	return n;
}
#endif
