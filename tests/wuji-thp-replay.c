// SPDX-License-Identifier: GPL-2.0-only
/* Build with the native THP decoder. A local R2 capture is optional. */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "wuji-gt9976n-thp.h"

static unsigned int rec(FILE *file, u8 *data, unsigned int size, unsigned int *sequence)
{
	u8 h[16];
	size_t n = fread(h, 1, sizeof(h), file);

	if (!n && feof(file))
		return 0;
	assert(n == sizeof(h) && thp_le32(h + 4) == size);
	assert(fread(data, 1, size, file) == size);
	*sequence = thp_le32(h);
	return size;
}

static void le16(u8 *p, unsigned int v)
{
	p[0] = v;
	p[1] = v >> 8;
}

struct node_delta {
	unsigned int row, col;
	int signal;
};

static void fixture(u8 *p, unsigned int fingers, int band,
		    const struct node_delta *deltas, unsigned int ndeltas)
{
	static const unsigned short types[] = { 1, 2, 10, 20, 30, 40, 52 };
	static const unsigned short sizes[] = { 34, 136, 2488, 170, 400, 124, 28 };
	unsigned int i, k, off = THP_FRAME_HEAD;
	u32 sum = 0;

	memset(p, 0, WUJI_FRAME_SIZE);
	p[0] = 0x80;
	p[10] = 7;
	le16(p + 3, WUJI_FRAME_SIZE);
	for (i = 0; i < 7; i++) {
		le16(p + off, sizes[i]);
		le16(p + off + 2, types[i]);
		off += sizes[i];
	}
	for (i = 0; i < WUJI_NODES; i++) {
		int r = i / WUJI_RX, c = i % WUJI_RX;
		int value = 9900 + (r % 3 - 1) * band - (c % 5 - 2) * band;
		for (k = 0; k < fingers; k++) {
			int dr = r - (4 + 9 * (int)(k % 3));
			int dc = c - (4 + 10 * (int)(k / 3));

			if (abs(dr) <= 1 && abs(dc) <= 1)
				value -= 600 - 140 * (abs(dr) + abs(dc));
		}
		le16(p + 198 + 2 * i, value);
	}
	for (i = 0; i < ndeltas; i++) {
		unsigned int node = deltas[i].row * WUJI_RX + deltas[i].col;
		u8 *sample = p + 198 + 2 * node;

		le16(sample, thp_le16(sample) - deltas[i].signal);
	}
	for (i = 0; i < 14; i++)
		sum += p[i];
	le16(p + 14, sum);
	for (i = sum = 0; i < WUJI_FRAME_SIZE - 4; i += 2)
		sum += thp_le16(p + i);
	le16(p + WUJI_FRAME_SIZE - 4, sum);
	le16(p + WUJI_FRAME_SIZE - 2, sum >> 16);
}

static void calibrate(struct wuji_thp *state)
{
	struct wuji_finger p[WUJI_SLOTS];
	u8 frame[WUJI_FRAME_SIZE];
	int i;

	memset(state, 0, sizeof(*state));
	fixture(frame, 0, 0, NULL, 0);
	for (i = 0; i < 40; i++)
		assert(!wuji_thp_decode(state, frame, sizeof(frame), p));
	assert(state->ready);
}

static void held_fingers(struct wuji_thp *state, unsigned int fingers)
{
	struct wuji_finger p[WUJI_SLOTS];
	u8 frame[WUJI_FRAME_SIZE];
	int i;

	calibrate(state);
	fixture(frame, fingers, 100, NULL, 0);
	assert(!wuji_thp_decode(state, frame, sizeof(frame), p));
	for (i = 0; i < 1500; i++)
		assert(wuji_thp_decode(state, frame, sizeof(frame), p) == (int)fingers);
	fixture(frame, 0, -100, NULL, 0);
	assert(!wuji_thp_decode(state, frame, sizeof(frame), p));
}

