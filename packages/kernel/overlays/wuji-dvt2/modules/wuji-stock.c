// SPDX-License-Identifier: GPL-2.0-only
#include <linux/compat.h>
#include <linux/device.h>
#include <linux/fs.h>
#include <linux/ioctl.h>
#include <linux/input/mt.h>
#include <linux/workqueue.h>
#include <linux/jiffies.h>
#include <linux/kref.h>
#include <linux/ktime.h>
#include <linux/miscdevice.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/slab.h>
#include <linux/spi/spi.h>
#include <linux/uaccess.h>
#include <linux/wait.h>

#include "wuji-gt9976n-thp.h"
#include "wuji-stock.h"
#include "wuji-stock-report.h"

#define WUJI_STOCK_REPORT _IOW('W', 2, struct wuji_stock_report)

#define WUJI_STOCK_CLAIM _IO('W', 0)
#define WUJI_STOCK_REGION _IOW('W', 1, __u32)
#define WUJI_STOCK_COMMAND_ADDR 0x10274
#define WUJI_STOCK_TIMEOUT_MS 100
#define WUJI_STOCK_QUEUE_DEPTH 8
#define WUJI_STOCK_METADATA_SIZE (THP_VERSION_LEN + THP_INFO_MAX)

struct wuji_stock_header {
	__le32 sequence;
	__le32 length;
	__le64 timestamp_ns;
};

struct wuji_stock_frame {
	struct wuji_stock_header header;
	u8 bytes[WUJI_FRAME_SIZE];
};

struct wuji_stock {
	struct miscdevice misc;
	struct kref refs;
	struct mutex lock;
	wait_queue_head_t wait;
	struct {
		struct wuji_stock_header header;
		u8 bytes[WUJI_STOCK_METADATA_SIZE];
	} metadata;
	struct wuji_stock_frame queue[WUJI_STOCK_QUEUE_DEPTH];
	unsigned int queue_head, queue_count;
	u32 sequence, command_addr;
	unsigned long consumed, reported;
	struct input_dev *input;
	struct delayed_work expiry;
	u32 pending;
	bool touching;
	bool online, dead, opened, live, claimed;
	bool metadata_pending, native_busy, sent_region;
};

static void wuji_stock_free(struct kref *refs)
{
	kvfree(container_of(refs, struct wuji_stock, refs));
}

/* Slots have already been paired by TSA. Never assign them again based on
 * distance. INPUT_MT_DROP_UNUSED releases any slot absent in this snapshot.
 * The stock lock serializes reports, timeout, disconnect and handback.
 */
static void wuji_stock_emit(struct wuji_stock *stock, const struct wuji_stock_report *r)
{
	struct input_dev *input = stock->input;
	unsigned int mask = r ? r->active : 0;
	unsigned int i;

	if (!mask && !stock->touching)
		return;
	for (i = 0; i < WUJI_SLOTS; i++) {
		if (!(mask & BIT(i)))
			continue;
		input_mt_slot(input, i);
		input_mt_report_slot_state(input, MT_TOOL_FINGER, true);
		input_report_abs(input, ABS_MT_POSITION_X, r->pos[i].x);
		input_report_abs(input, ABS_MT_POSITION_Y, r->pos[i].y);
	}
	input_mt_sync_frame(input);
	input_sync(input);
	if (mask && !stock->touching)
		mod_delayed_work(system_wq, &stock->expiry, msecs_to_jiffies(WUJI_STOCK_TIMEOUT_MS));
	stock->touching = mask != 0;
}

static void wuji_stock_disconnect(struct wuji_stock *stock)
{
	if (stock->claimed)
		wuji_stock_emit(stock, NULL);
	stock->pending = 0;
	stock->claimed = false;
	/* A native IRQ may report immediately after seeing live == false. */
	smp_store_release(&stock->live, false);
	wake_up_interruptible(&stock->wait);
}

static void wuji_stock_expire(struct work_struct *work)
{
	struct wuji_stock *stock = container_of(to_delayed_work(work), struct wuji_stock, expiry);
	unsigned long now, expires;

	mutex_lock(&stock->lock);
	if (stock->touching) {
		now = jiffies;
		expires = stock->reported + msecs_to_jiffies(WUJI_STOCK_TIMEOUT_MS);
		if (time_before(now, expires))
			mod_delayed_work(system_wq, &stock->expiry, expires - now);
		else
			wuji_stock_disconnect(stock);
	}
	mutex_unlock(&stock->lock);
}

