#!/usr/bin/env python3
"""Exercise smartpa calibration, class and misc file lifetimes across removal."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

from test_y700_camera_pm import extract_function


STUBS = r"""
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <sys/ioctl.h>
#include <sys/types.h>
#define AW_DEV_CH_MAX 2
#define AW_DEV_CH_TERT_L 4
/* DSP_FLAGS */
#define AW_REG_NONE 255
#define AW_REG_MIXER_SPIN_MODE 1
#define AW_AUDIO_MIX_ENABLE 1
#define AW_AUDIO_MIX_DSIABLE 0
#define usleep_range(...) ((void)0)
static unsigned int g_spin_mode = AW_REG_MIXER_SPIN_MODE, g_spin_value;
struct aw_psm_desc { int reg, mask, enable, disable; };
struct aw_mpd_desc { int reg, mask, enable, disable; };
struct aw_dsmzth_desc { int reg, mask, enable, disable; };
#define BIT(ch) (1u << (ch))
#define for_each_set_bit(i, mask, size) \
    for ((i) = 0; (i) < (size); (i)++) if (*(mask) & BIT(i))
#define __user
#define KMALLOC_MAX_SIZE (1U << 20)
#define scnprintf snprintf
#define kzalloc(len, flags) calloc(1, len)
#define IS_ERR(p) ((uintptr_t)(p) >= (uintptr_t)-4095)
#define PTR_ERR(p) ((int)(intptr_t)(p))
#define WRITE_ONCE(dest, v) ((dest) = (v))
#define fallthrough __attribute__((fallthrough))
#define dev_err_ratelimited(...) ((void)0)
struct work_struct { int pending; };
struct delayed_work { struct work_struct work; };
#define to_delayed_work(w) container_of(w, struct delayed_work, work)
#define queue_delayed_work(wq, d, time) ((d)->work.pending = 1)
/* CALIBRATION_HEADER */
#define PAGE_SIZE 4096
#define aw_pr_info(...) ((void)0)
#define aw_pr_err(...) ((void)0)
#define aw_dev_err(...) ((void)0)
#define aw_dev_dbg(...) ((void)0)
#define aw_dev_info(...) ((void)0)
#define aw_pr_dbg(...) ((void)0)
struct algo_auth_data { int auth_mode, chip_id, random, reg_crc, check_result; };
#define AW_IOCTL_SET_ALGO_AUTH _IOWR('w', 2, struct algo_auth_data)
#define AW_IOCTL_GET_ALGO_AUTH _IOWR('w', 1, struct algo_auth_data)
#define strnstr(s, p, n) (!strncmp(s, p, n))
#define kfree free
#define refcount_inc(p) assert((*(p))++ > 0)
#define refcount_dec_and_test(p) (--*(p) == 0)
#define aw882xx_dev_algo_auth_mode(dev, data) 0
#define aw882xx_monitor_deinit(...) ((void)0)
#define aw882xx_algo_auth_misc_deinit(...) ((void)0)
#define clear_bit_unlock(...) ((void)0)
#define aw882xx_cali_deinit(...) check_unlocked()
static const char *ch_name[] = {"left", "right"};
static unsigned int g_dev_select;
struct inode;
struct file { void *private_data; };
struct class;
struct class_attribute;
struct list_head { struct list_head *next, *prev; };
struct aw_monitor_cfg { int monitor_count; };
struct aw_monitor_desc {
    struct aw_monitor_cfg monitor_cfg;
    struct { int sum_val, pre_val; } temp_trace, vol_trace;
    int samp_count, first_entry;
};
struct aw_table { int ipeak, gain, vmax; };
#define AW_NOT_FIRST_ENTRY 0
#define AW_FIRST_ENTRY 1
static unsigned int monitor_reads, monitor_writes;
#define aw_monitor_get_temp_and_vol(dev) (monitor_reads++, 0)
#define aw_monitor_get_data(dev) 0
#define aw_monitor_get_cfg(dev, table) (*(table) = (struct aw_table){1, 2, 3})
#define aw_monitor_set_ipeak(dev, val) (monitor_writes += (val))
#define aw_monitor_set_gain(dev, val) (monitor_writes += (val))
#define aw_monitor_set_vmax(dev, val) (monitor_writes += (val))
struct aw_device {
    struct aw_monitor_desc monitor_desc;
    struct list_head list_node;
    int channel, re_min, re_max, refs;
    bool auth_registered;
    struct aw_cali_desc cali_desc;
    struct algo_auth_data auth_desc;
    struct {
        int (*aw_get_version)(char *, size_t);
        int (*aw_get_dev_num)(void);
        int (*aw_i2c_write_bits)(struct aw_device *, int, int, int);
    } ops;
    struct aw_psm_desc psm_desc;
    struct aw_mpd_desc mpd_desc;
    struct aw_dsmzth_desc dsmzth_desc;
    int fail_iv_on, fail_iv_off, iv_state, spin_desc;
    unsigned int enables, disables;
    bool fail_spin, fail_mixer, fail_disable, peer_noise;
    bool measuring, muted, noise, hmute;
    unsigned int fail_cleanup;

};
static struct list_head g_dev_list = {&g_dev_list, &g_dev_list};
static pthread_mutex_t aw882xx_dev_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_barrier_t reader_ready, resume;
static bool pause_reader, removing;
#define mutex_unlock(lock) assert(!pthread_mutex_unlock(lock))
static void check_unlocked(void) {
    assert(!pthread_mutex_trylock(&aw882xx_dev_lock));
    mutex_unlock(&aw882xx_dev_lock);
}
static void mutex_lock(pthread_mutex_t *lock) {
    if (removing) {
        /* The reader is on the node the driver is about to unlink. */
        assert(pthread_mutex_trylock(lock) == EBUSY);
        pthread_barrier_wait(&resume);
    }
    assert(!pthread_mutex_lock(lock));
}
static inline pthread_mutex_t *acquire(pthread_mutex_t *lock) {
    mutex_lock(lock);
    return lock;
}
static inline void drop(pthread_mutex_t **lock) { mutex_unlock(*lock); }
#define guard(type) pthread_mutex_t *held __attribute__((cleanup(drop))) = acquire
#define lockdep_assert_held(lock) assert(pthread_mutex_trylock(lock) == EBUSY)
#define container_of(p, type, field) ((type *)((char *)(p) - offsetof(type, field)))
#define list_empty(h) ((h)->next == (h))
#define list_first_entry(h, type, field) container_of((h)->next, type, field)
static struct list_head *first_node(struct list_head *head) {
    struct list_head *node = head->next;
    if (pause_reader) {
        pthread_barrier_wait(&reader_ready);
        pthread_barrier_wait(&resume);
    }
    return node;
}
#define list_for_each(pos, head) \
    for (pos = first_node(head); pos != (head); pos = pos->next)
