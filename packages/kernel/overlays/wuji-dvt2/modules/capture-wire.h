/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef WUJI_CAPTURE_WIRE_H
#define WUJI_CAPTURE_WIRE_H

#ifdef __KERNEL__
#include <linux/string.h>
#include <linux/types.h>
#else
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
typedef uint8_t u8;
typedef uint32_t u32;
#endif

struct thp_info {
	u32 command;
	u32 config;
	unsigned int config_max;
	u32 frame;
};

#define THP_INFO_MAX	512U
#define THP_VERSION_LEN	28U
#define THP_FRAME_HEAD	16U
#define THP_FRAME_MAX	10232U

#define THP_VERSION_ADDR 0x10014U
#define THP_INFO_ADDR    0x10070U
#define THP_SPI_PREFIX   8U

struct thp_probe_case {
	u32 addr;
	unsigned int len;
	u32 speed_hz;
};

#ifdef WUJI_CAPTURE_PROBE_CASES
static const struct thp_probe_case thp_probe_cases[] = {
	{ THP_VERSION_ADDR, THP_VERSION_LEN, 30000000 },
	{ THP_INFO_ADDR,    THP_INFO_MAX,    30000000 },
	{ THP_INFO_ADDR,    THP_VERSION_LEN, 30000000 },
	{ THP_INFO_ADDR,    64,              30000000 },
	{ THP_INFO_ADDR,    THP_INFO_MAX,    15000000 },
	{ THP_INFO_ADDR,    THP_INFO_MAX,     6000000 },
	{ THP_INFO_ADDR,    THP_INFO_MAX,     1000000 },
	{ THP_VERSION_ADDR, THP_VERSION_LEN,  1000000 },
	{ THP_INFO_ADDR,    THP_INFO_MAX,     1000000 },
	{ THP_INFO_ADDR,    THP_INFO_MAX,     6000000 },
	{ THP_INFO_ADDR,    THP_INFO_MAX,    15000000 },
	{ THP_INFO_ADDR,    THP_INFO_MAX,    30000000 },
};
#define THP_PROBE_COUNT (sizeof(thp_probe_cases) / sizeof(thp_probe_cases[0]))
#endif

static inline unsigned int thp_le16(const u8 *p)
{
	return p[0] | (p[1] << 8);
}

static inline u32 thp_le32(const u8 *p)
{
	return thp_le16(p) | ((u32)thp_le16(p + 2) << 16);
}

static inline bool thp_sum16(const u8 *p, size_t len)
{
	unsigned int sum = 0;
	size_t i;

	for (i = 0; i < len - 2; i++)
		sum += p[i];
	return (sum & 0xffff) == thp_le16(p + len - 2);
}

static inline void thp_prepare_read(u8 *tx, u32 addr, size_t n)
{
	memset(tx, 0xff, n);
	tx[0] = 0xf1;
	tx[1] = addr >> 24;
	tx[2] = addr >> 16;
	tx[3] = addr >> 8;
	tx[4] = addr;
}

static inline bool thp_version_valid(const u8 *p, size_t n)
{
	return n == THP_VERSION_LEN && !memcmp(p + 10, "9976N", 5) &&
	       thp_sum16(p, n);
}

static inline bool thp_parse_info(const u8 *p, size_t n, struct thp_info *out)
{
	const u8 *table = NULL, *frame = NULL;
	size_t i, off, end;
	struct thp_info info;

	if (n < 14)
		return false;
	end = thp_le16(p);
	if (end < 14 || end > n || end > THP_INFO_MAX || !thp_sum16(p, end))
		return false;
	end -= 2;

	if (p[3] == 2) {
		/* The original AFE keeps command/buffer and frame info in separate TLVs. */
		for (off = 12; off < end; off += p[off]) {
			size_t len = p[off];

			if (len < 4 || len > end - off)
				return false;
			switch (thp_le32(p + off) >> 20) {
			case 0x078:
				if (len < 28 || table)
					return false;
				table = p + off + 4;
				break;
			case 0x0a0:
				if (len < 8 || frame)
					return false;
				frame = p + off + 4;
				break;
			}
		}
	} else if (p[3] == 1) {
		for (i = 0, off = 32; i < 5; i++) {
			if (off >= end || p[off] > 8)
				return false;
			off += 1 + 2 * p[off];
		}
		if (off > end || end - off < 28)
			return false;
		table = p + off;
		frame = table + 24;
	}
	if (!table || !frame)
		return false;

	info.command = thp_le32(table);
	info.config = thp_le32(table + 18);
	info.config_max = thp_le16(table + 22);
	info.frame = thp_le32(frame);
	if (!info.frame || info.frame == (u32)-1 ||
	    info.frame + THP_FRAME_MAX < info.frame)
		return false;
	*out = info;
	return true;
}

static inline unsigned int thp_frame_length(const u8 *p, size_t n)
{
	unsigned int len;

	if (n < THP_FRAME_HEAD || !thp_sum16(p, THP_FRAME_HEAD))
		return 0;
	len = thp_le16(p + 3);
	return len >= THP_FRAME_HEAD + 6 && len <= THP_FRAME_MAX ? len : 0;
}

static inline bool thp_frame_complete(const u8 *p, size_t n)
{
	unsigned int len = thp_frame_length(p, n);

	return len && len == n && thp_le16(p + 1) == thp_le16(p + len - 6);
}

#endif
