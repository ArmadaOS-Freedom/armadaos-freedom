// SPDX-License-Identifier: GPL-2.0-only
#include <drm/drm_panel.h>
#include <linux/delay.h>
#include <linux/gpio/consumer.h>
#include <linux/input/mt.h>
#include <linux/interrupt.h>
#include <linux/jiffies.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/pinctrl/consumer.h>
#include <linux/pm.h>
#include <linux/regulator/consumer.h>
#include <linux/slab.h>
#include <linux/spi/spi.h>
#include <linux/workqueue.h>

#include "wuji-gt9976n-thp.h"

#define WUJI_NO_FRAME_MS 100
#define WUJI_DISCONTINUITY 12
#define WUJI_RESUME_QUIET 3
#define WUJI_RESUME_SKIP 8
#define WUJI_TRACK_LIMIT 1600

struct wuji_touch {
	struct spi_device *spi;
	struct input_dev *input;
	struct gpio_desc *reset;
	struct regulator *iovdd;
	struct pinctrl *pins;
	struct pinctrl_state *avdd_on, *avdd_off;
	struct drm_panel_follower follower;
	struct mutex control;
	struct mutex report;
	struct delayed_work start;
	struct delayed_work release;
	struct wuji_thp *thp;
	u8 *tx, *rx;
	unsigned long last_good;
	u16 sequence;
	unsigned int quiet, settle;
	bool panel_on, suspended, active;
	bool have_sequence, touching;
};

static int wuji_read(struct wuji_touch *t, u32 addr, unsigned int n)
{
	struct spi_transfer xfer = {
		.tx_buf = t->tx,
		.rx_buf = t->rx,
		.len = THP_SPI_PREFIX + n,
	};

	thp_prepare_read(t->tx, addr, xfer.len);
	return spi_sync_transfer(t->spi, &xfer, 1);
}

/* An unbalanced input_mt_assign_slots() matrix can leave several negative
 * entries for the same row or column. At finger down/up that can transfer
 * an existing tracking ID to a new, distant finger. Prefer the unambiguous
 * mutual nearest pairs when they cover the whole smaller set. Leave ties,
 * simultaneous replacement and normal motion to the input core.
 */
static bool wuji_match_change(struct input_dev *input, int *slots,
			      const struct input_mt_pos *p, int n)
{
	const struct input_mt *mt = input->mt;
	int old_to_new[WUJI_SLOTS], old_d[WUJI_SLOTS], new_d[WUJI_SLOTS];
	int active = 0, pairs = 0, i, j;

	for (i = 0; i < WUJI_SLOTS; i++) {
		if (input_mt_is_active(&mt->slots[i]))
			active++;
		old_d[i] = new_d[i] = WUJI_TRACK_LIMIT * WUJI_TRACK_LIMIT;
		old_to_new[i] = -1;
	}
	if (!active || active == n)
		return false;
	for (j = 0; j < n; j++)
		slots[j] = -1;

	for (i = 0; i < WUJI_SLOTS; i++) {
		const struct input_mt_slot *s = &mt->slots[i];

		if (!input_mt_is_active(s))
			continue;
		for (j = 0; j < n; j++) {
			int dx = input_mt_get_value(s, ABS_MT_POSITION_X) - p[j].x;
			int dy = input_mt_get_value(s, ABS_MT_POSITION_Y) - p[j].y;
			int d = dx * dx + dy * dy;

			if (d <= old_d[i]) {
				old_to_new[i] = d < old_d[i] ? j : -1;
				old_d[i] = d;
			}
			if (d <= new_d[j]) {
				slots[j] = d < new_d[j] ? i : -1;
				new_d[j] = d;
			}
		}
	}
	for (j = 0; j < n; j++) {
		i = slots[j];
		if (i >= 0 && old_to_new[i] == j)
			pairs++;
		else
			slots[j] = -1;
	}
	if (pairs != min(active, n))
		return false;

	for (j = 0, i = 0; j < n; j++) {
		if (slots[j] >= 0)
			continue;
		while (i < WUJI_SLOTS && input_mt_is_active(&mt->slots[i]))
			i++;
		if (i == WUJI_SLOTS)
			return false;
		slots[j] = i++;
	}
	return true;
}

