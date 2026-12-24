// SPDX-License-Identifier: GPL-2.0-only
#include <linux/delay.h>
#include <linux/fs.h>
#include <linux/gpio/consumer.h>
#include <linux/interrupt.h>
#include <linux/kref.h>
#include <linux/miscdevice.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/pinctrl/consumer.h>
#include <linux/regulator/consumer.h>
#include <linux/slab.h>
#include <linux/spi/spi.h>
#include <linux/uaccess.h>
#include <linux/wait.h>

#define WUJI_CAPTURE_PROBE_CASES
#include "capture-wire.h"

static bool capabilities_only;
module_param(capabilities_only, bool, 0400);
MODULE_PARM_DESC(capabilities_only, "Run a capped register-read matrix without enabling the touch IRQ");
static bool metadata_only;
module_param(metadata_only, bool, 0400);
MODULE_PARM_DESC(metadata_only, "Test the capture handshake without enabling the touch IRQ");

struct probe_result {
	__le32 addr;
	__le32 speed_hz;
	__le32 status;
	__le32 length;
	u8 data[];
};

struct capture_record {
	__le32 sequence;
	__le32 length;
	__le64 timestamp_ns;
	u8 data[THP_FRAME_MAX];
};

struct wuji_capture {
	struct spi_device *spi;
	struct gpio_desc *reset;
	struct regulator *iovdd;
	struct pinctrl *pins;
	struct pinctrl_state *avdd_on;
	struct pinctrl_state *avdd_off;
	struct miscdevice misc;
	struct kref refs;
	struct mutex control;
	struct mutex frames;
	wait_queue_head_t waiting;
	bool dead;
	bool active;
	bool metadata_pending;
	unsigned int pending;
	unsigned int sequence;
	u32 frame_addr;
	u8 *tx;
	u8 *rx;
	struct capture_record metadata;
	struct capture_record frame;
};

static int thp_spi_read_at(struct wuji_capture *c, u32 addr, unsigned int len,
			   u32 speed_hz)
{
	struct spi_transfer transfer = {
		.tx_buf = c->tx,
		.rx_buf = c->rx,
		.len = THP_SPI_PREFIX + len,
		.speed_hz = speed_hz,
	};

	if (len > THP_FRAME_MAX || transfer.len > spi_max_transfer_size(c->spi))
		return -EMSGSIZE;
	thp_prepare_read(c->tx, addr, transfer.len);
	return spi_sync_transfer(c->spi, &transfer, 1);
}

static int thp_spi_read(struct wuji_capture *c, u32 addr, unsigned int len)
{
	return thp_spi_read_at(c, addr, len, 0);
}

static irqreturn_t thp_read_irq(int irq, void *data)
{
	struct wuji_capture *c = data;
	const u8 *bytes = c->rx + THP_SPI_PREFIX;
	unsigned int len;
	int ret;
	u64 timestamp = ktime_get_ns();

	c->sequence++;
	if (!c->sequence)
		c->sequence++;
	ret = thp_spi_read(c, c->frame_addr, THP_FRAME_HEAD);
	if (ret)
		goto error;
	len = thp_frame_length(bytes, THP_FRAME_HEAD);
	if (!len) {
		ret = -EBADMSG;
		goto error;
	}
	ret = thp_spi_read(c, c->frame_addr, len);
	if (ret)
		goto error;
	if (!thp_frame_complete(bytes, len)) {
		ret = -EBADMSG;
		goto error;
	}
	mutex_lock(&c->frames);
	c->frame.sequence = cpu_to_le32(c->sequence);
	c->frame.timestamp_ns = cpu_to_le64(timestamp);
	c->frame.length = cpu_to_le32(len);
	memcpy(c->frame.data, bytes, len);
	WRITE_ONCE(c->pending, len);
	mutex_unlock(&c->frames);
	wake_up_interruptible(&c->waiting);
	return IRQ_HANDLED;

error:
	dev_warn_ratelimited(&c->spi->dev, "THP frame %u: %d\n", c->sequence, ret);
	return IRQ_HANDLED;
}

