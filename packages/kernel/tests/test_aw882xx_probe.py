#!/usr/bin/env python3
"""Exercise AW882xx GPIO, IRQ and multi-amplifier probe rollback."""
from pathlib import Path
import os
import shlex
import subprocess
import tempfile

from test_dpu_rotation import function


STUBS = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <string.h>
#define EPROBE_DEFER 517
#define I2C_FUNC_I2C 1
#define AWRW_I2C_ST_NONE 0
#define IRQF_TRIGGER_FALLING 1
#define IRQF_ONESHOT 2
#define IRQF_NO_AUTOEN 4
#define aw_pr_info(...) ((void)0)
#define aw_dev_err(...) ((void)0)
#define aw_dev_info(...) ((void)0)
#define aw_dev_dbg(...) ((void)0)
#define dev_err_probe(d, rc, ...) (rc)
#define i2c_check_functionality(...) 1
#define i2c_set_clientdata(...) ((void)0)
#define dev_set_drvdata(...) ((void)0)
#define mutex_lock(...) ((void)0)
#define mutex_unlock(...) ((void)0)
#define sysfs_create_group(...) sysfs_error
#define aw882xx_parse_dt(d, a, np) ((void)(np), 0)
#define aw882xx_read_chipid(a) 0
#define aw882xx_irq NULL
struct device { struct device_node *of_node; };
struct i2c_client { struct device dev; };
struct aw_cali_desc {
    int cali_f0, cali_re, cali_q, status, mode, cali_result;
};
struct aw_device {
    int list_node, channel, monitor_desc, spin_desc;
    bool auth_registered;
    struct aw_cali_desc cali_desc;
};
struct aw882xx {
    struct device *dev;
    struct aw_device *aw_pa;
    int *reset_gpio, *irq_gpio, irq;
    struct { int status, reg_num, reg_addr; void *reg_data; } i2c_packet;
};
static struct aw882xx amp;
static int g_aw882xx_dev_cnt, published, ready, active, irq_error, mapped;
static int pulse[4], n, reset_error, codec_error, sysfs_error;
static int misc_live, monitor_live, auth_live, range_error, spin_error;
static struct aw_device pa;
static void unregister_codec(struct device *dev) { assert(ready == 1); ready--; }
static struct { void (*unregister_codec)(struct device *); } aw_componet_codec_ops =
    { unregister_codec };