static void corner_contact(struct wuji_thp *state, bool right, bool bottom)
{
	const unsigned int row = right ? WUJI_TX - 1 : 0;
	const unsigned int col = bottom ? WUJI_RX - 1 : 0;
	const unsigned int inner_row = right ? row - 1 : row + 1;
	const unsigned int inner_col = bottom ? col - 1 : col + 1;
	const struct node_delta contact[] = {
		{ row, col, 280 },
		{ inner_row, col, 180 },
		{ row, inner_col, 130 },
	};
	struct wuji_finger p[WUJI_SLOTS];
	u8 frame[WUJI_FRAME_SIZE];
	int i;

	calibrate(state);

	/* A multi-cell impulse that lasts one frame must stay unreported. */
	fixture(frame, 0, 0, contact, 3);
	assert(!wuji_thp_decode(state, frame, sizeof(frame), p));
	fixture(frame, 0, 0, NULL, 0);
	assert(!wuji_thp_decode(state, frame, sizeof(frame), p));

	fixture(frame, 0, 0, contact, 3);
	assert(!wuji_thp_decode(state, frame, sizeof(frame), p));
	for (i = 0; i < 8; i++) {
		assert(wuji_thp_decode(state, frame, sizeof(frame), p) == 1);
		assert(abs(p[0].x - (right ? WUJI_X_MAX : 0)) < 600);
		assert(abs(p[0].y - (bottom ? WUJI_Y_MAX : 0)) < 600);
	}
	fixture(frame, 0, 0, NULL, 0);
	assert(!wuji_thp_decode(state, frame, sizeof(frame), p));
}

static void sustained_spike(struct wuji_thp *state, unsigned int row,
			    unsigned int col, int amplitude)
{
	const struct node_delta spike = { row, col, amplitude };
	struct wuji_finger p[WUJI_SLOTS];
	u8 frame[WUJI_FRAME_SIZE];
	int i;

	calibrate(state);
	fixture(frame, 0, 0, &spike, 1);
	for (i = 0; i < 12; i++)
		assert(!wuji_thp_decode(state, frame, sizeof(frame), p));
}

/* A display-synchronous ramp can cover several rows at the far RX edge.
 * Keep a real fingertip on top of it, including during a long press.
 */
static void edge_interference(struct wuji_thp *state)
{
	struct node_delta band[4 * 12 + 3];
	struct wuji_finger point[WUJI_SLOTS];
	u8 frame[WUJI_FRAME_SIZE];
	unsigned int row, col, n = 0;
	int i;

	calibrate(state);
	for (row = 0; row < 4; row++)
		for (col = 0; col < 12; col++)
			band[n++] = (struct node_delta) {
				row, WUJI_RX - 1 - col, 184 - 12 * (int)col - 20 * (int)row,
			};
	fixture(frame, 0, 0, band, 2 * 12);
	for (i = 0; i < 16; i++)
		assert(!wuji_thp_decode(state, frame, sizeof(frame), point));

	for (i = 0; i < 16; i++) {
		fixture(frame, 0, 0, band, n);
		assert(!wuji_thp_decode(state, frame, sizeof(frame), point));
	}
	band[n++] = (struct node_delta) { 0, WUJI_RX - 1, 280 };
	band[n++] = (struct node_delta) { 1, WUJI_RX - 1, 180 };
	band[n++] = (struct node_delta) { 0, WUJI_RX - 2, 130 };
	fixture(frame, 0, 0, band, n);
	assert(!wuji_thp_decode(state, frame, sizeof(frame), point));
	for (i = 0; i < 1500; i++) {
		assert(wuji_thp_decode(state, frame, sizeof(frame), point) == 1);
		assert(point[0].x < 600 && WUJI_Y_MAX - point[0].y < 600);
	}
	fixture(frame, 0, 0, band, n - 3);
	for (i = 0; i < 16; i++)
		assert(!wuji_thp_decode(state, frame, sizeof(frame), point));
}

/* A fingertip three to four columns in from the bezel can lift the
 * middle of a ramp and leave a short, nearly level shoulder at its end.
 * The shoulder is not a second finger. A separate peak still is.
 */