static void thp_power_off(struct wuji_capture *c)
{
	int ret;

	gpiod_set_value_cansleep(c->reset, 1);
	usleep_range(2000, 2100);
	ret = pinctrl_select_state(c->pins, c->avdd_off);
	if (ret)
		dev_err(&c->spi->dev, "could not disable AVDD: %d\n", ret);
	usleep_range(500, 510);
	ret = regulator_disable(c->iovdd);
	if (ret)
		dev_err(&c->spi->dev, "could not disable IOVDD: %d\n", ret);
	msleep(10);
}

static int thp_power_on(struct wuji_capture *c)
{
	int ret;

	ret = gpiod_direction_output(c->reset, 1);
	if (ret)
		return ret;
	ret = regulator_enable(c->iovdd);
	if (ret)
		return ret;
	usleep_range(500, 510);
	ret = pinctrl_select_state(c->pins, c->avdd_on);
	if (ret)
		goto power_off;
	usleep_range(15000, 15100);
	gpiod_set_value_cansleep(c->reset, 0);
	msleep(100);
	return 0;

power_off:
	thp_power_off(c);
	return ret;
}

static int thp_measure_capabilities(struct wuji_capture *c)
{
	const u8 *bytes = c->rx + THP_SPI_PREFIX;
	__le32 count = cpu_to_le32(THP_PROBE_COUNT);
	unsigned int i;
	u8 *out = c->metadata.data;
	int ret;

	BUILD_BUG_ON(12 + THP_PROBE_COUNT * (sizeof(struct probe_result) + THP_INFO_MAX) >
		     THP_FRAME_MAX);
	ret = thp_power_on(c);
	if (ret)
		return ret;
	memcpy(out, "WUJICAP1", 8);
	out += 8;
	memcpy(out, &count, sizeof(count));
	out += sizeof(count);
	for (i = 0; i < THP_PROBE_COUNT; i++) {
		const struct thp_probe_case *p = &thp_probe_cases[i];
		struct probe_result head = {
			.addr = cpu_to_le32(p->addr),
			.speed_hz = cpu_to_le32(p->speed_hz),
		};

		ret = thp_spi_read_at(c, p->addr, p->len, p->speed_hz);
		head.status = cpu_to_le32(ret);
		head.length = cpu_to_le32(ret ? 0 : p->len);
		memcpy(out, &head, sizeof(head));
		out += sizeof(head);
		if (!ret) {
			memcpy(out, bytes, p->len);
			out += p->len;
			if (i == 0 && !thp_version_valid(bytes, p->len))
				break;
		} else if (i == 0) {
			break;
		}
		usleep_range(1800, 2000);
	}
	thp_power_off(c);
	if (i == 0)
		return ret ? ret : -ENODEV;
	c->metadata.sequence = 0;
	c->metadata.length = cpu_to_le32(out - c->metadata.data);
	c->metadata.timestamp_ns = cpu_to_le64(ktime_get_ns());
	c->metadata_pending = true;
	return 0;
}

static int thp_start(struct wuji_capture *c)
{
	const u8 *bytes = c->rx + THP_SPI_PREFIX;
	u8 *info_bytes = c->metadata.data + THP_VERSION_LEN;
	struct thp_info info, witness;
	unsigned int n, i;
	int ret;

	ret = thp_power_on(c);
	if (ret)
		return ret;
	ret = thp_spi_read(c, THP_VERSION_ADDR, THP_VERSION_LEN);
	if (ret)
		goto power_off;
	if (!thp_version_valid(bytes, THP_VERSION_LEN)) {
		ret = -ENODEV;
		goto power_off;
	}
	memcpy(c->metadata.data, bytes, THP_VERSION_LEN);
	/* A valid version can precede a stable capability table. No register writes. */
	for (i = 0; i < 6; i++) {
		ret = thp_spi_read(c, THP_INFO_ADDR, THP_INFO_MAX);
		if (!ret && thp_parse_info(bytes, THP_INFO_MAX, &info)) {
			n = thp_le16(bytes);
			memcpy(info_bytes, bytes, THP_INFO_MAX);
			ret = thp_spi_read(c, THP_INFO_ADDR, THP_INFO_MAX);
			if (!ret && thp_parse_info(bytes, THP_INFO_MAX, &witness) &&
			    !memcmp(bytes, info_bytes, n))
				break;
		}
		if (i < 5)
			msleep(20);
	}
	if (i == 6) {
		ret = -EBADMSG;
		goto power_off;
	}
	c->metadata.length = cpu_to_le32(THP_VERSION_LEN + THP_INFO_MAX);
	c->metadata.timestamp_ns = cpu_to_le64(ktime_get_ns());
	WRITE_ONCE(c->pending, 0);
	c->metadata_pending = true;
	c->frame_addr = info.frame;
	c->sequence = 0;
	if (metadata_only) {
		thp_power_off(c);
		return 0;
	}
	c->active = true;
	enable_irq(c->spi->irq);
	return 0;

power_off:
	thp_power_off(c);
	return ret;
}