#define list_for_each_entry(dev, head, field) \
    for (struct list_head *n = (head)->next; \
         n != (head) && ((dev) = container_of(n, struct aw_device, field)); n = n->next)
static void list_del_init(struct list_head *node) {
    struct aw_device *dev = container_of(node, struct aw_device, list_node);
    assert(!dev->measuring || (dev->fail_cleanup & CALI_OPS_DISABLE));
    node->prev->next = node->next;
    node->next->prev = node->prev;
    node->next = node->prev = node;
}

static atomic_int aw882xx_removals;
#define atomic_read atomic_load
#define READ_ONCE(x) (x)
#define atomic_inc(p) atomic_fetch_add(p, 1)
#define atomic_dec(p) atomic_fetch_sub(p, 1)
#define msecs_to_jiffies(ms) (ms)
static pthread_cond_t aw882xx_cali_waitq = PTHREAD_COND_INITIALIZER;
static pthread_mutex_t wait_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_barrier_t measuring;
static bool cancel;
static unsigned int g_cali_re_time = 3000, waited, samples;
#define wait_event_timeout(queue, condition, timeout) ({ \
    waited = (timeout); \
    assert(!pthread_mutex_lock(&wait_lock)); \
    if (cancel) { \
        pthread_barrier_wait(&measuring); \
        while (!(condition)) \
            assert(!pthread_cond_wait(&(queue), &wait_lock)); \
    } \
    mutex_unlock(&wait_lock); \
    !!(condition); \
})
static void wake_up_all(pthread_cond_t *queue) {
    assert(!pthread_mutex_lock(&wait_lock));
    assert(!pthread_cond_broadcast(queue));
    mutex_unlock(&wait_lock);
}
static void aw_cali_svc_run_mute(struct aw_device *dev, int result) {
    dev->muted = result == CALI_RESULT_ERROR;
}
static int write_flag(struct aw_device *dev, bool *flag, bool on, unsigned int bit) {
    lockdep_assert_held(&aw882xx_dev_lock);
    if (!on && (dev->fail_cleanup & bit)) return -EIO;
    *flag = on;
    return 0;
}
static int write_iv(struct aw_device *dev, int reg, int mask, int value) {
    lockdep_assert_held(&aw882xx_dev_lock);
    if ((value ? dev->fail_iv_on : dev->fail_iv_off) == reg) return -EIO;
    if (value) dev->iv_state |= BIT(reg);
    else dev->iv_state &= ~BIT(reg);
    return 0;
}
static int aw882xx_dsp_set_mixer_en(struct aw_device *dev, int enable) {
    lockdep_assert_held(&aw882xx_dev_lock);
    assert(!list_empty(&dev->list_node));
    if (enable) dev->enables++;
    else dev->disables++;
    return (enable ? dev->fail_mixer : dev->fail_disable) ? -EIO : 0;
}
static int aw_dev_set_channal_mode(struct aw_device *dev, int desc, uint32_t spin) {
    assert(!list_empty(&dev->list_node));
    return dev->fail_spin ? -EIO : 0;
}
static int aw882xx_dsp_cali_en(struct aw_device *d, int mode) {
    return write_flag(d, &d->measuring, mode != MSG_CALI_DISABLE_DATA, CALI_OPS_DISABLE);
}
#define aw882xx_dsp_noise_en(d, on) write_flag(d, &(d)->noise, on, CALI_OPS_NOISE)
#define aw882xx_dsp_hmute_en(d, on) write_flag(d, &(d)->hmute, on, CALI_OPS_HMUTE)
static int sample(struct aw_device *dev) {
    assert(dev->measuring);
    samples++;
    return 0;
}
#define aw_cali_svc_dev_get_re sample
#define aw_cali_svc_dev_get_f0 sample
#define aw_cali_svc_dev_get_f0_q sample
#define aw_cali_store_cali_re(...) 0
#define aw_cali_svc_set_devs_re_str(...) 0
#define aw882xx_dsp_write_cali_cfg(...) 0
#define aw882xx_dsp_write_vmax(...) 0
#define aw882xx_dsp_read_cali_cfg(...) 0
#define aw882xx_dsp_read_cali_data(...) 0
#define aw882xx_dsp_read_cali_re(...) 0
#define aw882xx_dsp_read_vmax(...) 0
#define aw882xx_dsp_read_f0_q(...) 0
#define aw882xx_dsp_read_f0(...) 0
#define aw882xx_dsp_read_te(...) 0
#define aw882xx_dsp_read_r0(...) 0
#define aw882xx_dsp_read_st(...) 0
#define aw882xx_dsp_write_params(d, buf, len) check_payload(d, buf, len)
static int check_payload(struct aw_device *dev, const void *buf, size_t len) {
    lockdep_assert_held(&aw882xx_dev_lock);
    assert(!list_empty(&dev->list_node) && len == 4 && !memcmp(buf, "test", 4));
    return 0;
}
static int aw882xx_dsp_write_dsp_msg(struct aw_device *dev, uint32_t id, void *buf, size_t len) {
    if (id == AW_MSG_ID_NOISE_L || id == AW_MSG_ID_NOISE_R) {
        assert(id == (dev->channel & 1 ? AW_MSG_ID_NOISE_L : AW_MSG_ID_NOISE_R));
        assert(len == sizeof(int32_t));
        return write_flag(dev, &dev->peer_noise, *(int32_t *)buf, CALI_OPS_PEER_NOISE);
    }
    return check_payload(dev, buf, len);
}
static int aw882xx_dsp_read_dsp_msg(struct aw_device *d, int id, void *buf, size_t len) {
    lockdep_assert_held(&aw882xx_dev_lock);
    assert(len == 4);
    memcpy(buf, "read", len);
    return 0;
}
static struct aw_device *remove_on_copy;
static void detach(struct aw_device *amp);
static int copy_from_user(void *dst, const void *src, size_t size) {
    check_unlocked();
    if (remove_on_copy) {
        detach(remove_on_copy);
        remove_on_copy = NULL;
    }
    if (!src) return 1;
    memcpy(dst, src, size);
    return 0;
}
#define copy_to_user copy_from_user
static void *memdup_user_nul(const void *src, size_t size) {
    void *p = calloc(1, size + 1);
    if (copy_from_user(p, src, size)) { free(p); return (void *)(intptr_t)-EFAULT; }
    return p;
}
#define memdup_user memdup_user_nul
static bool is_single_cali;
static int g_msic_wr_flag;
/* COMMAND_NAMES */
"""

CASES = r"""
static void *read_range(void *unused) {
    char buf[PAGE_SIZE];
    assert(aw_class_re_range_show(NULL, NULL, buf) > 0);
    assert(strstr(buf, "left:re_min:5000 mOhms re_max:8000 mOhms"));
    return NULL;
}
static void test_range_removal(void) {
    struct aw_device amp = {.re_min = 5000, .re_max = 8000};
    pthread_t reader;
    char buf[PAGE_SIZE];
    amp.list_node.prev = amp.list_node.next = &g_dev_list;
    g_dev_list.prev = g_dev_list.next = &amp.list_node;
    assert(!pthread_barrier_init(&reader_ready, NULL, 2));
    assert(!pthread_barrier_init(&resume, NULL, 2));
    pause_reader = true;
    assert(!pthread_create(&reader, NULL, read_range, NULL));
    pthread_barrier_wait(&reader_ready);
    removing = true;
    assert(!aw882xx_device_remove(&amp));
    assert(!pthread_join(reader, NULL));
    pause_reader = removing = false;
    assert(list_empty(&g_dev_list) && list_empty(&amp.list_node));
    assert(aw_class_re_range_show(NULL, NULL, buf) < 0);
    check_unlocked();
}

