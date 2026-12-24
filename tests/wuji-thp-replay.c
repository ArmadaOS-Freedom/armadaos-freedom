// SPDX-License-Identifier: GPL-2.0-only
/* Build with the native THP decoder; input is a local R2 capture, not Android. */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>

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

static void fixture(u8 *p, unsigned int fingers, int band)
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
	for (i = 0; i < 14; i++)
		sum += p[i];
	le16(p + 14, sum);
	for (i = sum = 0; i < WUJI_FRAME_SIZE - 4; i += 2)
		sum += thp_le16(p + i);
	le16(p + WUJI_FRAME_SIZE - 4, sum);
	le16(p + WUJI_FRAME_SIZE - 2, sum >> 16);
}

static void held_fingers(struct wuji_thp *state)
{
	struct wuji_finger p[WUJI_SLOTS];
	u8 frame[WUJI_FRAME_SIZE];
	int i;

	fixture(frame, 0, 0);
	for (i = 0; i < 40; i++)
		assert(!wuji_thp_decode(state, frame, sizeof(frame), p));
	assert(state->ready);
	fixture(frame, WUJI_SLOTS, 100);
	assert(!wuji_thp_decode(state, frame, sizeof(frame), p));
	for (i = 0; i < 1500; i++)
		assert(wuji_thp_decode(state, frame, sizeof(frame), p) == WUJI_SLOTS);
	fixture(frame, 0, -100);
	assert(!wuji_thp_decode(state, frame, sizeof(frame), p));
	memset(state, 0, sizeof(*state));
}

int main(int argc, char **argv)
{
	struct wuji_thp *state = calloc(1, sizeof(*state));
	struct wuji_finger p[WUJI_SLOTS];
	u8 data[WUJI_FRAME_SIZE];
	unsigned int seq, frames = 0, live = 0, peak = 0;
	FILE *file;
	int n, i;

	assert(argc == 2 && state && (file = fopen(argv[1], "rb")));
	held_fingers(state);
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