static void thp_stop(struct wuji_capture *c)
{
	disable_irq(c->spi->irq);
	thp_power_off(c);
	c->active = false;
}

static void thp_free(struct kref *ref)
{
	kfree(container_of(ref, struct wuji_capture, refs));
}

static void thp_put(void *data)
{
	struct wuji_capture *c = data;

	kref_put(&c->refs, thp_free);
}

static int thp_open(struct inode *inode, struct file *file)
{
	struct wuji_capture *c = container_of(file->private_data, struct wuji_capture, misc);
	int ret;

	if (file->f_mode & FMODE_WRITE)
		return -EACCES;
	mutex_lock(&c->control);
	if (c->dead)
		ret = -ENODEV;
	else if (c->active || ((metadata_only || capabilities_only) && c->metadata_pending))
		ret = -EBUSY;
	else if (capabilities_only)
		ret = thp_measure_capabilities(c);
	else
		ret = thp_start(c);
	if (!ret) {
		kref_get(&c->refs);
		file->private_data = c;
	}
	mutex_unlock(&c->control);
	return ret ? ret : nonseekable_open(inode, file);
}

static int thp_release(struct inode *inode, struct file *file)
{
	struct wuji_capture *c = file->private_data;

	mutex_lock(&c->control);
	if (c->active)
		thp_stop(c);
	if (metadata_only || capabilities_only)
		c->metadata_pending = false;
	mutex_unlock(&c->control);
	thp_put(c);
	return 0;
}

static ssize_t thp_read_capabilities(struct wuji_capture *c, char __user *buf,
				     size_t count, loff_t *pos)
{
	size_t size;
	ssize_t ret;

	if (mutex_lock_interruptible(&c->control))
		return -ERESTARTSYS;
	if (c->dead) {
		ret = -ENODEV;
	} else if (*pos) {
		ret = 0;
	} else {
		size = offsetof(struct capture_record, data) + le32_to_cpu(c->metadata.length);
		if (count < size)
			ret = -EMSGSIZE;
		else if (copy_to_user(buf, &c->metadata, size))
			ret = -EFAULT;
		else {
			*pos = size;
			ret = size;
		}
	}
	mutex_unlock(&c->control);
	return ret;
}

static ssize_t thp_read(struct file *file, char __user *buf, size_t count, loff_t *pos)
{
	struct wuji_capture *c = file->private_data;
	const struct capture_record *rec;
	ssize_t ret;
	size_t len;

	if (!count)
		return 0;
	if (metadata_only || capabilities_only)
		return thp_read_capabilities(c, buf, count, pos);
	for (;;) {
		if (mutex_lock_interruptible(&c->frames))
			return -ERESTARTSYS;
		if (READ_ONCE(c->dead)) {
			ret = -ENODEV;
			goto out;
		}
		if (c->metadata_pending || c->pending)
			break;
		mutex_unlock(&c->frames);
		if (file->f_flags & O_NONBLOCK)
			return -EAGAIN;
		ret = wait_event_interruptible_timeout(c->waiting,
				READ_ONCE(c->pending) || READ_ONCE(c->dead), HZ);
		if (ret <= 0)
			return ret ? ret : -ETIMEDOUT;
	}
	rec = c->metadata_pending ? &c->metadata : &c->frame;
	len = offsetof(struct capture_record, data) + le32_to_cpu(rec->length);
	if (count < len) {
		ret = -EMSGSIZE;
		goto out;
	}
	if (copy_to_user(buf, rec, len)) {
		ret = -EFAULT;
		goto out;
	}
	if (c->metadata_pending)
		c->metadata_pending = false;
	else
		WRITE_ONCE(c->pending, 0);
	ret = len;
out:
	mutex_unlock(&c->frames);
	return ret;
}

static const struct file_operations thp_fops = {
	.owner = THIS_MODULE,
	.open = thp_open,
	.release = thp_release,
	.read = thp_read,
};