#define container_of(p, type, field) ((type *)((char *)(p) - offsetof(type, field)))
#define INIT_LIST_HEAD(node) (*(node) = 0)
#define list_add(node, head) do { assert(!*(node)); *(node) = 1; published++; } while (0)
#define list_del_init(node) do { assert(*(node)); *(node) = 0; published--; } while (0)
#define aw_device_parse_dt(dev) 0
#define aw882xx_spin_init(desc) spin_error
#define aw882xx_monitor_init(desc) (monitor_live++)
#define aw882xx_monitor_deinit(desc) (monitor_live--)
static int aw882xx_algo_auth_misc_init(struct aw_device *dev) { auth_live++; return 0; }
#define aw882xx_algo_auth_misc_deinit(dev) (auth_live--)
#define AW_CALI_MODE_ALL 1
#define CALI_RESULT_NONE 0
#define aw_cali_parse_dt(dev) ((void)0)
#define aw_cali_parse_re_dt(dev) range_error
#define aw_cali_attr_init(dev) ((void)0)
#define aw_cali_attr_deinit(dev) ((void)0)
#define aw_cali_class_attr_init(dev) ((void)0)
#define aw_cali_class_attr_deinit(dev) ((void)0)
static struct miscdevice { int unused; } misc_cali, *g_misc_dev;
unsigned int g_cali_users;
static int misc_register(struct miscdevice *dev) {
    assert(dev == &misc_cali && !misc_live); misc_live++; return 0;
}
static void misc_deregister(struct miscdevice *dev) {
    assert(dev == &misc_cali && misc_live); misc_live--;
}
static int aw882xx_device_probe(struct aw_device *dev);
static struct aw882xx *aw882xx_malloc_init(struct i2c_client *client) { return &amp; }
static int aw882xx_init(struct aw882xx *a) {
    a->aw_pa = &pa;
    return aw882xx_device_probe(a->aw_pa);
}
static int aw_componet_codec_register(struct aw882xx *a) {
    if (codec_error) return codec_error;
    ready++; return 0;
}
static int gpiod_to_irq(int *line) { return mapped; }
static int gpiod_set_raw_value_cansleep(int *line, int value) {
    assert(n < 4); pulse[n++] = value; return reset_error;
}
static void mdelay(int ms) { assert(n < 4); pulse[n++] = ms; }
static inline void enable_irq(int irq) {
    assert(irq == 17 && published && ready); active++;
}
static int devm_request_threaded_irq(struct device *d, int irq, void *hard,
        void *thread, unsigned flags, const char *name, void *data) {
    assert(irq == 17 && (flags & IRQF_ONESHOT) && (flags & IRQF_TRIGGER_FALLING));
    if (!irq_error && !(flags & IRQF_NO_AUTOEN)) enable_irq(irq);
    return irq_error;
}
"""

CASES = r"""
int main(void) {
    struct i2c_client client = {0};
    int line = 0;
    amp.irq_gpio = &line;
    mapped = -EPROBE_DEFER;
    assert(aw882xx_i2c_probe(&client) == -EPROBE_DEFER);
    assert(!published && !ready && !active);
    mapped = 17; irq_error = -EBUSY;
    assert(aw882xx_i2c_probe(&client) == -EBUSY);
    assert(!published && !ready && !active);
    irq_error = 0; amp.reset_gpio = &line; reset_error = -EIO;
    assert(aw882xx_i2c_probe(&client) == -EIO);
    assert(!published && !active && n == 1 && pulse[0] == 0);
    reset_error = 0; amp.reset_gpio = NULL;
    codec_error = -ENOMEM;
    assert(aw882xx_i2c_probe(&client) == -ENOMEM);
    assert(!published && !monitor_live && !auth_live && !misc_live);
    assert(!ready && !active && !g_aw882xx_dev_cnt);
    codec_error = 0; sysfs_error = -EIO;
    assert(aw882xx_i2c_probe(&client) == -EIO);
    assert(!published && !monitor_live && !auth_live && !misc_live);
    assert(!ready && !active && !g_aw882xx_dev_cnt);
    sysfs_error = 0; range_error = -EINVAL;
    assert(aw882xx_i2c_probe(&client) == -EINVAL);
    assert(!published && !monitor_live && !auth_live && !misc_live);
    range_error = 0; spin_error = -EINVAL;
    assert(aw882xx_i2c_probe(&client) == -EINVAL);
    assert(!published && !monitor_live && !auth_live && !misc_live);
    spin_error = 0; amp.reset_gpio = &line; n = 0;
    assert(aw882xx_i2c_probe(&client) == 0);
    assert(n == 4 && !memcmp(pulse, (int[]){0, 1, 1, 2}, sizeof(pulse)));
    assert(published == 1 && ready == 1 && active == 1);
    assert(monitor_live == 1 && auth_live == 1 && misc_live == 1);
    struct aw_device other = {.channel = 1};
    assert(aw882xx_device_probe(&other) == 0);
    assert(published == 2 && misc_live == 1);
    aw882xx_device_remove(&other);
    assert(!other.list_node && pa.list_node && published == 1 && misc_live == 1);
    aw882xx_device_remove(&pa);
    assert(!published && !monitor_live && !auth_live && !misc_live);
    amp = (struct aw882xx){0};
    ready = active = n = 0;
    assert(aw882xx_i2c_probe(&client) == 0);
    assert(published == 1 && ready == 1 && !active && !n);
    return 0;
}
"""


def main():
    source = Path(__file__).resolve().parents[1] / "out-of-tree/aw882xx/aw882xx.c"
    driver = source.read_text(encoding="utf-8")
    device = source.with_name("aw882xx_device.c").read_text(encoding="utf-8")
    calib = source.with_name("aw882xx_calib.c").read_text(encoding="utf-8")
    functions = "\n".join(function(calib, name) for name in (
        "aw_cali_misc_init", "aw_cali_misc_deinit", "aw882xx_cali_init",
        "aw882xx_cali_deinit"))
    functions += "\n" + "\n".join(function(device, name) for name in (
        "aw882xx_device_probe", "aw882xx_device_remove"))
    functions += "\n" + "\n".join(function(driver, name) for name in (
        "aw882xx_hw_reset", "aw882xx_interrupt_init", "aw882xx_i2c_probe"))
    with tempfile.TemporaryDirectory() as directory:
        binary = Path(directory) / "probe"
        cc = shlex.split(os.environ.get("CC", "cc"))
        subprocess.run(cc + ["-Wall", "-Werror", "-std=gnu11", "-x", "c", "-",
                             "-o", str(binary)], input=STUBS + functions + CASES,
                       text=True, check=True, timeout=30)
        subprocess.run([str(binary)], check=True, timeout=10)
    print("AW882xx probe, rollback and shared calibration device: PASS")


if __name__ == "__main__":
    main()