static struct aw_device *attach(int channel) {
    struct aw_device *amp = calloc(1, sizeof(*amp));
    assert(amp);
    amp->channel = channel;
    amp->ops.aw_i2c_write_bits = write_iv;
    amp->psm_desc.reg = 1;
    amp->mpd_desc.reg = 2;
    amp->dsmzth_desc.reg = 3;
    amp->psm_desc.enable = amp->mpd_desc.enable = amp->dsmzth_desc.enable = 1;
    amp->iv_state = BIT(1) | BIT(2) | BIT(3);
    amp->refs = 1;
    amp->list_node.next = g_dev_list.next;
    amp->list_node.prev = &g_dev_list;
    g_dev_list.next->prev = &amp->list_node;
    g_dev_list.next = &amp->list_node;
    return amp;
}
static void detach(struct aw_device *amp) {
    assert(!aw882xx_device_remove(amp));
    aw882xx_dev_put(amp);
}
static int data_type;
static unsigned int fail_bit;
static int calibrate(struct aw_device *amp) {
    return aw_cali_measure(amp, false, data_type, CALI_OPS_HMUTE | CALI_OPS_NOISE);
}
static void *run_calibration(void *amp) {
    guard(mutex)(&aw882xx_dev_lock);
    assert(calibrate(amp) == (fail_bit ? -EIO : -ENODEV));
    return NULL;
}
static void test_calibration_removal(int type, unsigned int error) {
    struct aw_device *left = attach(0), *right = attach(1);
    pthread_t reader;
    data_type = type;
    fail_bit = left->fail_cleanup = error;
    left->cali_desc.cali_result = right->cali_desc.cali_result = CALI_RESULT_ERROR;
    samples = waited = 0;
    assert(!pthread_barrier_init(&measuring, NULL, 2));
    cancel = true;
    assert(!pthread_create(&reader, NULL, run_calibration, left));
    pthread_barrier_wait(&measuring);
    assert(left->measuring && right->measuring);
    assert(!aw882xx_device_remove(right));
    assert(!pthread_join(reader, NULL));
    assert(!pthread_barrier_destroy(&measuring));
    assert(!samples && !aw882xx_removals && !right->measuring && right->muted);
    assert(!right->cali_desc.status && !right->noise && !right->hmute);
    aw882xx_dev_put(right);
    cancel = false;
    if (error == CALI_OPS_DISABLE && type == CALI_DATA_RE) {
        assert(left->hmute);
        error |= CALI_OPS_HMUTE;
    }
    if (error) error |= CALI_OPS_IV;
    assert(left->cali_desc.status == error);
    if (error) {
        struct work_struct *work = &left->cali_desc.restore_work.work;
        assert(work->pending);
        {
            guard(mutex)(&aw882xx_dev_lock);
            assert(calibrate(left) == -EBUSY);
        }
        left->fail_cleanup = work->pending = 0;
        aw_cali_restore_work(work);
        assert(!work->pending && !left->cali_desc.status);
    }
    assert(!left->measuring && !left->noise && !left->hmute && left->muted);
    {
        guard(mutex)(&aw882xx_dev_lock);
        assert(!calibrate(left));
    }
    assert(waited == (type == CALI_DATA_RE ? g_cali_re_time : 5000));
    assert(samples == 1 && !left->measuring);
    detach(left);
}

