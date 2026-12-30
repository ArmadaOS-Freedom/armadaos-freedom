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
 * A finger on its inner slope can leave a flat shoulder on the outside.
 * Measure the range across all five cells, not just the outermost one.
 * Keep broad, level contacts intact for palm rejection.
 *
 * Work inward so every sample used for estimating the floor is untouched.
 * At the inner end, subtract the last shared floor from the four cells
 * that no longer have a full window of their own.
 */
static void wuji_remove_edge_ramp(int *line)
{
	int c, j;

	for (c = WUJI_RX - 1; c >= 4 && line[c] >= WUJI_CLUSTER; c--) {
		int floor = line[c], peak = line[c];

		for (j = 1; j <= 4; j++) {
			if (line[c - j] < floor)
				floor = line[c - j];
			if (line[c - j] > peak)
				peak = line[c - j];
		}
		if (floor < WUJI_CLUSTER)
			break;
		if (peak - floor < floor / 8)
			continue;
		line[c] -= floor;
		if (c == 4 || line[c - 5] < WUJI_CLUSTER) {
			for (j = 1; j <= 4; j++)
				line[c - j] -= floor;
			break;
		}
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

/* Two approaching fingers can produce just one local maximum. Split
 * only when the measured core is elongated, both halves conduct and
 * two already reported trajectories lead into it. A circular fingertip
 * or the first frame of a new contact cannot acquire another slot.
 */
static bool wuji_separate(const struct wuji_thp *s, unsigned int count,
			  int peak, struct wuji_finger split[2])
{
	int weight[2] = {0}, row[2] = {0}, col[2] = {0};
	long long sum = 0, x = 0, y = 0, xx = 0, xy = 0, yy = 0;
	int a, b, c, dx, dy, floor = peak / 5;
	unsigned int i, mask[2] = {0};

	if (s->nlast < 2 || peak < WUJI_DOWN || count < 4)
		return false;
	if (floor < WUJI_CLUSTER)
		floor = WUJI_CLUSTER;

	for (i = 0; i < count; i++) {
		int node = s->queue[i], r = node / WUJI_RX, k = node % WUJI_RX;
		int w = s->signal[node] - floor;

		if (w <= 0)
			continue;
		if (w > 4095)
			return false;
		sum += w;
		x += w * r;
		y += w * k;
		xx += w * r * r;
		yy += w * k * k;
		xy += w * r * k;
	}
	if (sum < 3 * peak)
		return false;

	/* Q6 covariance in electrode pitches. Reject isotropic patches and
	 * weak shoulders before projecting onto the longer axis.
	 */
	a = 64 * (xx * sum - x * x) / (sum * sum);
	b = 64 * (yy * sum - y * y) / (sum * sum);
	c = 64 * (xy * sum - x * y) / (sum * sum);
	if (a + b < 64 || a + b > 5 * 64 ||
	    5 * ((a - b) * (a - b) + 4 * c * c) < (a + b) * (a + b))
		return false;
	dx = a >= b ? a : c;
	dy = a >= b ? c : b;

	for (i = 0; i < count; i++) {
		int node = s->queue[i], r = node / WUJI_RX, k = node % WUJI_RX;
		int w = s->signal[node] - floor;
		int half;

		if (w <= 0)
			continue;
		half = (r * sum - x) * dx + (k * sum - y) * dy > 0;
		weight[half] += w;
		row[half] += w * r;
		col[half] += w * k;
	}
	for (i = 0; i < 2; i++) {
		unsigned int j;

		if (weight[i] * 4 < sum)
			return false;
		split[i].x = wuji_axis(row[i], weight[i], WUJI_TX, WUJI_X_MAX);
		split[i].y = wuji_axis(col[i], weight[i], WUJI_RX, WUJI_Y_MAX);
		for (j = 0; j < s->nlast; j++) {
			const struct wuji_track *old = &s->tracks[j];
			struct wuji_finger future = s->last[j];

			if (old->slot < 0)
				continue;
			future.x += old->step.x;
			future.y += old->step.y;
			if (wuji_distance(&split[i], &future) < 820 * 820)
				mask[i] |= 1U << j;
		}
	}
	return mask[0] && mask[1] && (mask[0] != mask[1] || (mask[0] & (mask[0] - 1))) &&
	       wuji_distance(&split[0], &split[1]) >= 820 * 820;
}

static void wuji_candidates(struct wuji_thp *s, unsigned int count,
			    struct wuji_finger *pts, int *strength, int *nodes,
			    struct wuji_finger *centers, int *regions, unsigned int *n)
{
	struct wuji_finger center, split[2];
	unsigned int first = *n, k;

	/* Reject large conductive areas. On the outer electrodes a faint
	 * display band can connect several otherwise separate regions.
	 * Count the same high-signal core that contributes to the centre.
	 */
	if (count > 2 * WUJI_PALM_NODES)
		return;
	if (count > WUJI_PALM_NODES) {
		int peak = 0, core = 0, floor;

		for (k = 0; k < count; k++)
			if (s->signal[s->queue[k]] > peak)
				peak = s->signal[s->queue[k]];
		floor = peak / 5 > WUJI_CLUSTER ? peak / 5 : WUJI_CLUSTER;
		for (k = 0; k < count; k++)
			if (s->signal[s->queue[k]] >= floor)
				core++;
		if (core > WUJI_PALM_NODES)
			return;
	}
	center = wuji_region_center(s, count);
	for (k = 0; k < count; k++) {
		int i = s->queue[k], peak = s->signal[i], r = i / WUJI_RX, c = i % WUJI_RX;
		int ped = peak / 5, dr, dc, total = 0, wr = 0, wc = 0, threshold, v;
		struct wuji_finger pos;
		unsigned int j;
		bool maximum = true, was_down = false, continuing = false;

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
				if (s->tracks[j].slot >= 0 && !s->tracks[j].isolated &&
				    wuji_distance(&pos, &s->last[j]) < 820 * 820)
					continuing = true;
			}
		/* One isolated edge electrode may support an existing fingertip
		 * for a single frame, never a new down or a sustained spike.
		 */
		if (count == 1 && (!continuing || peak < WUJI_DOWN ||
				   (r && c && r != WUJI_TX - 1 && c != WUJI_RX - 1)))
			continue;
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
				if (s->signal[nodes[v]] < s->signal[nodes[j]])
					j = v;
		}
		if (j < *n && s->signal[nodes[j]] >= peak)
			continue;
		if (j == *n)
			(*n)++;
		pts[j] = pos;
		strength[j] = count == 1 ? 0 : (peak < total ? peak : total);
		nodes[j] = i;
		centers[j] = center;
		regions[j] = s->queue[0];
	}
	if (*n == first + 1 && *n < WUJI_SLOTS &&
	    wuji_separate(s, count, s->signal[nodes[first]], split)) {
		pts[first] = split[0];
		pts[*n] = split[1];
		centers[*n] = centers[first];
		nodes[*n] = nodes[first];
		strength[*n] = strength[first];
		regions[*n] = regions[first];
		(*n)++;
	}
}

