// SPDX-License-Identifier: GPL-2.0-only
/* TB324ZC DVT2: a host decoder for the GT9976N THP4 mutual grid.
 * Wire format from the board's .262 AFE/TSA captures. The open Wuji ports
 * corroborate TX-major order, touch polarity and per-drive common-mode noise.
 */
#include "wuji-gt9976n-thp.h"

#define WUJI_SETTLE	8
#define WUJI_REFERENCE	24
#define WUJI_CLUSTER	55
#define WUJI_DOWN	155
#define WUJI_HOLD	90
#define WUJI_PALM_NODES	30
#define WUJI_NEAR	1400

bool wuji_thp_profile(const u8 *version, const u8 *info)
{
	struct thp_info regs;
	unsigned int end, i;
	bool geometry = false, protocol = false;

	if (!thp_version_valid(version, THP_VERSION_LEN) || info[3] != 2 ||
	    !thp_parse_info(info, THP_INFO_MAX, &regs) || regs.frame != WUJI_FRAME_ADDR)
		return false;
	end = thp_le16(info) - 2;
	/* thp_parse_info() has already checked the TLV boundaries and checksum. */
	for (i = 12; i < end; i += info[i]) {
		const u8 *p = info + i + 4;

		switch (thp_le32(info + i) >> 20) {
		case 0x14:
			if (geometry || info[i] != 8 || p[0] != WUJI_TX || p[1] != WUJI_RX)
				return false;
			geometry = true;
			break;
		case 0xa0:
			if (info[i] < 24 || thp_le16(p + 4) != THP_FRAME_HEAD ||
			    p[6] != 1 || thp_le16(p + 15) != 1600 || thp_le16(p + 17) != 2560)
				return false;
			protocol = true;
			break;
		}
	}
	return geometry && protocol;
}

static const u8 *wuji_mutual(const u8 *p, size_t n)
{
	static const unsigned short sizes[] = { 34, 136, 2488, 170, 400, 124, 28 };
	static const unsigned char types[] = { 1, 2, 10, 20, 30, 40, 52 };
	unsigned int i, off = THP_FRAME_HEAD;
	u32 sum = 0;

	if (n != WUJI_FRAME_SIZE || !thp_frame_complete(p, n) || p[0] != 0x80 || p[10] != 7)
		return NULL;
	for (i = 0; i < sizeof(types); i++) {
		if (thp_le16(p + off) != sizes[i] || thp_le16(p + off + 2) != types[i])
			return NULL;
		off += sizes[i];
	}
	for (i = 0; i < n - 4; i += 2)
		sum += thp_le16(p + i);
	return sum == thp_le32(p + n - 4) ? p + THP_FRAME_HEAD + 34 + 136 + 12 : NULL;
}

static int wuji_sample(const u8 *p, unsigned int i)
{
	unsigned int u = thp_le16(p + i * 2);

	return u >= 32768 ? (int)u - 65536 : (int)u;
}

static int wuji_median(int *p, int n)
{
	int gap, i, j, v;

	/* A bounded sort on at most 44 cells, with no allocation on the IRQ path. */
	for (gap = n / 2; gap; gap /= 2)
		for (i = gap; i < n; i++) {
			v = p[i];
			for (j = i; j >= gap && p[j - gap] > v; j -= gap)
				p[j] = p[j - gap];
			p[j] = v;
		}
	return (p[(n - 1) / 2] + p[n / 2]) / 2;
}

static void wuji_signal(struct wuji_thp *s, const u8 *data)
{
	int line[WUJI_RX];
	int r, c, i, offset;

	/* A touch lowers mutual capacitance. Remove the OLED/scan-band offset
	 * on both axes without letting a finger bias the remaining cells.
	 */
	for (r = 0; r < WUJI_TX; r++) {
		for (c = 0; c < WUJI_RX; c++) {
			i = r * WUJI_RX + c;
			line[c] = s->signal[i] = s->base[i] / 64 - wuji_sample(data, i);
		}
		offset = wuji_median(line, WUJI_RX);
		for (c = 0; c < WUJI_RX; c++)
			s->signal[r * WUJI_RX + c] -= offset;
	}
	for (c = 0; c < WUJI_RX; c++) {
		for (r = 0; r < WUJI_TX; r++)
			line[r] = s->signal[r * WUJI_RX + c];
		offset = wuji_median(line, WUJI_TX);
		for (r = 0; r < WUJI_TX; r++)
			s->signal[r * WUJI_RX + c] -= offset;
	}
}

static int wuji_axis(int weighted, int weight, int nodes, int max)
{
	/* Project the outer sensing centres to the edges of the glass. */
	int p = 256 * (weighted / weight) + (256 * (weighted % weight) + weight / 2) / weight;
	int span = (nodes - 1) * 256 - 64;

	p -= 32;
	if (p <= 0)
		return 0;
	if (p >= span)
		return max;
	return (p * max + span / 2) / span;
}

static unsigned int wuji_region(struct wuji_thp *s, int seed)
{
	unsigned int read = 0, count = 0;

	s->queue[count++] = seed;
	s->seen[seed] = 1;
	while (read < count) {
		int i = s->queue[read++];
		int r = i / WUJI_RX, c = i % WUJI_RX;
		int dr, dc;

		for (dr = -1; dr <= 1; dr++)
			for (dc = -1; dc <= 1; dc++) {
				int nr = r + dr, nc = c + dc, j;

				if (nr < 0 || nr >= WUJI_TX || nc < 0 || nc >= WUJI_RX)
					continue;
				j = nr * WUJI_RX + nc;
				if (!s->seen[j] && s->signal[j] >= WUJI_CLUSTER) {
					s->seen[j] = 1;
					s->queue[count++] = j;
				}
			}
	}
	return count;
}