static void wuji_report(struct wuji_touch *t, const struct wuji_finger *f, int n)
{
	struct input_mt_pos pos[WUJI_SLOTS];
	int slots[WUJI_SLOTS], i;

	if (!n && !t->touching)
		return;
	for (i = 0; i < n; i++)
		pos[i] = (struct input_mt_pos) { .x = f[i].x, .y = f[i].y };
	if (n && !wuji_match_change(t->input, slots, pos, n) &&
	    input_mt_assign_slots(t->input, slots, pos, n, WUJI_TRACK_LIMIT))
		return;
	for (i = 0; i < n; i++) {
		/* At full capacity, a new position may have to wait until this
		 * frame releases the unmatched previous contact.
		 */
		if (slots[i] < 0)
			continue;
		input_mt_slot(t->input, slots[i]);
		input_mt_report_slot_state(t->input, MT_TOOL_FINGER, true);
		input_report_abs(t->input, ABS_MT_POSITION_X, pos[i].x);
		input_report_abs(t->input, ABS_MT_POSITION_Y, pos[i].y);
	}
	input_mt_sync_frame(t->input);
	input_sync(t->input);
	t->touching = n != 0;
}

static void wuji_release_stale(struct work_struct *work)
{
	struct wuji_touch *t = container_of(to_delayed_work(work), struct wuji_touch, release);
	unsigned long expires;

	mutex_lock(&t->report);
	expires = t->last_good + msecs_to_jiffies(WUJI_NO_FRAME_MS);
	if (t->touching) {
		if (time_before(jiffies, expires)) {
			mod_delayed_work(system_wq, &t->release, expires - jiffies);
		} else {
			wuji_report(t, NULL, 0);
			t->have_sequence = false;
			t->thp->nlast = 0;
		}
	}
	mutex_unlock(&t->report);
}

static irqreturn_t wuji_irq(int irq, void *data)
{
	struct wuji_touch *t = data;
	const u8 *p = t->rx + THP_SPI_PREFIX;
	struct wuji_finger f[WUJI_SLOTS];
	u16 sequence, delta;
	int n;

	/* This board's confirmed profile has fixed-size frames. One SPI read,
	 * not a separate header transfer, narrows the window for a torn frame.
	 */
	if (wuji_read(t, WUJI_FRAME_ADDR, WUJI_FRAME_SIZE))
		return IRQ_HANDLED;
	sequence = thp_le16(p + 1);
	mutex_lock(&t->report);
	delta = sequence - t->sequence;
	if (t->have_sequence && !delta)
		goto out;
	if (t->settle) {
		t->settle--;
		goto out;
	}
	n = wuji_thp_decode(t->thp, p, WUJI_FRAME_SIZE, f);
	if (n < 0)
		goto out;
	if (t->have_sequence && delta > WUJI_DISCONTINUITY) {
		wuji_report(t, NULL, 0);
		t->thp->nlast = 0;
		n = 0;
	}
	t->sequence = sequence;
	t->have_sequence = true;
	t->last_good = jiffies;
	if (t->quiet < WUJI_RESUME_QUIET) {
		if (!t->thp->ready || t->thp->nlast)
			t->quiet = 0;
		else
			t->quiet++;
		goto out;
	}
	if (n && !t->touching)
		mod_delayed_work(system_wq, &t->release, msecs_to_jiffies(WUJI_NO_FRAME_MS));
	wuji_report(t, f, n);
out:
	mutex_unlock(&t->report);
	return IRQ_HANDLED;
}

static void wuji_power_off(struct wuji_touch *t)
{
	int ret;

	gpiod_set_value_cansleep(t->reset, 1);
	usleep_range(2000, 2100);
	ret = pinctrl_select_state(t->pins, t->avdd_off);
	if (ret)
		dev_err(&t->spi->dev, "cannot turn off AVDD: %d\n", ret);
	usleep_range(500, 510);
	ret = regulator_disable(t->iovdd);
	if (ret)
		dev_err(&t->spi->dev, "cannot turn off IOVDD: %d\n", ret);
	msleep(10);
}

static int wuji_power_on(struct wuji_touch *t)
{
	int ret;

	ret = gpiod_direction_output(t->reset, 1);
	if (ret)
		return ret;
	ret = regulator_enable(t->iovdd);
	if (ret)
		return ret;
	usleep_range(500, 510);
	ret = pinctrl_select_state(t->pins, t->avdd_on);
	if (ret)
		goto off;
	usleep_range(15000, 15100);
	gpiod_set_value_cansleep(t->reset, 0);
	msleep(100);
	return 0;
off:
	wuji_power_off(t);
	return ret;
}