/* Convert grid-centre coordinates into panel coordinates only after
 * identifying contacts. The first and last electrodes are centred
 * inside the glass. Allow half a pitch at either end, tapering back
 * to zero correction at the bezel so the endpoints stay reachable.
 */
static int wuji_panel_axis(int value, int nodes, int max)
{
	int d = value < max - value ? value : max - value;
	int span = 4 * nodes - 1;
	int shift = (2 * (max - 2 * d) + span / 2) / span;

	if (shift > d)
		shift = d;
	return value < max - value ? value + shift : value - shift;
}


/* A contact is a measurement, never a prediction. Velocity only affects
 * which previous contact can own this measurement. Retain the preceding
 * vector for a single sample at a reversal, not across a missing frame.
 */
#define WUJI_NEW_CONTACT 50000000

static bool wuji_aligned(int x, int y, const struct wuji_finger *v)
{
	int dot = x * v->x + y * v->y;
	int cross = x * v->y - y * v->x;

	if (dot < 0)
		dot = -dot;
	if (cross < 0)
		cross = -cross;
	return cross < dot;
}

/* A small departure from rest is ambiguous. Require either a recent
 * step over a quarter of a cell, or coherent movement on both samples.
 * A slow tap can never jump to an unrelated part of the glass.
 */
static bool wuji_follows(int x, int y, const struct wuji_track *old)
{
	const int pitch = WUJI_X_MAX / WUJI_TX;
	const struct wuji_finger *a = &old->step, *b = &old->previous;
	int da = a->x * a->x + a->y * a->y;
	int db = b->x * b->x + b->y * b->y;
	bool same = wuji_aligned(x, y, a);
	int dx = x - a->x, dy = y - a->y;

	/* A fast curve can rotate by more than 45 degrees in one scan.
	 * After a full cell of motion, use the same spatial gate around
	 * the next expected sample. The published point is still measured.
	 */
	if (da >= pitch * pitch && dx * dx + dy * dy < WUJI_NEAR * WUJI_NEAR)
		return true;

	if (same && da > pitch * pitch / 16)
		return true;
	if (db > pitch * pitch / 4 && wuji_aligned(x, y, b))
		return true;
	return same && da > pitch * pitch / 64 && db > pitch * pitch / 64 &&
	       wuji_aligned(a->x, a->y, b);
}