static void test_sparse_channel(void) {
    struct aw_device *right = attach(1);
    struct file file = {0};
    char buf[PAGE_SIZE] = {0};
    loff_t pos = 0;
    right->re_max = 8000;
    assert(aw_class_re_range_show(NULL, NULL, buf) > 0);
    assert(strstr(buf, "right:re_min:0 mOhms re_max:8000 mOhms") && !strstr(buf, "left"));
    assert(!aw_cali_misc_open(NULL, &file));
    assert(aw_cali_misc_write(&file, "show_re", 7, &pos) == 7);
    assert(aw_cali_misc_read(&file, buf, 1, &pos) == -ENOSPC);
    memset(buf, 0, sizeof(buf));
    assert(aw_cali_misc_read(&file, buf, sizeof(buf), &pos) > 0);
    assert(!strcmp(buf, "right:0 mOhms \n"));
    assert(!aw_cali_misc_release(NULL, &file));
    detach(right);
}

static void test_manual_state(void) {
    struct aw_device *left = attach(0), *right = attach(1);
    struct file file = {0}, other = {0};
    int8_t on = 1, off = 0;
    loff_t pos = 0;
    assert(!aw_cali_misc_open(NULL, &file) && file.private_data == left);
    assert(!aw_cali_misc_open(NULL, &other));
    assert(!aw_cali_misc_unlocked_ioctl(&file, AW_IOCTL_ENABLE_CALI, (unsigned long)&on));
    assert(left->cali_desc.status == CALI_OPS_MANUAL && !right->cali_desc.status);
    assert(aw_cali_misc_write(&file, "dev_sel:right", 13, &pos) == -EBUSY);
    assert(file.private_data == left);
    assert(aw_cali_misc_unlocked_ioctl(&other, AW_IOCTL_ENABLE_CALI, (unsigned long)&off) == -EBUSY);
    assert(aw_cali_misc_write(&other, "dev_sel:right", 13, &pos) == 13);
    assert(aw_cali_misc_unlocked_ioctl(&other, AW_IOCTL_ENABLE_CALI, (unsigned long)&on) == -EBUSY);
    {
        guard(mutex)(&aw882xx_dev_lock);
        assert(calibrate(left) == -EBUSY);
    }
    assert(!aw_cali_misc_release(NULL, &file));
    assert(!left->cali_desc.status);
    assert(!aw_cali_misc_unlocked_ioctl(&other, AW_IOCTL_ENABLE_CALI, (unsigned long)&on));
    assert(!aw_cali_misc_unlocked_ioctl(&other, AW_IOCTL_ENABLE_CALI, (unsigned long)&off));
    assert(!right->cali_desc.status);
    assert(aw_cali_misc_write(&other, "dev_sel:left", 12, &pos) == 12);
    assert(!aw_cali_misc_unlocked_ioctl(&other, AW_IOCTL_ENABLE_CALI, (unsigned long)&on));
    detach(left);
    assert(!left->cali_desc.status);
    assert(!aw_cali_misc_release(NULL, &other));
    detach(right);
}