static void edge_shoulder(struct wuji_thp *s)
{
	static const int profile[][12] = {
		{ 39, 42, 53, 61, 73, 88, 193, 436, 374, 170, 155, 165 },
		{ 27, 33, 44, 48, 54, 80, 245, 628, 523, 180, 109, 114 },
		{  0,  0,  0,  0,  0,  0,  53, 205, 156,  15,   0,   0 },
	};
	struct node_delta nodes[3 * 12 + 2];
	struct wuji_finger p[WUJI_SLOTS];
	u8 frame[WUJI_FRAME_SIZE];
	unsigned int r, c, n = 0;
	int i;

	calibrate(s);
	for (r = 0; r < 3; r++)
		for (c = 0; c < 12; c++)
			nodes[n++] = (struct node_delta) {
				16 + r, WUJI_RX - 12 + c, profile[r][c],
			};

	fixture(frame, 0, 0, nodes, n);
	assert(!wuji_thp_decode(s, frame, sizeof(frame), p));
	for (i = 0; i < 16; i++) {
		assert(wuji_thp_decode(s, frame, sizeof(frame), p) == 1);
		assert(p[0].y > 22000 && p[0].y < 24000);
	}

	/* A genuine second edge peak must be reported after confirmation. */
	nodes[n++] = (struct node_delta) { 16, WUJI_RX - 1, 420 };
	nodes[n++] = (struct node_delta) { 17, WUJI_RX - 1, 350 };
	fixture(frame, 0, 0, nodes, n);
	assert(wuji_thp_decode(s, frame, sizeof(frame), p) == 1);
	for (i = 0; i < 16; i++) {
		int edge;

		assert(wuji_thp_decode(s, frame, sizeof(frame), p) == 2);
		edge = p[0].y < p[1].y;
		assert(p[edge].y > 24800 && p[1 - edge].y < 24000);
	}

	fixture(frame, 0, 0, nodes, n - 2);
	assert(wuji_thp_decode(s, frame, sizeof(frame), p) == 1);
	fixture(frame, 0, 0, NULL, 0);
	assert(!wuji_thp_decode(s, frame, sizeof(frame), p));
}

/* Only the closest continuing maximum may reuse the lower hold threshold.
 * Introduce a weak pair of cells while a confirmed contact moves past it.
 * Then verify that two real contacts still work if one becomes weak.
 */
static void shared_hold(struct wuji_thp *s, int direction)
{
	struct wuji_finger p[WUJI_SLOTS];
	u8 frame[WUJI_FRAME_SIZE];
	int i;
	const unsigned int r = 12, c = WUJI_RX - 3;
	struct node_delta nodes[] = {
		{ r, c, 540 }, { r, c - 1, 210 }, { r, c + 1, 220 },
		{ r - direction * 2, c + 1, 115 }, { r - direction * 2, c + 2, 88 },
	};
	const struct node_delta start[] = {
		{ r, c, 420 }, { r - direction, c, 395 }, { r, c + 1, 225 },
	};

	calibrate(s);
	fixture(frame, 0, 0, start, 3);
	assert(!wuji_thp_decode(s, frame, sizeof(frame), p));
	assert(wuji_thp_decode(s, frame, sizeof(frame), p) == 1);

	fixture(frame, 0, 0, nodes, 5);
	for (i = 0; i < 5; i++) {
		assert(wuji_thp_decode(s, frame, sizeof(frame), p) == 1);
		assert(abs(p[0].x - 7000) < 300);
	}

	nodes[3].signal = 450;
	nodes[4].signal = 280;
	fixture(frame, 0, 0, nodes, 5);
	assert(wuji_thp_decode(s, frame, sizeof(frame), p) == 1);
	assert(wuji_thp_decode(s, frame, sizeof(frame), p) == 2);
	nodes[3].signal = 115;
	nodes[4].signal = 88;
	fixture(frame, 0, 0, nodes, 5);
	for (i = 0; i < 10; i++)
		assert(wuji_thp_decode(s, frame, sizeof(frame), p) == 2);
	fixture(frame, 0, 0, NULL, 0);
	assert(!wuji_thp_decode(s, frame, sizeof(frame), p));
}

static void wide_contact(struct wuji_thp *state)
{
	struct node_delta palm[36];
	struct wuji_finger point[WUJI_SLOTS];
	u8 frame[WUJI_FRAME_SIZE];
	int i, j;

	for (i = 0; i < 6; i++)
		for (j = 0; j < 6; j++)
			palm[i * 6 + j] = (struct node_delta) { 5 + i, WUJI_RX - 1 - j, 400 };
	calibrate(state);
	fixture(frame, 0, 0, palm, 36);
	for (i = 0; i < 20; i++)
		assert(!wuji_thp_decode(state, frame, sizeof(frame), point));
}