static int thp_probe(struct spi_device *spi)
{
	struct device *dev = &spi->dev;
	struct wuji_capture *c;
	int ret;

	if (metadata_only && capabilities_only)
		return -EINVAL;
	if (!of_machine_is_compatible("lenovo,wuji") || spi->irq <= 0 ||
	    spi_get_chipselect(spi, 0) || spi->mode != SPI_MODE_0 ||
	    spi->max_speed_hz != 30000000)
		return -ENODEV;
	c = kzalloc(sizeof(*c), GFP_KERNEL);
	if (!c)
		return -ENOMEM;
	kref_init(&c->refs);
	ret = devm_add_action_or_reset(dev, thp_put, c);
	if (ret)
		return ret;
	c->spi = spi;
	mutex_init(&c->control);
	mutex_init(&c->frames);
	init_waitqueue_head(&c->waiting);
	c->tx = devm_kmalloc(dev, THP_FRAME_MAX + THP_SPI_PREFIX, GFP_KERNEL);
	c->rx = devm_kmalloc(dev, THP_FRAME_MAX + THP_SPI_PREFIX, GFP_KERNEL);
	if (!c->tx || !c->rx)
		return -ENOMEM;
	c->reset = devm_gpiod_get(dev, "reset", GPIOD_ASIS);
	if (IS_ERR(c->reset))
		return dev_err_probe(dev, PTR_ERR(c->reset), "reset GPIO\n");
	if (!gpiod_is_active_low(c->reset))
		return -EINVAL;
	c->iovdd = devm_regulator_get(dev, "iovdd");
	if (IS_ERR(c->iovdd))
		return dev_err_probe(dev, PTR_ERR(c->iovdd), "IOVDD\n");
	ret = regulator_get_voltage(c->iovdd);
	if (ret != 1800000)
		return dev_err_probe(dev, ret < 0 ? ret : -EINVAL, "expected 1.8 V IOVDD\n");
	c->pins = devm_pinctrl_get(dev);
	if (IS_ERR(c->pins))
		return dev_err_probe(dev, PTR_ERR(c->pins), "PMIC AVDD pinctrl\n");
	c->avdd_on = pinctrl_lookup_state(c->pins, "avdd-on");
	c->avdd_off = pinctrl_lookup_state(c->pins, "avdd-off");
	if (IS_ERR(c->avdd_on) || IS_ERR(c->avdd_off))
		return dev_err_probe(dev, -EINVAL, "PMIC AVDD states\n");
	spi->bits_per_word = 8;
	ret = spi_setup(spi);
	if (ret)
		return dev_err_probe(dev, ret, "8-bit SPI mode 0\n");
	ret = devm_request_threaded_irq(dev, spi->irq, NULL, thp_read_irq,
				       IRQF_ONESHOT | IRQF_NO_AUTOEN, dev_name(dev), c);
	if (ret)
		return dev_err_probe(dev, ret, "touch IRQ\n");
	c->misc = (struct miscdevice) {
		.minor = MISC_DYNAMIC_MINOR,
		.name = capabilities_only ? "wuji-thp-capabilities" : "wuji-thp-capture",
		.fops = &thp_fops,
		.parent = dev,
		.mode = 0400,
	};
	spi_set_drvdata(spi, c);
	return misc_register(&c->misc);
}

static void thp_remove(struct spi_device *spi)
{
	struct wuji_capture *c = spi_get_drvdata(spi);

	misc_deregister(&c->misc);
	mutex_lock(&c->control);
	WRITE_ONCE(c->dead, true);
	if (c->active)
		thp_stop(c);
	mutex_unlock(&c->control);
	wake_up_interruptible(&c->waiting);
}

static const struct of_device_id thp_of_match[] = {
	{ .compatible = "lenovo,tb324zc-gt9976n-thp" },
	{ }
};
MODULE_DEVICE_TABLE(of, thp_of_match);

static struct spi_driver thp_driver = {
	.driver = {
		.name = "wuji-thp-capture",
		.of_match_table = thp_of_match,
		.suppress_bind_attrs = true,
	},
	.probe = thp_probe,
	.remove = thp_remove,
};
module_spi_driver(thp_driver);

MODULE_DESCRIPTION("Lenovo TB324ZC GT9976N THP read-only capture");
MODULE_LICENSE("GPL");