static void manual_flags(struct file *file) {
    int8_t on = 1;
    int32_t value = MSG_CALI_RE_ENABLE_DATA;
    aw_ioctl_msg_t msg = {.type = AW_IOCTL_MSG_IOCTL,
        .opcode_id = AW_IOCTL_SET_DSP_HMUTE, .data_buf = (char *)&value};
    assert(!aw_cali_misc_unlocked_ioctl(file, AW_IOCTL_ENABLE_CALI, (unsigned long)&on));
    assert(!aw_cali_misc_unlocked_ioctl(file, AW_IOCTL_SET_CALI_CFG_FLAG, (unsigned long)&value));
    assert(!aw_cali_misc_unlocked_ioctl(file, AW_IOCTL_MSG, (unsigned long)&msg));
    assert(!aw_cali_misc_unlocked_ioctl(file, AW_IOCTL_SET_NOISE, (unsigned long)&value));
}

static void test_raw_cleanup(void) {
    struct aw_device *amp = attach(0);
    struct file file = {0};
    int32_t value = MSG_CALI_RE_ENABLE_DATA;
    aw_ioctl_msg_t msg = {.type = AW_IOCTL_MSG_WR_DSP, .opcode_id = AW_MSG_ID_ENABLE_CALI,
        .data_buf = (char *)&value, .data_len = 1};
    assert(!aw_cali_misc_open(NULL, &file));
    assert(aw_cali_misc_unlocked_ioctl(&file, AW_IOCTL_MSG, (unsigned long)&msg) == -EINVAL);
    msg.data_len = sizeof(value);
    assert(!aw_cali_misc_unlocked_ioctl(&file, AW_IOCTL_MSG, (unsigned long)&msg));
    msg.opcode_id = AW_MSG_ID_ENABLE_HMUTE;
    assert(!aw_cali_misc_unlocked_ioctl(&file, AW_IOCTL_MSG, (unsigned long)&msg));
    msg.opcode_id = AW_MSG_ID_NOISE_R;
    assert(!aw_cali_misc_unlocked_ioctl(&file, AW_IOCTL_MSG, (unsigned long)&msg));
    assert(amp->measuring && amp->hmute && amp->peer_noise);
    assert(!aw_cali_misc_release(NULL, &file));
    assert(!amp->measuring && !amp->hmute && !amp->peer_noise && !amp->cali_desc.status);
    detach(amp);
}

static void test_manual_cleanup(void) {
    struct aw_device *left = attach(0);
    struct file file = {0};
    int8_t off = 0;
    struct work_struct *work = &left->cali_desc.restore_work.work;
    assert(!aw_cali_misc_open(NULL, &file));
    manual_flags(&file);
    assert(left->measuring && left->hmute && left->noise);
    monitor_reads = 0;
    assert(!aw_monitor_work(left) && !monitor_reads);
    assert(!aw_cali_misc_release(NULL, &file));
    assert(!left->measuring && !left->hmute && !left->noise && !left->cali_desc.status);

    assert(!aw_cali_misc_open(NULL, &file));
    manual_flags(&file);
    left->fail_cleanup = CALI_OPS_DISABLE;
    assert(aw_cali_misc_unlocked_ioctl(&file, AW_IOCTL_ENABLE_CALI, (unsigned long)&off) == -EIO);
    assert(work->pending && left->measuring && left->hmute && !left->noise);
    assert(!left->cali_desc.manual_owner);
    assert(!aw_cali_misc_release(NULL, &file));
    left->fail_cleanup = work->pending = 0;
    aw_cali_restore_work(work);
    assert(!left->measuring && !left->hmute && !left->cali_desc.status);
    assert(!aw_cali_misc_open(NULL, &file));
    manual_flags(&file);
    detach(left);
    assert(!left->measuring && !left->hmute && !left->noise);
    assert(!aw_cali_misc_release(NULL, &file));
}