static int motion_x(struct wuji_thp *state, int tilt)
{
	const struct node_delta contact[] = {
		{ 13, 22, 220 - tilt },
		{ 14, 22, 600 },
		{ 15, 22, 220 + tilt },
	};
	struct wuji_finger p[WUJI_SLOTS];
	u8 frame[WUJI_FRAME_SIZE];
	int n;

	fixture(frame, 0, 0, contact, 3);
	n = wuji_thp_decode(state, frame, sizeof(frame), p);
	assert(n == 0 || n == 1);
	return n ? p[0].x : -1;
}

static int motion_lag(struct wuji_thp *state, int tilt)
{
	int new_x = motion_x(state, tilt);
	int settled_x = motion_x(state, tilt);

	assert(new_x >= 0 && settled_x >= 0);
	return abs(settled_x - new_x);
}

static void check_small_steps(struct wuji_thp *state)
{
	int i;

	calibrate(state);
	assert(motion_x(state, 0) == -1);
	for (i = -100; i <= 100; i++) {
		int from, to, x, step;

		assert(motion_x(state, 0) >= 0);
		from = motion_x(state, 0);
		x = motion_x(state, i);
		to = motion_x(state, i);
		assert(x >= 0 && to >= 0);
		step = abs(to - from);
		/* Aiming adjustments must not trail more than the old 1/3 blend. */
		assert(abs(to - x) <= (step + 1) / 3);
		assert(abs(x - from) + abs(to - x) == step);
	}
}

static void motion_metrics(struct wuji_thp *state)
{
	int center, i, x, deviation, jitter = 0, slow, fast, reverse;

	calibrate(state);
	assert(motion_x(state, 0) == -1);
	center = motion_x(state, 0);
	assert(center >= 0);
	for (i = 0; i < 32; i++) {
		x = motion_x(state, i % 2 ? 20 : -20);
		assert(x >= 0);
		deviation = abs(x - center);
		if (deviation > jitter)
			jitter = deviation;
	}

	calibrate(state);
	assert(motion_x(state, -20) == -1);
	assert(motion_x(state, -20) >= 0);
	slow = motion_lag(state, 20);

	calibrate(state);
	assert(motion_x(state, -90) == -1);
	assert(motion_x(state, -90) >= 0);
	fast = motion_lag(state, 90);
	reverse = motion_lag(state, -90);
	if (reverse > fast)
		fast = reverse;

	/* The native position uses ten units per display pixel. */
	printf("MOTION stationary_peak %d slow_lag %d fast_lag %d (0.1 px)\n",
	       jitter, slow, fast);
	assert(jitter <= 23 && slow <= 20 && fast <= 5);
}

static void test_close_peaks(struct wuji_thp *state)
{
	struct node_delta nodes[] = {
		{ 8, 4, 510 }, { 8, 5, 390 }, { 8, 6, 480 },
		{ 7, 4, 250 }, { 9, 4, 240 },
		{ 7, 6, 210 }, { 9, 6, 230 },
		{ 8, 3, 170 }, { 8, 7, 165 },
	};
	struct wuji_finger p[WUJI_SLOTS];
	u8 frame[WUJI_FRAME_SIZE];
	int i;

	calibrate(state);
	fixture(frame, 0, 0, nodes, sizeof(nodes) / sizeof(nodes[0]));
	assert(!wuji_thp_decode(state, frame, sizeof(frame), p));
	for (i = 0; i < 1500; i++)
		assert(wuji_thp_decode(state, frame, sizeof(frame), p) == 1);

	/* A deep saddle at the same separation remains two real contacts. */
	calibrate(state);
	nodes[1].signal = 110;
	fixture(frame, 0, 0, nodes, sizeof(nodes) / sizeof(nodes[0]));
	assert(!wuji_thp_decode(state, frame, sizeof(frame), p));
	for (i = 0; i < 1500; i++)
		assert(wuji_thp_decode(state, frame, sizeof(frame), p) == 2);

	fixture(frame, 0, 0, NULL, 0);
	assert(!wuji_thp_decode(state, frame, sizeof(frame), p));
}

/* Even a small signal change can move the strongest node of a broad
 * fingertip between opposite corners. A second, distant contact must
 * not move the centre of the first finger.
 */