static int wuji_stock_open(struct inode *inode, struct file *file)
{
	struct wuji_stock *stock = container_of(file->private_data, struct wuji_stock, misc);
	int ret = 0;

	if (file->f_mode & FMODE_WRITE)
		return -EACCES;

	mutex_lock(&stock->lock);
	if (stock->dead) {
		ret = -ENODEV;
	} else if (stock->opened) {
		ret = -EBUSY;
	} else if (!stock->online) {
		ret = -EAGAIN;
	} else {
		kref_get(&stock->refs);
		file->private_data = stock;
		stock->opened = true;
		stock->metadata.header.timestamp_ns = cpu_to_le64(ktime_get_ns());
		stock->sequence = 0;
		WRITE_ONCE(stock->metadata_pending, true);
		stock->consumed = 0;
		stock->pending = 0;
		stock->native_busy = true;
		stock->queue_head = 0;
		WRITE_ONCE(stock->queue_count, 0);
		WRITE_ONCE(stock->live, true);
	}
	mutex_unlock(&stock->lock);
	return ret ? ret : nonseekable_open(inode, file);
}

static int wuji_stock_release(struct inode *inode, struct file *file)
{
	struct wuji_stock *stock = file->private_data;

	mutex_lock(&stock->lock);
	wuji_stock_disconnect(stock);
	stock->opened = false;
	mutex_unlock(&stock->lock);
	kref_put(&stock->refs, wuji_stock_free);
	return 0;
}

static ssize_t wuji_stock_read(struct file *file, char __user *buf,
			       size_t count, loff_t *pos)
{
	struct wuji_stock *stock = file->private_data;
	const struct wuji_stock_header *header;
	ssize_t ret;

	ret = wait_event_interruptible_timeout(stock->wait, !READ_ONCE(stock->live) ||
					      READ_ONCE(stock->metadata_pending) ||
					      READ_ONCE(stock->queue_count),
					      msecs_to_jiffies(WUJI_STOCK_TIMEOUT_MS));
	if (ret <= 0)
		return ret ? ret : -ETIMEDOUT;

	mutex_lock(&stock->lock);
	if (!stock->live) {
		ret = -EPIPE;
		goto unlock;
	}
	if (stock->metadata_pending) {
		header = &stock->metadata.header;
	} else if (stock->queue_count) {
		header = &stock->queue[stock->queue_head].header;
	} else {
		ret = -EAGAIN;
		goto unlock;
	}

	ret = sizeof(*header) + le32_to_cpu(header->length);
	if (count < ret) {
		ret = -EMSGSIZE;
	} else if (copy_to_user(buf, header, ret)) {
		ret = -EFAULT;
	} else if (stock->metadata_pending) {
		WRITE_ONCE(stock->metadata_pending, false);
	} else {
		stock->queue_head = (stock->queue_head + 1) % WUJI_STOCK_QUEUE_DEPTH;
		WRITE_ONCE(stock->queue_count, stock->queue_count - 1);
		stock->pending = le32_to_cpu(header->sequence);
		stock->sent_region = false;
		stock->consumed = jiffies;
	}

unlock:
	mutex_unlock(&stock->lock);
	return ret;
}

static int wuji_stock_set_region(struct wuji_stock *stock, __u32 region)
{
	struct spi_device *spi = to_spi_device(stock->misc.parent);
	/* This DVT2 profile takes a one-way 0x9c write at its command register. */
	const u8 command[] = {
		0xf0, 0, 1, 2, 0x74, 0, 0, 5, 0x9c, region, 0xa1 + region, 0,
	};
	struct spi_transfer transfer = { .len = sizeof(command) };
	int ret;

	if (stock->command_addr != WUJI_STOCK_COMMAND_ADDR)
		return -EOPNOTSUPP;

	transfer.tx_buf = kmemdup(command, sizeof(command), GFP_KERNEL);
	if (!transfer.tx_buf)
		return -ENOMEM;
	ret = spi_sync_transfer(spi, &transfer, 1);
	kfree(transfer.tx_buf);
	return ret;
}

static long wuji_stock_ioctl(struct file *file, unsigned int cmd, unsigned long arg)
{
	struct wuji_stock *stock = file->private_data;
	struct wuji_stock_report report;
	__u32 region = 0;
	long ret = 0;

	if (cmd == WUJI_STOCK_REPORT) {
		if (copy_from_user(&report, (void __user *)arg, sizeof(report)))
			return -EFAULT;
		if (!wuji_stock_valid(&report))
			return -EINVAL;
	} else if (cmd == WUJI_STOCK_REGION) {
		if (get_user(region, (__u32 __user *)arg))
			return -EFAULT;
		if (region != 0 && region != 1 && region != 3)
			return -EINVAL;
	} else if (cmd != WUJI_STOCK_CLAIM) {
		return -ENOTTY;
	}

	mutex_lock(&stock->lock);
	if (!stock->live)
		ret = -EPIPE;
	else if (!stock->consumed || stock->metadata_pending ||
		 time_after_eq(jiffies, stock->consumed + msecs_to_jiffies(WUJI_STOCK_TIMEOUT_MS)))
		ret = -EAGAIN;
	else if (cmd == WUJI_STOCK_REGION) {
		if (!stock->pending || stock->sent_region) {
			ret = -ESTALE;
		} else {
			stock->sent_region = true;
			ret = wuji_stock_set_region(stock, region);
		}
	} else if (cmd == WUJI_STOCK_REPORT) {
		if (!stock->claimed || report.sequence != stock->pending)
			ret = -ESTALE;
		else {
			stock->pending = 0;
			stock->reported = jiffies;
			wuji_stock_emit(stock, &report);
		}
	} else if (stock->native_busy || !stock->pending || stock->claimed) {
		ret = -EAGAIN;
	} else {
		stock->pending = 0;
		stock->reported = jiffies;
		stock->claimed = true;
	}
	mutex_unlock(&stock->lock);
	return ret;
}