static void test_handoff(void) {
    struct aw_device *left = attach(0), *right = attach(1);
    struct work_struct *work = &right->cali_desc.restore_work.work;
    struct file file = {0};
    left->fail_cleanup = right->fail_cleanup = CALI_OPS_DISABLE;
    {
        guard(mutex)(&aw882xx_dev_lock);
        assert(aw_cali_measure(left, true, CALI_DATA_RE, CALI_OPS_HMUTE) == -EIO);
    }
    /* Both legacy channels address the same pair of DSP flags. */
    right->measuring = right->hmute = true;
    detach(left);
    assert(work->pending && right->cali_desc.status == (CALI_OPS_DISABLE | CALI_OPS_HMUTE));
    assert(!aw_cali_misc_open(NULL, &file) && file.private_data == right);
    assert(aw_cali_misc_unlocked_ioctl(&file, AW_IOCTL_ENABLE_CALI, (unsigned long)&(int8_t){1}) == -EBUSY);
    right->fail_cleanup = work->pending = 0;
    aw_cali_restore_work(work);
    assert(!right->cali_desc.status && !right->measuring && !right->hmute);
    assert(!aw_cali_misc_release(NULL, &file));
    detach(right);
}

static void test_retry_after_stop(void) {
    struct aw_device *amp = attach(0);
    struct work_struct *work = &amp->cali_desc.restore_work.work;
    amp->cali_desc.cali_result = CALI_RESULT_NORMAL;
    amp->fail_iv_on = 1;
    {
        guard(mutex)(&aw882xx_dev_lock);
        assert(aw_cali_measure(amp, true, CALI_DATA_RE, CALI_OPS_HMUTE) == -EIO);
    }
    assert(work->pending && amp->cali_desc.status == CALI_OPS_IV);
    monitor_reads = monitor_writes = 0;
    assert(!aw_monitor_work(amp) && monitor_reads == 1 && monitor_writes == 6);
    amp->muted = true; /* Playback stopped after the failed cleanup. */
    amp->fail_iv_on = work->pending = 0;
    aw_cali_restore_work(work);
    assert(!amp->cali_desc.status && amp->muted);
    detach(amp);
}

static void test_shared_endpoint(void) {
    struct aw_device *left = attach(0), *right = attach(1);
    struct work_struct *work = &left->cali_desc.restore_work.work;
    struct file file = {0};
    loff_t pos = 0;
    int32_t on = 1;
    aw_ioctl_msg_t msg = {.type = AW_IOCTL_MSG_WR_DSP, .data_buf = "test", .data_len = 4};
    assert(!aw_cali_misc_open(NULL, &file));
    assert(aw_cali_misc_write(&file, "dev_sel:right", 13, &pos) == 13);
    left->fail_cleanup = CALI_OPS_DISABLE;
    {
        guard(mutex)(&aw882xx_dev_lock);
        assert(aw_cali_measure(left, true, CALI_DATA_RE, CALI_OPS_HMUTE) == -EIO);
        assert(work->pending && !right->cali_desc.status);
        assert(aw_cali_measure(right, true, CALI_DATA_RE, 0) == -EBUSY);
    }
    assert(aw_cali_misc_unlocked_ioctl(&file, AW_IOCTL_SET_NOISE, (unsigned long)&on) == -EBUSY);
    assert(aw_cali_misc_unlocked_ioctl(&file, AW_IOCTL_MSG, (unsigned long)&msg) == -EBUSY);
    left->fail_cleanup = work->pending = 0;
    aw_cali_restore_work(work);
    assert(!aw_cali_misc_unlocked_ioctl(&file, AW_IOCTL_MSG, (unsigned long)&msg));
    assert(aw_cali_misc_write(&file, "dev_sel:left", 12, &pos) == 12);
    assert(!aw_cali_misc_release(NULL, &file));
    detach(left);
    detach(right);
}

static void test_iv_retry(void) {
    struct aw_device *amp = attach(0);
    struct work_struct *work = &amp->cali_desc.restore_work.work;
    data_type = CALI_DATA_RE;
    for (int reg = 1; reg <= 3; reg++) {
        unsigned int before = samples;
        {
            guard(mutex)(&aw882xx_dev_lock);
            amp->fail_iv_off = reg;
            assert(calibrate(amp) == -EIO && samples == before);
            assert(!amp->cali_desc.status && !work->pending && amp->iv_state == 14);
            amp->fail_iv_off = 0;
            amp->fail_iv_on = reg;
            assert(calibrate(amp) == -EIO && samples == before + 1);
            assert(!amp->measuring && !amp->hmute && work->pending);
            assert(amp->cali_desc.status == CALI_OPS_IV);
            assert(amp->iv_state == (14 ^ BIT(reg)));
            assert(calibrate(amp) == -EBUSY);
        }
        amp->fail_iv_on = work->pending = 0;
        aw_cali_restore_work(work);
        assert(!work->pending && !amp->cali_desc.status && amp->iv_state == 14);
    }
    detach(amp);
}

