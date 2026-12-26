#!/usr/bin/env python3
"""Exercise AW882xx probe rollback and shared calibration registration."""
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
#include <stdint.h>
#define I2C_FUNC_I2C 1
#define AWRW_I2C_ST_NONE 0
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
#define aw882xx_gpio_request(a) 0
#define enable_irq(irq) assert(0)
#define atomic_inc(p) (++*(p))
#define atomic_dec(p) (--*(p))
#define wake_up_all(...) ((void)0)
struct device_node { unsigned int channel; };
struct device { struct device_node *of_node; };
struct i2c_client { struct device dev; };
struct aw_cali_desc {
    int cali_f0, cali_re, cali_q, status, mode, cali_result;
    struct file *manual_owner;
};
struct aw_device {
    struct device *dev;
    int list_node, channel, monitor_desc, spin_desc;
    bool auth_registered, cali_class_registered;
    struct aw_cali_desc cali_desc;
};
struct aw882xx {
    struct device *dev;
    struct aw_device *aw_pa;
    int irq_gpio;
    struct { int status, reg_num, reg_addr; void *reg_data; } i2c_packet;
};
static struct aw882xx amp;
static int g_aw882xx_dev_cnt, published, ready, aw882xx_removals;
static int codec_error, sysfs_error;
static int misc_live, monitor_live, auth_live, range_error, spin_error;
static int class_live, class_error;
static struct aw_device pa;
static void unregister_codec(struct device *dev) { assert(ready == 1); ready--; }
static struct { void (*unregister_codec)(struct device *); } aw_componet_codec_ops =
    { unregister_codec };