static void independent_regions(struct wuji_thp *state)
{
	struct wuji_finger p[WUJI_SLOTS], single[2];
	struct node_delta nodes[16];
	u8 frame[WUJI_FRAME_SIZE];
	int extra, i, j, k;

	for (extra = 0; extra <= 1; extra++) {
		calibrate(state);
		for (i = 0; i < 64; i++) {
			int flip = i % 2 ? 2 : -2;
			int n, index;

			for (j = 0; j < 4; j++)
				for (k = 0; k < 4; k++) {
					int dx = 2 * j - 3, dy = 2 * k - 3;
					int amp = 605 - 36 * (dx * dx + dy * dy);

					nodes[4 * j + k] = (struct node_delta) {
						11 + j, 14 + k, amp + flip * (dx + dy)
					};
				}
			fixture(frame, extra, 0, nodes, 16);
			n = wuji_thp_decode(state, frame, sizeof(frame), p);
			if (!i) {
				assert(!n);
				continue;
			}
			assert(n == extra + 1);
			index = extra && p[0].y < p[1].y;
			if (!extra)
				single[i % 2] = p[index];
			else {
				assert(p[index].x == single[i % 2].x);
				assert(p[index].y == single[i % 2].y);
			}
		}
	}
}

/* Distinct fingers do not share a speed limit, a slot, or a lift.
 * The two paths pass within two sensor pitches of one another, in
 * opposite directions. Check identity against the known rows.
 */
static void fast_pass(struct wuji_thp *s, unsigned int gap, unsigned int speed)
{
	struct wuji_finger p[WUJI_SLOTS];
	struct node_delta nodes[50];
	u8 frame[WUJI_FRAME_SIZE];
	int slot[2] = { -1, -1 };
	int i, j, r, c, finger, n;
	static const unsigned int shape[] = { 25, 300, 600, 300, 25 };

	calibrate(s);
	for (i = 0; i < 100; i++) {
		int x = 16 - abs(i * (int)speed % 64 - 32);

		for (finger = 0, n = 0; finger < 2; finger++) {
			int row = 12 + (int)gap * finger;
			int col = 21 + (finger ? x : -x);

			for (r = -2; r <= 2; r++)
				for (c = -2; c <= 2; c++)
					nodes[n++] = (struct node_delta) {
						row + r, col + c,
						shape[r + 2] * shape[c + 2] / 600,
					};
		}
		fixture(frame, 0, 0, nodes, n);
		n = wuji_thp_decode(s, frame, sizeof(frame), p);
		assert(n == (i ? 2 : 0));
		if (!i)
			continue;
		assert(p[0].x != p[1].x);
		for (j = 0; j < 2; j++) {
			finger = p[j].x > p[1 - j].x;
			if (i == 1)
				slot[finger] = s->output_slot[j];
			assert(s->output_slot[j] == slot[finger]);
		}
		assert(slot[0] != slot[1]);
	}
	fixture(frame, 0, 0, nodes, 25);
	assert(wuji_thp_decode(s, frame, sizeof(frame), p) == 1);
	assert(s->output_slot[0] == slot[0]);
	fixture(frame, 0, 0, NULL, 0);
	assert(!wuji_thp_decode(s, frame, sizeof(frame), p));
	fixture(frame, 0, 0, nodes, 50);
	assert(!wuji_thp_decode(s, frame, sizeof(frame), p));
	assert(wuji_thp_decode(s, frame, sizeof(frame), p) == 2);
}

static void isolated_edge(struct wuji_thp *s)
{
	struct wuji_finger p[WUJI_SLOTS];
	struct node_delta nodes[] = {
		{ 14, WUJI_RX - 1, 380 },
		{ 15, WUJI_RX - 1, 107 },
	};
	u8 frame[WUJI_FRAME_SIZE];

	calibrate(s);
	fixture(frame, 0, 0, nodes, 2);
	assert(!wuji_thp_decode(s, frame, sizeof(frame), p));
	assert(wuji_thp_decode(s, frame, sizeof(frame), p) == 1);
	fixture(frame, 0, 0, nodes, 1);
	assert(wuji_thp_decode(s, frame, sizeof(frame), p) == 1);
	assert(!wuji_thp_decode(s, frame, sizeof(frame), p));
	assert(!wuji_thp_decode(s, frame, sizeof(frame), p));
}

/* A stationary thumb and a fast curved swipe. The centroid goes from
 * (10,8) to (9,10.5) and then (10 + 1/3,13). The curvature is too great
 * for a simple angular cone, but each report has a strong local peak.
 */