static int wuji_start_locked(struct wuji_touch *t)
{
	const u8 *p = t->rx + THP_SPI_PREFIX;
	u8 version[THP_VERSION_LEN], witness[THP_INFO_MAX];
	unsigned int i, len;
	int ret;

	ret = wuji_power_on(t);
	if (ret)
		return ret;
	ret = wuji_read(t, THP_VERSION_ADDR, THP_VERSION_LEN);
	if (ret)
		goto off;
	memcpy(version, p, sizeof(version));
	for (i = 0; i < 6; i++) {
		if (!wuji_read(t, THP_INFO_ADDR, THP_INFO_MAX) && wuji_thp_profile(version, p)) {
			len = thp_le16(p);
			memcpy(witness, p, len);
			if (!wuji_read(t, THP_INFO_ADDR, THP_INFO_MAX) && !memcmp(witness, p, len))
				break;
		}
		msleep(20);
	}
	if (i == 6) {
		ret = -EBADMSG;
		goto off;
	}
	if (!t->thp->ready)
		memset(t->thp, 0, sizeof(*t->thp));
	t->have_sequence = false;
	t->quiet = 0;
	t->settle = t->thp->ready ? WUJI_RESUME_SKIP : 0;
	t->thp->nlast = 0;
	t->active = true;
	enable_irq(t->spi->irq);
	return 0;
off:
	wuji_power_off(t);
	return ret;
}

static void wuji_start_work(struct work_struct *work)
{
	struct wuji_touch *t = container_of(to_delayed_work(work), struct wuji_touch, start);
	int ret;

	mutex_lock(&t->control);
	if (t->panel_on && !t->suspended && !t->active) {
		ret = wuji_start_locked(t);
		if (ret)
			dev_err(&t->spi->dev, "GT9976N profile/start failed: %d\n", ret);
	}
	mutex_unlock(&t->control);
}

static void wuji_stop_locked(struct wuji_touch *t)
{
	if (!t->active)
		return;
	disable_irq(t->spi->irq);
	cancel_delayed_work_sync(&t->release);
	wuji_report(t, NULL, 0);
	wuji_power_off(t);
	t->active = false;
}

static int wuji_panel_enabled(struct drm_panel_follower *f)
{
	struct wuji_touch *t = container_of(f, struct wuji_touch, follower);

	mutex_lock(&t->control);
	t->panel_on = true;
	if (!t->suspended)
		mod_delayed_work(system_wq, &t->start, 0);
	mutex_unlock(&t->control);
	return 0;
}

static int wuji_panel_disabling(struct drm_panel_follower *f)
{
	struct wuji_touch *t = container_of(f, struct wuji_touch, follower);

	mutex_lock(&t->control);
	t->panel_on = false;
	wuji_stop_locked(t);
	mutex_unlock(&t->control);
	return 0;
}

static const struct drm_panel_follower_funcs wuji_panel_funcs = {
	.panel_enabled = wuji_panel_enabled,
	.panel_disabling = wuji_panel_disabling,
};

static int wuji_suspend(struct device *dev)
{
	struct wuji_touch *t = dev_get_drvdata(dev);

	mutex_lock(&t->control);
	t->suspended = true;
	wuji_stop_locked(t);
	mutex_unlock(&t->control);
	return 0;
}

static int wuji_resume(struct device *dev)
{
	struct wuji_touch *t = dev_get_drvdata(dev);

	mutex_lock(&t->control);
	t->suspended = false;
	if (t->panel_on)
		mod_delayed_work(system_wq, &t->start, 0);
	mutex_unlock(&t->control);
	return 0;
}

static DEFINE_SIMPLE_DEV_PM_OPS(wuji_pm_ops, wuji_suspend, wuji_resume);