static void test_spin_targets(void) {
    struct aw_device *left = attach(0), *right = attach(1);
    assert(!aw_reg_write_spin(left, 0, true));
    assert(left->disables == 1 && right->disables == 1);
    left->fail_spin = true;
    assert(aw_reg_write_spin(left, 0, true) == -EIO);
    assert(left->disables == 2 && right->disables == 2);
    left->fail_spin = false;
    left->fail_mixer = true;
    assert(aw_reg_write_spin(left, 0, true) == -EIO);
    assert(right->disables == 3);
    assert(!aw882xx_device_remove(left));
    assert(aw_reg_write_spin(left, 0, true) == -ENODEV && right->enables == 3);
    right->fail_disable = true;
    assert(aw_reg_write_spin(right, 1, true) == -EIO);
    assert(g_spin_value == 1);
    right->fail_spin = true;
    assert(aw_reg_write_spin(right, 2, true) == -EIO && g_spin_value == 1);
    aw882xx_dev_put(left);
    detach(right);
}

static void test_transfers(void) {
    struct aw_device *left = attach(0);
    struct file file = {0}, auth = {0};
    struct algo_auth_data data = {0};
    int32_t value;
    char payload[] = "test";
    struct ptr_params_data params = {sizeof(value), &value};
    aw_ioctl_msg_t msg = {.type = AW_IOCTL_MSG_IOCTL,
        .opcode_id = AW_IOCTL_SET_PTR_PARAM_NUM, .data_buf = (char *)&params};
    memcpy(&value, payload, sizeof(value));
    assert(!aw_cali_misc_open(NULL, &file));
    assert(!aw_algo_auth_misc_open(NULL, &auth));
    assert(!aw_algo_auth_misc_unlocked_ioctl(&auth, AW_IOCTL_SET_ALGO_AUTH, (unsigned long)&data));
    assert(!aw_algo_auth_misc_unlocked_ioctl(&auth, AW_IOCTL_GET_ALGO_AUTH, (unsigned long)&data));
    assert(!aw_cali_misc_unlocked_ioctl(&file, AW_IOCTL_MSG, (unsigned long)&msg));
    msg.opcode_id = AW_IOCTL_MSG;
    assert(aw_cali_misc_unlocked_ioctl(&file, AW_IOCTL_MSG, (unsigned long)&msg) == -EINVAL);
    msg.type = AW_IOCTL_MSG_WR_DSP;
    msg.data_buf = payload;
    msg.data_len = 4;
    assert(!aw_cali_misc_unlocked_ioctl(&file, AW_IOCTL_MSG, (unsigned long)&msg));
    msg.type = AW_IOCTL_MSG_RD_DSP;
    assert(!aw_cali_misc_unlocked_ioctl(&file, AW_IOCTL_MSG, (unsigned long)&msg));
    assert(!memcmp(payload, "read", 4));
    remove_on_copy = left;
    assert(aw_cali_misc_unlocked_ioctl(&file, AW_IOCTL_SET_NOISE, (unsigned long)&value) == -ENODEV);
    assert(!remove_on_copy && !left->noise && left->refs == 2);
    assert(!aw_cali_misc_release(NULL, &file));
    assert(!aw_algo_auth_misc_release(NULL, &auth));
}
static void test_open_files(void) {
    struct file cali = {0}, auth = {0}, other = {0}, probe = {0};
    struct aw_device *left = attach(0), *right = attach(1);
    assert(!aw_cali_misc_open(NULL, &cali));
    assert(!aw_algo_auth_misc_open(NULL, &auth));
    assert(!aw_cali_misc_open(NULL, &other));
    assert(left->refs == 4 && right->refs == 1);
    {
        char invalid[96] = "dev_sel:";
        memset(invalid + 8, 'x', sizeof(invalid) - 9);
        guard(mutex)(&aw882xx_dev_lock);
        assert(aw_cali_misc_switch_dev(&other, left, invalid) == -EINVAL);
        assert(other.private_data == left);
        assert(!aw_cali_misc_switch_dev(&other, left, "dev_sel:right"));
    }
    assert(left->refs == 3 && right->refs == 2 && other.private_data == right);
    detach(left);
    assert(aw_algo_auth_misc_open(NULL, &probe) == -ENODEV);
    struct aw_device *replacement = attach(0);
    assert(aw_cali_misc_unlocked_ioctl(&cali, AW_IOCTL_GET_F0, 0) == -ENODEV);
    assert(aw_algo_auth_misc_unlocked_ioctl(&auth, AW_IOCTL_GET_ALGO_AUTH, 0) == -ENODEV);
    int32_t value;
    assert(!aw_cali_misc_unlocked_ioctl(&other, AW_IOCTL_GET_F0, (unsigned long)&value));
    assert(!aw_cali_misc_release(NULL, &cali));
    assert(!aw_algo_auth_misc_release(NULL, &auth));
    assert(!aw_cali_misc_release(NULL, &other));
    assert(replacement->refs == 1 && right->refs == 1);
    detach(replacement);
    detach(right);
    assert(list_empty(&g_dev_list));
    check_unlocked();
}
int main(void) {
    test_range_removal();
    test_sparse_channel();
    test_manual_state();
    test_shared_endpoint();
    test_handoff();
    test_manual_cleanup();
    test_raw_cleanup();
    test_retry_after_stop();
    test_iv_retry();
    test_spin_targets();
    test_transfers();
    test_open_files();
    test_calibration_removal(CALI_DATA_RE, 0);
    test_calibration_removal(CALI_DATA_F0, 0);
    test_calibration_removal(CALI_DATA_F0_Q, 0);
    test_calibration_removal(CALI_DATA_RE, CALI_OPS_DISABLE);
    test_calibration_removal(CALI_DATA_RE, CALI_OPS_HMUTE);
    test_calibration_removal(CALI_DATA_F0, CALI_OPS_NOISE);
    test_calibration_removal(CALI_DATA_F0_Q, CALI_OPS_DISABLE);
    return 0;
}
"""


def main():
    src = Path(__file__).resolve().parents[1] / "out-of-tree/aw882xx"
    device = (src / "aw882xx_device.c").read_text(encoding="utf-8")
    calib = (src / "aw882xx_calib.c").read_text(encoding="utf-8")
    spin = (src / "aw882xx_spin.c").read_text(encoding="utf-8")
    monitor = (src / "aw882xx_monitor.c").read_text(encoding="utf-8")
    header = (src / "aw882xx_calib.h").read_text(encoding="utf-8")
    commands = calib[calib.index("static const char *cali_str"):calib.index("static char *ch_name")]
    dsp = (src / "aw882xx_dsp.h").read_text(encoding="utf-8")
    flags = "\n".join(line for line in dsp.splitlines() if line.startswith("#define AW_MSG_ID_"))
    stubs = STUBS.replace("/* CALIBRATION_HEADER */",
                          header.replace("#include <linux/workqueue.h>", ""))
    code = "\n".join((
        stubs.replace("/* COMMAND_NAMES */", commands).replace("/* DSP_FLAGS */", flags),
        extract_function(device, "void aw882xx_dev_put("),
        extract_function(device, "int aw882xx_dev_get_list_head("),
        extract_function(device, "int aw882xx_dev_wait_calibration("),
        *(extract_function(device, f"static int aw_dev_set_{name}(")
          for name in ("psm", "mpd", "dsmzth")),
        extract_function(device, "int aw882xx_dev_iv_forbidden_output("),
        extract_function(spin, "static int aw_reg_write_spin("),
        extract_function(monitor, "static int aw_monitor_work("),
        extract_function(calib, "static bool aw_cali_target_busy("),
        *(extract_function(calib, f"static int aw_cali_{name}(") for name in (
            "peer_noise", "restore", "restore_or_retry")),
        extract_function(calib, "static void aw_cali_end_session("),
        *(extract_function(calib, f"static int aw_cali_{name}(") for name in (
            "set_manual", "manual_write", "start", "measure",
            "svc_cali_cmd", "svc_get_dev_re_range", "svc_get_devs_re_range",
            "svc_get_devs_cali_re", "svc_get_devs_cali_f0", "svc_get_devs_cali_f0_q",
            "svc_get_devs_r0", "svc_get_devs_f0", "svc_get_devs_te", "svc_get_devs_st",
            "svc_get_cmd_form_str", "misc_switch_dev", "misc_dispatch", "misc_transfer")),
        extract_function(calib, "static struct aw_device *aw_cali_misc_get_target("),
        extract_function(calib, "static void aw_cali_restore_work("),
        extract_function(calib, "void aw882xx_cali_detach("),
        extract_function(device, "int aw882xx_device_remove("),
        extract_function(calib, "static ssize_t aw_class_re_range_show("),
        *(extract_function(calib, f"static ssize_t aw_cali_misc_{name}(")
          for name in ("snapshot", "read", "command", "write")),
        *(extract_function(source, f"static {kind} {prefix}_misc_{name}(")
          for source, prefix in ((calib, "aw_cali"), (device, "aw_algo_auth"))
          for kind, name in (("int", "open"), ("long", "unlocked_ioctl"),
                             ("int", "release"))),
        CASES,
    ))
    with tempfile.TemporaryDirectory() as directory:
        binary = Path(directory) / "list"
        cc = shlex.split(os.environ.get("CC", "cc"))
        subprocess.run(cc + ["-Wall", "-Werror", "-std=gnu11", "-pthread",
                             "-x", "c", "-", "-o", str(binary)],
                       input=code, text=True, check=True, timeout=30)
        subprocess.run([str(binary)], check=True, timeout=10)
    print("AW882xx removal during calibration, open files and channel switch: PASS")


if __name__ == "__main__":
    main()
