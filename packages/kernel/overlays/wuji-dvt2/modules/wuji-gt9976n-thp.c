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
#define WUJI_SMOOTH_RADIUS	400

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

/*
 * At 165 Hz the last RX columns can rise together in a shallow ramp.
 * A finger is narrower. Subtract the floor shared by five adjacent cells
 * before counting connected nodes, so the ramp cannot also hide a finger
 * in a palm-sized cluster. Require a rise of at least one eighth to
 * leave wide, flat contacts for palm rejection. Walk inward so cells
 * used to estimate the floor have not yet been filtered.
 */
static void wuji_remove_edge_ramp(int *line)
{
	int c, j;

	for (c = WUJI_RX - 1; c >= 4 && line[c] >= WUJI_CLUSTER; c--) {
		int floor = line[c];

		for (j = 1; j <= 4; j++)
			if (line[c - j] < floor)
				floor = line[c - j];
		if (floor >= WUJI_CLUSTER && line[c] - floor >= floor / 8)
			line[c] -= floor;
	}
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
	/* Track drift before filtering: feeding the residual back into the
	 * baseline leaves a false peak when a real finger lifts.
	 * A contact present during calibration can recover on release.
	 */
	for (i = 0; i < WUJI_NODES; i++)
		if (s->signal[i] < WUJI_CLUSTER)
			s->base[i] -= s->signal[i] * (s->signal[i] < -WUJI_CLUSTER ? 4 : 1);

	for (r = 0; r < WUJI_TX; r++)
		wuji_remove_edge_ramp(&s->signal[r * WUJI_RX]);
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

/*
 * A single broad fingertip can produce two local maxima. Use the intervening
 * sensor cells to distinguish a continuous mound from separate fingers.
 * Coordinate distance alone cannot make this distinction near two electrodes.
 */
static bool wuji_shared_mound(const struct wuji_thp *s, int a, int b)
{
	int ar = a / WUJI_RX, ac = a % WUJI_RX;
	int br = b / WUJI_RX, bc = b % WUJI_RX;
	int dr = ar - br, dc = ac - bc;
	int weaker = s->signal[a] < s->signal[b] ? s->signal[a] : s->signal[b];
	int saddle;

	if (dr < -2 || dr > 2 || dc < -2 || dc > 2)
		return false;
	if (dr > -2 && dr < 2 && dc > -2 && dc < 2)
		return false;

	saddle = s->signal[((ar + br) / 2) * WUJI_RX + (ac + bc) / 2];
	return saddle * 4 >= weaker * 3;
}

static struct wuji_finger wuji_region_center(const struct wuji_thp *s,
						unsigned int count)
{
	int row_sum = 0, col_sum = 0, total = 0;
	int floor = WUJI_CLUSTER, peak = 0;
	unsigned int k;

	for (k = 0; k < count; k++)
		if (s->signal[s->queue[k]] > peak)
			peak = s->signal[s->queue[k]];
	if (peak / 5 > floor)
		floor = peak / 5;

	for (k = 0; k < count; k++) {
		int node = s->queue[k];
		int weight = s->signal[node] - floor;

		if (weight <= 0)
			continue;

		row_sum += (node / WUJI_RX) * weight;
		col_sum += (node % WUJI_RX) * weight;
		total += weight;
	}

	if (!total)
		return (struct wuji_finger) { 0 };

	return (struct wuji_finger) {
		.x = wuji_axis(row_sum, total, WUJI_TX, WUJI_X_MAX),
		.y = wuji_axis(col_sum, total, WUJI_RX, WUJI_Y_MAX),
	};
}

static void wuji_candidates(struct wuji_thp *s, unsigned int count,
			    struct wuji_finger *pts, int *peaks, int *nodes,
			    struct wuji_finger *centers, int *regions, unsigned int *n)
{
	struct wuji_finger center;
	unsigned int k;

	/* A repeatable single cell can still be sensor noise. */
	if (count < 2 || count > WUJI_PALM_NODES)
		return;
	center = wuji_region_center(s, count);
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
		if (peak < threshold || total < threshold)
			continue;
		/* Adjacent maxima from one fingertip are not two contacts. */
		for (j = 0; j < *n; j++)
			if (wuji_distance(&pos, &pts[j]) < 820 * 820 ||
			    wuji_shared_mound(s, i, nodes[j]))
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
		nodes[j] = i;
		centers[j] = center;
		regions[j] = s->queue[0];
	}
}

int wuji_thp_decode(struct wuji_thp *s, const u8 *frame, size_t len,
		    struct wuji_finger out[WUJI_SLOTS])
{
	struct wuji_finger pts[WUJI_SLOTS];
	struct wuji_finger centers[WUJI_SLOTS];
	struct wuji_finger estimates[WUJI_SLOTS];
	int regions[WUJI_SLOTS];
	int peaks[WUJI_SLOTS], nodes[WUJI_SLOTS], i;
	unsigned int matched = 0;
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
			wuji_candidates(s, wuji_region(s, i), pts, peaks, nodes,
					centers, regions, &n);

	for (i = 0; i < (int)n; i++) {
		int best = WUJI_NEAR * WUJI_NEAR;
		const struct wuji_finger *last = NULL;
		unsigned int last_slot = 0;

		for (j = 0; j < s->nlast; j++) {
			int d = wuji_distance(&pts[i], &s->last[j]);

			if (!(matched & (1U << j)) && d < best) {
				best = d;
				last = &s->last[j];
				last_slot = j;
			}
		}
		/* Another finger on a separate part of the glass must not
		 * change how this fingertip is located. Use a local estimate
		 * only when multiple fingers share the same connected region.
		 */
		for (j = 0; j < n; j++)
			if (i != (int)j && regions[i] == regions[j])
				break;
		estimates[i] = j == n ? centers[i] : pts[i];

		/* Require two consecutive detections; never time out a held finger. */
		if (!last)
			continue;
		matched |= 1U << last_slot;
		last = &s->last_estimate[last_slot];
		best = wuji_distance(&estimates[i], last);
		out[accepted] = estimates[i];
		if (best < WUJI_SMOOTH_RADIUS * WUJI_SMOOTH_RADIUS) {
			/*
			 * Keep the original one-third blend for tiny aiming
			 * movements. Taper it to zero at 40 px so a fast turn
			 * trails the current sample by at most about 2 px.
			 */
			const int limit = WUJI_SMOOTH_RADIUS * WUJI_SMOOTH_RADIUS;
			int prev = 128 * (limit - best) / (limit + 24 * best);

			if (prev > 256 / 3)
				prev = 256 / 3;
			out[accepted].x = ((256 - prev) * estimates[i].x + prev * last->x + 128) / 256;
			out[accepted].y = ((256 - prev) * estimates[i].y + prev * last->y + 128) / 256;
		}
		accepted++;
	}
	memcpy(s->last, pts, n * sizeof(pts[0]));
	memcpy(s->last_estimate, estimates, n * sizeof(estimates[0]));
	s->nlast = n;
	return accepted;
}
