/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef WUJI_TSA_REPORT_H
#define WUJI_TSA_REPORT_H
#include "capture-wire.h"
#include "touch-type-b.h"

#define TSA_FINGER_COUNT 9001U
#define TSA_SLOT_SELECT 9002U
#define TSA_POSITION_X 0x0100232cU
#define TSA_POSITION_Y 0x0100232dU
#define TSA_PEN_SLOT 0x80U

/* Decode complete finger reports; the pen has a separate slot and limits. */
static inline int tsa_fingers(const u8 *p, size_t len, struct wuji_point *points)
{
	struct wuji_point parsed[WUJI_MT_SLOTS] = {0};
	unsigned int fields[WUJI_MT_SLOTS] = {0};
	unsigned int slot = TSA_PEN_SLOT, count = 0, i;
	int expected = -1;

	while (len) {
		u32 tag, size;

		if (len < 8)
			return -1;
		tag = thp_le32(p);
		size = thp_le32(p + 4);
		p += 8;
		len -= 8;
		if (size > len)
			return -1;
		switch (tag) {
		case TSA_FINGER_COUNT:
			if (size != 1 || expected >= 0 || p[0] > WUJI_MT_SLOTS)
				return -1;
			expected = p[0];
			break;
		case TSA_SLOT_SELECT:
			if (size != 1)
				return -1;
			slot = p[0];
			if (slot == TSA_PEN_SLOT)
				break;
			if (slot >= WUJI_MT_SLOTS || parsed[slot].active)
				return -1;
			parsed[slot].active = true;
			count++;
			break;
		case TSA_POSITION_X:
		case TSA_POSITION_Y:
			if (size != 2)
				return -1;
			if (slot == TSA_PEN_SLOT)
				break;
			if (tag == TSA_POSITION_X) {
				if ((fields[slot] & 1) || thp_le16(p) > WUJI_MT_X_MAX)
					return -1;
				parsed[slot].x = thp_le16(p);
				fields[slot] |= 1;
			} else {
				if ((fields[slot] & 2) || thp_le16(p) > WUJI_MT_Y_MAX)
					return -1;
				parsed[slot].y = thp_le16(p);
				fields[slot] |= 2;
			}
			break;
		}
		p += size;
		len -= size;
	}
	if (expected < 0 || count != (unsigned int)expected)
		return -1;
	for (i = 0; i < WUJI_MT_SLOTS; i++)
		if (parsed[i].active && fields[i] != 3)
			return -1;
	memcpy(points, parsed, sizeof(parsed));
	return count;
}
#endif
