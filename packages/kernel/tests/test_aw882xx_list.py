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

#define AW_DEV_CH_MAX 2
#define RE_RANGE_NUM 2
#define AW_DEV_RE_RANGE (AW_DEV_CH_MAX * RE_RANGE_NUM)
#define RE_MIN_FLAG 0
#define RE_MAX_FLAG 1
#define PAGE_SIZE 4096
#define aw_pr_info(...) ((void)0)
#define aw_pr_err(...) ((void)0)
#define aw_dev_err(...) ((void)0)
#define aw_dev_dbg(...) ((void)0)
#define aw_dev_info(...) ((void)0)
#define aw_pr_dbg(...) ((void)0)
#define AW_IOCTL_MAGIC 1
#define AW_IOCTL_MAGIC_S 2
#define _IOC_TYPE(cmd) (cmd)
#define strnstr(s, p, n) (!strncmp(s, p, n))
#define kfree free
#define refcount_inc(p) assert((*(p))++ > 0)
#define refcount_dec_and_test(p) (--*(p) == 0)
#define aw_cali_misc_ops(dev, cmd, arg) 0
#define aw_algo_auth_misc_ops(dev, cmd, arg) 0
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
struct aw_device {
    struct list_head list_node;
    int channel, re_min, re_max, refs;
    bool auth_registered;
    struct { int cali_result; } cali_desc;
    bool measuring, muted;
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
    assert(!dev->measuring);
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
enum { CALI_TYPE_RE, CALI_TYPE_F0 };
enum { CALI_DATA_RE, CALI_DATA_F0, CALI_DATA_F0_Q };
enum { CALI_RESULT_NORMAL, CALI_RESULT_ERROR };
static void aw_cali_svc_run_mute(struct aw_device *dev, int result) {
    dev->muted = result == CALI_RESULT_ERROR;
}
static int aw_cali_svc_dev_cali_mode_en(struct aw_device *dev, int type,
                                       bool enable, unsigned int flags) {
    assert(dev->measuring != enable);
    dev->measuring = enable;
    return 0;
}
static int aw_cali_svc_devs_get_cali_cali_data(struct list_head *head, int type) {
    struct aw_device *dev;
    list_for_each_entry(dev, head, list_node) {
        assert(dev->measuring);
        samples++;
    }
    return 0;
}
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
static int (*calibrate)(struct aw_device *, unsigned int);
static void *run_calibration(void *amp) {
    guard(mutex)(&aw882xx_dev_lock);
    assert(calibrate(amp, 0) == -ENODEV);
    return NULL;
}
static void test_calibration_removal(void) {
    struct aw_device *left = attach(0), *right = attach(1);
    pthread_t reader;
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
    assert(!samples && !aw882xx_removals);
    assert(!left->measuring && !right->measuring && left->muted && right->muted);
    aw882xx_dev_put(right);
    cancel = false;
    {
        guard(mutex)(&aw882xx_dev_lock);
        assert(!calibrate(left, 0));
    }
    assert(waited == (calibrate == aw_cali_svc_devs_cali_re ? g_cali_re_time : 5000));
    assert(samples == 1 && !left->measuring);
    detach(left);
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
    assert(aw_cali_misc_unlocked_ioctl(&cali, AW_IOCTL_MAGIC, 0) == -ENODEV);
    assert(aw_algo_auth_misc_unlocked_ioctl(&auth, AW_IOCTL_MAGIC_S, 0) == -ENODEV);
    assert(!aw_cali_misc_unlocked_ioctl(&other, AW_IOCTL_MAGIC, 0));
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
    test_open_files();
    calibrate = aw_cali_svc_devs_cali_re;
    test_calibration_removal();
    calibrate = aw_cali_svc_devs_cali_f0;
    test_calibration_removal();
    calibrate = aw_cali_svc_devs_cali_f0_q;
    test_calibration_removal();
    return 0;
}
"""


def main():
    src = Path(__file__).resolve().parents[1] / "out-of-tree/aw882xx"
    device = (src / "aw882xx_device.c").read_text(encoding="utf-8")
    calib = (src / "aw882xx_calib.c").read_text(encoding="utf-8")
    code = "\n".join((
        STUBS,
        extract_function(device, "void aw882xx_dev_put("),
        extract_function(device, "int aw882xx_dev_get_list_head("),
        extract_function(device, "int aw882xx_dev_wait_calibration("),
        extract_function(device, "int aw882xx_device_remove("),
        *(extract_function(calib, f"static int aw_cali_svc_devs_cali_{name}(")
          for name in ("mode_enable", "re", "f0", "f0_q")),
        extract_function(calib, "static int aw_cali_svc_get_devs_re_range("),
        extract_function(calib, "static ssize_t aw_class_re_range_show("),
        extract_function(calib, "static int aw_cali_misc_switch_dev("),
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