static int wuji_cost(const struct wuji_thp *s, unsigned int j, const struct wuji_finger *p)
{
	const struct wuji_finger *last = &s->last_estimate[j];
	const struct wuji_track *old = &s->tracks[j];
	int x = p->x - last->x, y = p->y - last->y;
	int d = x * x + y * y;

	if (d >= 4 * WUJI_NEAR * WUJI_NEAR)
		return 2 * WUJI_NEW_CONTACT;
	if (old->slot < 0)
		return d / 8 + WUJI_NEAR * WUJI_NEAR / 2;
	if (d >= WUJI_NEAR * WUJI_NEAR &&
	    !wuji_follows(x, y, old))
		return 2 * WUJI_NEW_CONTACT;
	x -= old->step.x;
	y -= old->step.y;
	return d / 16 + (x * x + y * y) / 8;
}

/* Minimize the total distance once, before publishing type-B slots. A
 * dummy column per point permits any combination of arrivals and lifts.
 * Hungarian shortest augmenting paths, with row/column zero as sentinel.
 */
static void wuji_pair(const struct wuji_thp *s, const struct wuji_finger *p,
		      int n, int *prior)
{
	int u[WUJI_SLOTS + 1] = {0}, v[2 * WUJI_SLOTS + 1] = {0};
	int owner[2 * WUJI_SLOTS + 1] = {0}, path[2 * WUJI_SLOTS + 1];
	int last = s->nlast, columns = last + n, i, j;

	for (i = 1; i <= n; i++) {
		int slack[2 * WUJI_SLOTS + 1];
		unsigned int seen = 0;
		int col = 0;

		prior[i - 1] = -1;
		owner[0] = i;
		for (j = 1; j <= columns; j++)
			slack[j] = 4 * WUJI_NEW_CONTACT;
		do {
			int row = owner[col], delta = 4 * WUJI_NEW_CONTACT;
			int next = 0;

			seen |= 1U << col;
			for (j = 1; j <= columns; j++) {
				int cost;

				if (seen & (1U << j))
					continue;
				cost = j <= last ? wuji_cost(s, j - 1, &p[row - 1]) :
				       WUJI_NEW_CONTACT;
				cost -= u[row] + v[j];
				if (cost < slack[j]) {
					slack[j] = cost;
					path[j] = col;
				}
				if (slack[j] < delta) {
					delta = slack[j];
					next = j;
				}
			}
			for (j = 0; j <= columns; j++) {
				if (seen & (1U << j)) {
					u[owner[j]] += delta;
					v[j] -= delta;
				} else {
					slack[j] -= delta;
				}
			}
			col = next;
		} while (owner[col]);
		do {
			owner[col] = owner[path[col]];
			col = path[col];
		} while (col);
	}
	for (j = 1; j <= last; j++)
		if (owner[j])
			prior[owner[j] - 1] = j - 1;
}

/* On lift a weak, isolated centroid can jump across a cell. Only
 * question a single-contact step that more than doubles in speed
 * and departs from the projected path by over one electrode pitch.
 * Keep reporting down. Never hold the next report or delay release.
 */