#define container_of(p, type, field) ((type *)((char *)(p) - offsetof(type, field)))
#define INIT_LIST_HEAD(node) (*(node) = 0)
#define list_add(node, head) do { assert(!*(node)); *(node) = 1; published++; } while (0)
#define list_del_init(node) do { assert(*(node)); *(node) = 0; published--; } while (0)
#define AW_DEV_CH_MAX 8
#define AW_DEV_CH_PRI_L 0
#define of_property_read_u32(np, name, out) (*(out) = (np)->channel, 0)
#define aw_device_parse_dt(dev) aw_device_parse_sound_channel_dt(dev)
static bool aw882xx_channels[AW_DEV_CH_MAX];
static int test_and_set_bit_lock(unsigned int ch, bool *channels) {
    if (channels[ch]) return 1;
    channels[ch] = true;
    return 0;
}
static void clear_bit_unlock(unsigned int ch, bool *channels) {
    assert(channels[ch]); channels[ch] = false;
}
#define aw882xx_spin_init(desc) spin_error
#define aw882xx_monitor_init(desc) (monitor_live++)
#define aw882xx_monitor_deinit(desc) (monitor_live--)
static int aw882xx_algo_auth_misc_init(struct aw_device *dev) { auth_live++; return 0; }
#define aw882xx_algo_auth_misc_deinit(dev) (auth_live--)
#define AW_CALI_MODE_ALL 1
#define CALI_RESULT_NONE 0
#define aw_cali_parse_dt(dev) ((dev)->cali_desc.mode = AW_CALI_MODE_ALL)
#define aw_cali_parse_re_dt(dev) range_error
#define aw_cali_attr_init(dev) ((void)0)
#define aw_cali_attr_deinit(dev) ((void)0)
static unsigned int g_class_users, g_cali_lock;
static const struct class { int unused; } aw_cali_class;
#define guard(type) (void)
#define INIT_DELAYED_WORK(...) ((void)0)
#define cancel_delayed_work_sync(...) ((void)0)
#define aw882xx_cali_detach(...) ((void)0)
static int class_register(const struct class *cls) {
    assert(cls == &aw_cali_class && !class_live);
    if (class_error) return class_error;
    class_live++;
    return 0;
}
static void class_unregister(const struct class *cls) {
    assert(cls == &aw_cali_class && class_live == 1);
    class_live--;
}
static struct miscdevice { int unused; } misc_cali, *g_misc_dev;
unsigned int g_cali_users;
static int misc_register(struct miscdevice *dev) {
    assert(dev == &misc_cali && !misc_live); misc_live++; return 0;
}
static void misc_deregister(struct miscdevice *dev) {
    assert(dev == &misc_cali && misc_live); misc_live--;
}
static int aw882xx_device_probe(struct aw_device *dev);
static struct aw882xx *aw882xx_malloc_init(struct i2c_client *client) {
    pa.dev = &client->dev;
    return &amp;
}
static int aw882xx_init(struct aw882xx *a) {
    a->aw_pa = &pa;
    return aw882xx_device_probe(a->aw_pa);
}
static int aw_componet_codec_register(struct aw882xx *a) {
    if (codec_error) return codec_error;
    ready++; return 0;
}
static int aw882xx_hw_reset(struct aw882xx *a) { return 0; }
static int aw882xx_interrupt_init(struct aw882xx *a) { return 0; }
"""

CASES = r"""
int main(void) {
    struct device_node primary = {0}, secondary = {.channel = 1};
    struct i2c_client client = {.dev.of_node = &primary};
    struct device right = {.of_node = &secondary};
    codec_error = -ENOMEM;
    assert(aw882xx_i2c_probe(&client) == -ENOMEM);
    assert(!published && !monitor_live && !auth_live && !misc_live);
    assert(!ready && !g_aw882xx_dev_cnt && !g_cali_users);
    codec_error = 0; sysfs_error = -EIO;
    assert(aw882xx_i2c_probe(&client) == -EIO);
    assert(!published && !monitor_live && !auth_live && !misc_live);
    assert(!ready && !g_aw882xx_dev_cnt && !g_cali_users);
    sysfs_error = 0; range_error = -EINVAL;
    assert(aw882xx_i2c_probe(&client) == -EINVAL);
    assert(!published && !monitor_live && !auth_live && !misc_live);
    range_error = 0; spin_error = -EINVAL;
    assert(aw882xx_i2c_probe(&client) == -EINVAL);
    assert(!published && !monitor_live && !auth_live && !misc_live);
    spin_error = 0;
    assert(aw882xx_i2c_probe(&client) == 0);
    assert(published == 1 && ready == 1 && g_aw882xx_dev_cnt == 1);
    assert(monitor_live == 1 && auth_live == 1 && misc_live == 1);
    struct aw_device duplicate = {.dev = &client.dev}, other = {.dev = &right};
    assert(aw882xx_device_probe(&duplicate) == -EBUSY);
    assert(published == 1 && g_cali_users == 1 && class_live == 1);
    assert(aw882xx_device_probe(&other) == 0);
    assert(published == 2 && misc_live == 1 && g_cali_users == 2);
    assert(g_class_users == 2 && class_live == 1);
    aw882xx_device_remove(&pa);
    assert(!pa.list_node && other.list_node && published == 1 && misc_live == 1);
    assert(g_class_users == 1 && class_live == 1);
    aw882xx_device_remove(&other);
    assert(!published && !monitor_live && !auth_live && !misc_live);
    assert(!g_cali_users && !aw882xx_removals && !class_live);
    class_error = -EEXIST;
    assert(!aw882xx_device_probe(&duplicate));
    aw882xx_device_remove(&duplicate);
    assert(!class_live && !published && !g_cali_users && !aw882xx_channels[0]);
    assert(!g_class_users);
    class_error = 0;
    assert(!aw882xx_device_probe(&other));
    assert(class_live == 1 && g_class_users == 1);
    aw882xx_device_remove(&other);
    assert(!class_live && !g_class_users && !g_cali_users);
    return 0;
}
"""


def main():
    source = Path(__file__).resolve().parents[1] / "out-of-tree/aw882xx/aw882xx.c"
    driver = source.read_text(encoding="utf-8")
    device = source.with_name("aw882xx_device.c").read_text(encoding="utf-8")
    calib = source.with_name("aw882xx_calib.c").read_text(encoding="utf-8")
    functions = "\n".join(function(calib, name) for name in (
        "aw_cali_class_get", "aw_cali_class_put",
        "aw_cali_misc_init", "aw_cali_misc_deinit", "aw882xx_cali_init",
        "aw882xx_cali_deinit"))
    functions += "\n" + "\n".join(function(device, name) for name in (
        "aw_device_parse_sound_channel_dt", "aw882xx_device_probe", "aw882xx_device_remove"))
    functions += "\n" + function(driver, "aw882xx_i2c_probe")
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