static int wuji_distance(const struct wuji_finger *a, const struct wuji_finger *b)
{
	int dx = a->x - b->x, dy = a->y - b->y;

	return dx * dx + dy * dy;
}

static void wuji_candidates(struct wuji_thp *s, unsigned int count,
			    struct wuji_finger *pts, int *peaks, unsigned int *n)
{
	unsigned int k;

	if (count > WUJI_PALM_NODES)
		return;
	for (k = 0; k < count; k++) {
		int i = s->queue[k], peak = s->signal[i], r = i / WUJI_RX, c = i % WUJI_RX;
		int ped = peak / 5, dr, dc, total = 0, wr = 0, wc = 0, threshold, v;
		struct wuji_finger pos;
		unsigned int j;
		bool maximum = true, was_down = false;

		if (peak < WUJI_HOLD)
			continue;
		if (ped < WUJI_CLUSTER)
			ped = WUJI_CLUSTER;
		for (dr = -1; dr <= 1; dr++)
			for (dc = -1; dc <= 1; dc++) {
				int nr = r + dr, nc = c + dc, at;

				if (nr < 0 || nr >= WUJI_TX || nc < 0 || nc >= WUJI_RX)
					continue;
				at = nr * WUJI_RX + nc;
				v = s->signal[at];
				if (v > peak || (v == peak && at < i))
					maximum = false;
				if (v > ped) {
					total += v - ped;
					wr += (v - ped) * nr;
					wc += (v - ped) * nc;
				}
			}
		if (!maximum || !total)
			continue;
		pos.x = wuji_axis(wr, total, WUJI_TX, WUJI_X_MAX);
		pos.y = wuji_axis(wc, total, WUJI_RX, WUJI_Y_MAX);
		for (j = 0; j < s->nlast; j++)
			if (wuji_distance(&pos, &s->last[j]) < WUJI_NEAR * WUJI_NEAR) {
				was_down = true;
				break;
			}
		threshold = was_down ? WUJI_HOLD : WUJI_DOWN;
		if (peak < threshold || total < threshold || (count < 2 && peak < 240))
			continue;
		/* Adjacent maxima from one fingertip are not two contacts. */
		for (j = 0; j < *n; j++)
			if (wuji_distance(&pos, &pts[j]) < 820 * 820)
				break;
		if (j == WUJI_SLOTS) {
			for (v = 1, j = 0; v < WUJI_SLOTS; v++)
				if (peaks[v] < peaks[j])
					j = v;
		}
		if (j < *n && peaks[j] >= peak)
			continue;
		if (j == *n)
			(*n)++;
		pts[j] = pos;
		peaks[j] = peak;
	}
}

int wuji_thp_decode(struct wuji_thp *s, const u8 *frame, size_t len,
		    struct wuji_finger out[WUJI_SLOTS])
{
	struct wuji_finger pts[WUJI_SLOTS];
	int peaks[WUJI_SLOTS], i;
	unsigned int j, n = 0, accepted = 0;
	const u8 *data = wuji_mutual(frame, len);

	if (!data)
		return -1;
	if (s->warmup < WUJI_SETTLE) {
		s->warmup++;
		return 0;
	}
	if (!s->ready) {
		for (i = 0; i < WUJI_NODES; i++)
			s->base[i] += wuji_sample(data, i);
		if (++s->warmup == WUJI_SETTLE + WUJI_REFERENCE) {
			for (i = 0; i < WUJI_NODES; i++)
				s->base[i] = s->base[i] * 64 / WUJI_REFERENCE;
			s->ready = true;
		}
		return 0;
	}

	wuji_signal(s, data);
	memset(s->seen, 0, sizeof(s->seen));
	for (i = 0; i < WUJI_NODES; i++)
		if (!s->seen[i] && s->signal[i] >= WUJI_CLUSTER)
			wuji_candidates(s, wuji_region(s, i), pts, peaks, &n);

	for (i = 0; i < (int)n; i++) {
		int best = WUJI_NEAR * WUJI_NEAR;
		const struct wuji_finger *last = NULL;

		for (j = 0; j < s->nlast; j++) {
			int d = wuji_distance(&pts[i], &s->last[j]);

			if (d < best) {
				best = d;
				last = &s->last[j];
			}
		}
		/* Require two consecutive detections; never time out a held finger. */
		if (!last)
			continue;
		out[accepted] = pts[i];
		if (best < 400 * 400) {
			out[accepted].x = (2 * pts[i].x + last->x + 1) / 3;
			out[accepted].y = (2 * pts[i].y + last->y + 1) / 3;
		}
		accepted++;
	}
	memcpy(s->last, pts, n * sizeof(pts[0]));
	s->nlast = n;
	/* Follow temperature drift only outside positive contact signals. A
	 * contact present during calibration can recover when it is lifted.
	 */
	for (i = 0; i < WUJI_NODES; i++)
		if (s->signal[i] < WUJI_CLUSTER)
			s->base[i] -= s->signal[i] * (s->signal[i] < -WUJI_CLUSTER ? 4 : 1);
	return accepted;
}