static const struct file_operations wuji_stock_fops = {
	.owner = THIS_MODULE,
	.open = wuji_stock_open,
	.release = wuji_stock_release,
	.read = wuji_stock_read,
	.unlocked_ioctl = wuji_stock_ioctl,
	.compat_ioctl = compat_ptr_ioctl,
};

static void wuji_stock_unregister(void *data)
{
	struct wuji_stock *stock = data;

	misc_deregister(&stock->misc);
	mutex_lock(&stock->lock);
	stock->dead = true;
	wuji_stock_disconnect(stock);
	mutex_unlock(&stock->lock);
	cancel_delayed_work_sync(&stock->expiry);
	kref_put(&stock->refs, wuji_stock_free);
}

struct wuji_stock *wuji_stock_register(struct device *dev, struct input_dev *input)
{
	struct wuji_stock *stock;
	int ret;

	stock = kvzalloc(sizeof(*stock), GFP_KERNEL);
	if (!stock)
		return ERR_PTR(-ENOMEM);
	static_assert(sizeof(struct wuji_stock_report) == 48);
	stock->input = input;
	INIT_DELAYED_WORK(&stock->expiry, wuji_stock_expire);
	mutex_init(&stock->lock);
	init_waitqueue_head(&stock->wait);
	kref_init(&stock->refs);
	stock->metadata.header.length = cpu_to_le32(WUJI_STOCK_METADATA_SIZE);
	stock->misc = (struct miscdevice) {
		.minor = MISC_DYNAMIC_MINOR,
		.name = "wuji-stock-capture",
		.fops = &wuji_stock_fops,
		.parent = dev,
		.mode = 0400,
	};
	ret = misc_register(&stock->misc);
	if (ret) {
		kvfree(stock);
		return ERR_PTR(ret);
	}
	ret = devm_add_action_or_reset(dev, wuji_stock_unregister, stock);
	return ret ? ERR_PTR(ret) : stock;
}

void wuji_stock_start(struct wuji_stock *stock, const u8 *version, const u8 *info)
{
	struct thp_info profile;

	if (!stock)
		return;

	mutex_lock(&stock->lock);
	memcpy(stock->metadata.bytes, version, THP_VERSION_LEN);
	memcpy(stock->metadata.bytes + THP_VERSION_LEN, info, THP_INFO_MAX);
	stock->command_addr = thp_parse_info(info, THP_INFO_MAX, &profile) ? profile.command : 0;
	stock->online = true;
	mutex_unlock(&stock->lock);
}

void wuji_stock_stop(struct wuji_stock *stock)
{
	if (!stock)
		return;

	mutex_lock(&stock->lock);
	stock->online = false;
	wuji_stock_disconnect(stock);
	mutex_unlock(&stock->lock);
}

bool wuji_stock_frame(struct wuji_stock *stock, const u8 *frame, bool native_busy)
{
	struct wuji_stock_frame *record;
	unsigned int count, tail;
	bool claimed = false;

	if (!stock || !smp_load_acquire(&stock->live))
		return false;

	mutex_lock(&stock->lock);
	if (!stock->live)
		goto unlock;
	if (stock->claimed &&
	    time_after_eq(jiffies, stock->reported + msecs_to_jiffies(WUJI_STOCK_TIMEOUT_MS))) {
		wuji_stock_disconnect(stock);
		goto unlock;
	}
	stock->native_busy = native_busy;
	count = stock->queue_count;
	if (count == WUJI_STOCK_QUEUE_DEPTH) {
		wuji_stock_disconnect(stock);
		goto unlock;
	}

	/* While userspace initializes TSA it needs only the latest sample.
	 * Once it reads that first frame, every frame must arrive in order.
	 */
	if (!stock->consumed)
		count = 0;
	tail = (stock->queue_head + count) % WUJI_STOCK_QUEUE_DEPTH;
	record = &stock->queue[tail];
	record->header.sequence = cpu_to_le32(++stock->sequence);
	record->header.length = cpu_to_le32(WUJI_FRAME_SIZE);
	record->header.timestamp_ns = cpu_to_le64(ktime_get_ns());
	memcpy(record->bytes, frame, WUJI_FRAME_SIZE);
	WRITE_ONCE(stock->queue_count, count + 1);
	claimed = stock->claimed;
	wake_up_interruptible(&stock->wait);

unlock:
	mutex_unlock(&stock->lock);
	return claimed;
}
