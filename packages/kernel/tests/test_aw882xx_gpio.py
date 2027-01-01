#!/usr/bin/env python3
"""Exercise the AW882xx GPIO descriptor and IRQ paths used by Linux 7.4."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

from test_dpu_rotation import function


STUBS = r"""
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <string.h>
#define EPROBE_DEFER 517
#define I2C_FUNC_I2C 1
#define AWRW_I2C_ST_NONE 0
#define GPIOD_OUT_LOW 0
#define GPIOD_IN 1
#define IRQF_TRIGGER_FALLING 1
#define IRQF_ONESHOT 2
#define IRQF_NO_AUTOEN 4
#define IS_ERR(p) ((uintptr_t)(p) >= (uintptr_t)-4095)
#define PTR_ERR(p) ((int)(intptr_t)(p))
#define aw_pr_info(...) ((void)0)
#define aw_dev_err(...) ((void)0)
#define aw_dev_info(...) ((void)0)
#define dev_err_probe(d, rc, ...) (rc)
#define i2c_check_functionality(...) 1
#define i2c_set_clientdata(...) ((void)0)
#define dev_set_drvdata(...) ((void)0)
#define mutex_lock(...) ((void)0)
#define mutex_unlock(...) ((void)0)
#define sysfs_create_group(...) sysfs_error
#define aw882xx_parse_dt(d, a, np) aw882xx_parse_gpio_dt(a, np)
#define aw882xx_read_chipid(a) 0
#define aw882xx_device_remove(...) ((void)0)
#define aw882xx_irq NULL
struct device_node { int unused; };
struct device { struct device_node *of_node; };
struct i2c_client { struct device dev; };
struct aw882xx {
    struct device *dev;
    int *reset_gpio, *irq_gpio, irq;
    struct { int status, reg_num, reg_addr; void *reg_data; } i2c_packet;
};
static struct aw882xx amp;
static int g_aw882xx_dev_cnt, published, ready, active, irq_error, mapped;
static int pulse[4], n, reset_error, sysfs_error, line;
static int *reset_gpio, *irq_gpio;
static void unregister_codec(struct device *dev) { assert(ready); ready--; }
static struct { void (*unregister_codec)(struct device *); } aw_componet_codec_ops =
    { unregister_codec };
static struct aw882xx *aw882xx_malloc_init(struct i2c_client *client) {
    amp = (struct aw882xx){.dev = &client->dev};
    return &amp;
}
static int aw882xx_init(struct aw882xx *a) { published++; return 0; }
static int aw_componet_codec_register(struct aw882xx *a) { ready++; return 0; }
static int *devm_gpiod_get_optional(struct device *dev, const char *name, int flags) {
    assert(dev == amp.dev);
    if (!strcmp(name, "reset")) { assert(flags == GPIOD_OUT_LOW); return reset_gpio; }
    assert(!strcmp(name, "irq") && flags == GPIOD_IN);
    return irq_gpio;
}
static int gpiod_to_irq(int *pin) { assert(pin == irq_gpio); return mapped; }
static int gpiod_set_raw_value_cansleep(int *pin, int value) {
    assert(pin == reset_gpio && n < 4); pulse[n++] = value; return reset_error;
}
static void mdelay(int ms) { assert(n < 4); pulse[n++] = ms; }
static void enable_irq(int irq) {
    assert(irq == 17 && published && ready && g_aw882xx_dev_cnt);
    active++;
}
static int devm_request_threaded_irq(struct device *d, int irq, void *hard,
        void *thread, unsigned flags, const char *name, void *data) {
    assert(!published && irq == 17 && data == &amp);
    assert((flags & IRQF_ONESHOT) && (flags & IRQF_TRIGGER_FALLING));
    assert(flags & IRQF_NO_AUTOEN);
    return irq_error;
}
"""

CASES = r"""
int main(void) {
    struct device_node node = {0};
    struct i2c_client client = {.dev.of_node = &node};
    reset_gpio = (int *)(intptr_t)-EPROBE_DEFER;
    assert(aw882xx_i2c_probe(&client) == -EPROBE_DEFER);
    reset_gpio = NULL; irq_gpio = (int *)(intptr_t)-EPROBE_DEFER;
    assert(aw882xx_i2c_probe(&client) == -EPROBE_DEFER);
    irq_gpio = &line; mapped = -EPROBE_DEFER;
    assert(aw882xx_i2c_probe(&client) == -EPROBE_DEFER);
    assert(!published && !ready && !active);
    mapped = 17; irq_error = -EBUSY;
    assert(aw882xx_i2c_probe(&client) == -EBUSY);
    assert(!published && !ready && !active);
    irq_error = 0; reset_gpio = &line; reset_error = -EIO;
    assert(aw882xx_i2c_probe(&client) == -EIO);
    assert(!published && !active && n == 1 && pulse[0] == 0);
    reset_error = n = 0; reset_gpio = NULL; sysfs_error = -EIO;
    assert(aw882xx_i2c_probe(&client) == -EIO);
    assert(!ready && !active && !g_aw882xx_dev_cnt);
    published = sysfs_error = 0; reset_gpio = &line;
    assert(aw882xx_i2c_probe(&client) == 0);
    assert(n == 4 && !memcmp(pulse, (int[]){0, 1, 1, 2}, sizeof(pulse)));
    assert(published == 1 && ready == 1 && active == 1);
    reset_gpio = irq_gpio = NULL;
    published = ready = active = n = g_aw882xx_dev_cnt = 0;
    assert(aw882xx_i2c_probe(&client) == 0);
    assert(published == 1 && ready == 1 && !active && !n);
    return 0;
}
"""


def main():
    source = Path(__file__).resolve().parents[1] / "out-of-tree/aw882xx/aw882xx.c"
    driver = source.read_text(encoding="utf-8")
    functions = "\n".join(function(driver, name) for name in (
        "aw882xx_parse_gpio_dt", "aw882xx_hw_reset", "aw882xx_interrupt_init",
        "aw882xx_i2c_probe"))
    with tempfile.TemporaryDirectory() as directory:
        binary = Path(directory) / "gpio"
        cc = shlex.split(os.environ.get("CC", "cc"))
        subprocess.run(cc + ["-Wall", "-Werror", "-std=gnu11", "-x", "c", "-",
                             "-o", str(binary)], input=STUBS + functions + CASES,
                       text=True, check=True, timeout=30)
        subprocess.run([str(binary)], check=True, timeout=10)
    print("AW882xx GPIO deferral, reset and IRQ ordering: PASS")


if __name__ == "__main__":
    main()