static int wuji_probe(struct spi_device *spi)
{
	struct device *dev = &spi->dev;
	struct wuji_touch *t;
	int ret;

	if (!of_machine_is_compatible("lenovo,wuji") || spi->irq <= 0 ||
	    spi_get_chipselect(spi, 0) || spi->mode != SPI_MODE_0 ||
	    spi->max_speed_hz != 30000000 || !drm_is_panel_follower(dev))
		return -ENODEV;
	t = devm_kzalloc(dev, sizeof(*t), GFP_KERNEL);
	if (!t)
		return -ENOMEM;
	t->thp = devm_kzalloc(dev, sizeof(*t->thp), GFP_KERNEL);
	t->tx = devm_kmalloc(dev, THP_SPI_PREFIX + WUJI_FRAME_SIZE, GFP_KERNEL);
	t->rx = devm_kmalloc(dev, THP_SPI_PREFIX + WUJI_FRAME_SIZE, GFP_KERNEL);
	t->input = devm_input_allocate_device(dev);
	if (!t->thp || !t->tx || !t->rx || !t->input)
		return -ENOMEM;
	t->spi = spi;
	mutex_init(&t->control);
	mutex_init(&t->report);
	INIT_DELAYED_WORK(&t->start, wuji_start_work);
	INIT_DELAYED_WORK(&t->release, wuji_release_stale);
	spi_set_drvdata(spi, t);
	t->reset = devm_gpiod_get(dev, "reset", GPIOD_ASIS);
	if (IS_ERR(t->reset))
		return dev_err_probe(dev, PTR_ERR(t->reset), "reset GPIO\n");
	if (!gpiod_is_active_low(t->reset))
		return -EINVAL;
	t->iovdd = devm_regulator_get(dev, "iovdd");
	if (IS_ERR(t->iovdd))
		return dev_err_probe(dev, PTR_ERR(t->iovdd), "IOVDD\n");
	ret = regulator_get_voltage(t->iovdd);
	if (ret != 1800000)
		return dev_err_probe(dev, ret < 0 ? ret : -EINVAL, "expected 1.8 V IOVDD\n");
	t->pins = devm_pinctrl_get(dev);
	if (IS_ERR(t->pins))
		return dev_err_probe(dev, PTR_ERR(t->pins), "AVDD pinctrl\n");
	t->avdd_on = pinctrl_lookup_state(t->pins, "avdd-on");
	t->avdd_off = pinctrl_lookup_state(t->pins, "avdd-off");
	if (IS_ERR(t->avdd_on) || IS_ERR(t->avdd_off))
		return dev_err_probe(dev, -EINVAL, "AVDD states\n");
	spi->bits_per_word = 8;
	ret = spi_setup(spi);
	if (ret)
		return ret;
	if (spi_max_transfer_size(spi) < THP_SPI_PREFIX + WUJI_FRAME_SIZE)
		return -EMSGSIZE;
	ret = devm_request_threaded_irq(dev, spi->irq, NULL, wuji_irq,
				       IRQF_ONESHOT | IRQF_NO_AUTOEN, dev_name(dev), t);
	if (ret)
		return dev_err_probe(dev, ret, "touch IRQ\n");

	t->input->name = "Goodix GT9976N Wuji Touchscreen";
	t->input->phys = "input0";
	t->input->id.bustype = BUS_SPI;
	input_set_abs_params(t->input, ABS_MT_POSITION_X, 0, WUJI_X_MAX, 0, 0);
	input_set_abs_params(t->input, ABS_MT_POSITION_Y, 0, WUJI_Y_MAX, 0, 0);
	ret = input_mt_init_slots(t->input, WUJI_SLOTS,
				 INPUT_MT_DIRECT | INPUT_MT_DROP_UNUSED | INPUT_MT_TRACK);
	if (ret)
		return ret;
	ret = input_register_device(t->input);
	if (ret)
		return ret;

	t->follower.funcs = &wuji_panel_funcs;
	ret = drm_panel_add_follower(dev, &t->follower);
	return ret ? dev_err_probe(dev, ret, "display panel\n") : 0;
}

static void wuji_remove(struct spi_device *spi)
{
	struct wuji_touch *t = spi_get_drvdata(spi);

	drm_panel_remove_follower(&t->follower);
	cancel_delayed_work_sync(&t->start);
	wuji_suspend(&spi->dev);
}

static const struct of_device_id wuji_of_match[] = {
	{ .compatible = "lenovo,tb324zc-gt9976n" }, { }
};
MODULE_DEVICE_TABLE(of, wuji_of_match);

static const struct spi_device_id wuji_spi_ids[] = {
	{ "tb324zc-gt9976n" }, { }
};
MODULE_DEVICE_TABLE(spi, wuji_spi_ids);

static struct spi_driver wuji_driver = {
	.driver = {
		.name = "wuji-gt9976n",
		.of_match_table = wuji_of_match,
		.pm = pm_sleep_ptr(&wuji_pm_ops),
		.suppress_bind_attrs = true,
	},
	.probe = wuji_probe,
	.remove = wuji_remove,
	.id_table = wuji_spi_ids,
};
module_spi_driver(wuji_driver);

MODULE_DESCRIPTION("Lenovo TB324ZC DVT2 native GT9976N touchscreen");
MODULE_LICENSE("GPL");