static void wuji_single_motion(struct wuji_thp *s, struct wuji_finger *p)
{
	const struct wuji_finger *last = &s->motion[1];

	if (s->history == 2) {
		const int pitch = WUJI_X_MAX / WUJI_TX;
		const struct wuji_finger *prev = &s->motion[0];
		int step = wuji_distance(p, last);
		int before = wuji_distance(last, prev);

		if (step > WUJI_SMOOTH_RADIUS * WUJI_SMOOTH_RADIUS && before < step / 4 &&
		    (!s->nlast || step < WUJI_NEAR * WUJI_NEAR ||
		     !wuji_follows(p->x - last->x, p->y - last->y, &s->tracks[0]))) {
			long long dx = p->x - 2 * last->x + prev->x;
			long long dy = p->y - 2 * last->y + prev->y;

			if (dx * dx + dy * dy > pitch * pitch) {
				*p = *last;
				s->history = 1;
				return;
			}
		}
	}
	s->motion[0] = *last;
	s->motion[1] = *p;
	if (s->history < 2)
		s->history++;
}


int wuji_thp_decode(struct wuji_thp *s, const u8 *frame, size_t len,
		    struct wuji_finger out[WUJI_SLOTS])
{
	struct wuji_finger pts[WUJI_SLOTS];
	struct wuji_finger centers[WUJI_SLOTS];
	struct wuji_finger estimates[WUJI_SLOTS];
	int regions[WUJI_SLOTS];
	int strength[WUJI_SLOTS], nodes[WUJI_SLOTS], i;
	struct wuji_track next[WUJI_SLOTS] = {0};
	int prior[WUJI_SLOTS];
	unsigned int reserved = 0;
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
			wuji_candidates(s, wuji_region(s, i), pts, strength, nodes,
					centers, regions, &n);

	for (i = 0; i < (int)n; i++) {
		/* Another finger on a separate part of the glass must not
		 * change how this fingertip is located. Use a local estimate
		 * only when multiple fingers share the same connected region.
		 */
		for (j = 0; j < n; j++)
			if (i != (int)j && regions[i] == regions[j])
				break;
		estimates[i] = j == n ? centers[i] : pts[i];
		estimates[i].x = wuji_panel_axis(estimates[i].x, WUJI_TX, WUJI_X_MAX);
		estimates[i].y = wuji_panel_axis(estimates[i].y, WUJI_RX, WUJI_Y_MAX);

	}
	/* Reserve slots belonging to fingers which are lifting in this
	 * report, too. A new finger cannot inherit the old tracking ID.
	 */
	for (j = 0; j < s->nlast; j++)
		if (s->tracks[j].slot >= 0)
			reserved |= 1U << s->tracks[j].slot;

	wuji_pair(s, estimates, n, prior);
	/* A weak, unpaired maximum is not evidence of a new finger.
	 * It may continue a contact, but must never seed the next one.
	 */
	for (i = 0, j = 0; i < (int)n; i++) {
		if (strength[i] < WUJI_DOWN &&
		    (prior[i] < 0 || s->tracks[prior[i]].slot < 0 ||
		     (!strength[i] && s->tracks[prior[i]].isolated)))
			continue;
		pts[j] = pts[i];
		estimates[j] = estimates[i];
		strength[j] = strength[i];
		prior[j++] = prior[i];
	}
	n = j;
	for (i = 0; i < (int)n; i++) {
		const struct wuji_finger *last;
		int slot, best;

		next[i].isolated = !strength[i];
		next[i].slot = -1;
		if (prior[i] < 0)
			continue;
		last = &s->last_estimate[prior[i]];
		next[i].step.x = estimates[i].x - last->x;
		next[i].step.y = estimates[i].y - last->y;
		next[i].previous = s->tracks[prior[i]].step;
		slot = s->tracks[prior[i]].slot;
		if (slot < 0) {
			for (slot = 0; slot < WUJI_SLOTS && (reserved & (1U << slot)); slot++)
				;
			if (slot == WUJI_SLOTS)
				continue;
			reserved |= 1U << slot;
		}
		s->output_slot[accepted] = next[i].slot = slot;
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
	if (n == 1 && accepted == 1 && s->nlast == 1)
		wuji_single_motion(s, &out[0]);
	else
		s->history = 0;
	memcpy(s->tracks, next, n * sizeof(next[0]));
	memcpy(s->last, pts, n * sizeof(pts[0]));
	memcpy(s->last_estimate, estimates, n * sizeof(estimates[0]));
	s->nlast = n;
	return accepted;
}
