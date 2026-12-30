/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef WUJI_STOCK_H
#define WUJI_STOCK_H

#include <linux/types.h>

struct device;
struct input_dev;
struct wuji_stock;

struct wuji_stock *wuji_stock_register(struct device *dev, struct input_dev *input);
void wuji_stock_start(struct wuji_stock *stock, const u8 *version, const u8 *info);
void wuji_stock_stop(struct wuji_stock *stock);
bool wuji_stock_frame(struct wuji_stock *stock, const u8 *frame, bool native_busy);

#endif