static void fast_curve(struct wuji_thp *s)
{
	static const struct node_delta path[][2] = {
		{{11, 6, 600}, {11, 7, 95}},
		{{10, 8, 600}, {10, 9, 95}},
		{{ 9,10, 600}, { 9,11,600}},
		{{10,13, 600}, {11,13,360}},
	};
	struct node_delta points[4] = {{20, 35, 610}, {20, 36, 120}};
	struct wuji_finger p[WUJI_SLOTS];
	int slot = -1, i, n, j;
	u8 frame[WUJI_FRAME_SIZE];

	calibrate(s);
	for (i = -1; i < 4; i++) {
		memcpy(points + 2, path[i < 0 ? 0 : i], sizeof(path[0]));
		fixture(frame, 0, 0, points, 4);
		n = wuji_thp_decode(s, frame, sizeof(frame), p);
		assert(n == (i < 0 ? 0 : 2));
		if (i < 0)
			continue;
		j = p[0].x > p[1].x;
		if (!i)
			slot = s->output_slot[j];
		assert(s->output_slot[j] == slot);
		assert(s->output_slot[1 - j] != slot);
	}
	fixture(frame, 0, 0, points, 2);
	assert(wuji_thp_decode(s, frame, sizeof(frame), p) == 1);
	assert(s->output_slot[0] != slot);
	fixture(frame, 0, 0, NULL, 0);
	assert(!wuji_thp_decode(s, frame, sizeof(frame), p));
}


int main(int argc, char **argv)
{
	struct wuji_thp *state = calloc(1, sizeof(*state));
	struct wuji_finger p[WUJI_SLOTS];
	u8 data[WUJI_FRAME_SIZE];
	unsigned int seq, frames = 0, live = 0, peak = 0;
	FILE *file;
	int n, i;

	assert(state && argc <= 2);
	fast_curve(state);
	fast_pass(state, 8, 3);
	fast_pass(state, 2, 3);
	fast_pass(state, 2, 1);
	isolated_edge(state);
	wide_contact(state);
	edge_interference(state);
	edge_shoulder(state);
	shared_hold(state, 1);
	shared_hold(state, -1);
	check_small_steps(state);
	motion_metrics(state);
	test_close_peaks(state);
	independent_regions(state);
	held_fingers(state, 1);
	held_fingers(state, 5);
	held_fingers(state, WUJI_SLOTS);
	corner_contact(state, false, false);
	corner_contact(state, true, false);
	corner_contact(state, false, true);
	corner_contact(state, true, true);
	sustained_spike(state, WUJI_TX / 2, WUJI_RX / 2, 300);
	sustained_spike(state, WUJI_TX - 1, WUJI_RX - 1, 1000);
	puts("Synthetic THP fixtures passed");
	if (argc == 1) {
		free(state);
		return 0;
	}

	memset(state, 0, sizeof(*state));
	file = fopen(argv[1], "rb");
	assert(file);
	assert(rec(file, data, THP_VERSION_LEN + THP_INFO_MAX, &seq) && !seq);
	assert(wuji_thp_profile(data, data + THP_VERSION_LEN));
	data[10] ^= 1;
	assert(!wuji_thp_profile(data, data + THP_VERSION_LEN));
	while (rec(file, data, WUJI_FRAME_SIZE, &seq)) {
		assert(wuji_thp_decode(state, data, WUJI_FRAME_SIZE - 1, p) < 0);
		data[200] ^= 1;
		assert(wuji_thp_decode(state, data, WUJI_FRAME_SIZE, p) < 0);
		data[200] ^= 1;
		n = wuji_thp_decode(state, data, WUJI_FRAME_SIZE, p);
		assert(n >= 0 && n <= WUJI_SLOTS);
		frames++;
		live += n != 0;
		if ((unsigned int)n > peak)
			peak = n;
		printf("CONTACT %u %d", seq, n);
		for (i = 0; i < n; i++) {
			assert(p[i].x >= 0 && p[i].x <= WUJI_X_MAX && p[i].y >= 0 && p[i].y <= WUJI_Y_MAX);
			printf(" %d:%d", p[i].x, p[i].y);
		}
		putchar('\n');
	}
	printf("FRAMES %u ACTIVE %u PEAK %u\n", frames, live, peak);
	free(state);
	fclose(file);
}
