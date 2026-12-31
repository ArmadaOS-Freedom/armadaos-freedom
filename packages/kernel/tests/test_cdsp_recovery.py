#!/usr/bin/env python3
"""Exercise CDSP thermal replay, GLINK reopen and RM expiry on the host."""

import argparse
from pathlib import Path
import subprocess

from test_q6apm_lifecycle import extract_function


COMMON = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint8_t u8;
typedef uint32_t u32;
typedef int32_t s32;
typedef uint64_t u64;
#define dev_dbg(...) ((void)0)
#define dev_err(...) ((void)0)
#define container_of(p, type, member) ((type *)((char *)(p) - offsetof(type, member)))
"""

QMI_STUBS = r"""
#include <pthread.h>
#include <semaphore.h>
struct device { int of_node; };
struct thermal_cooling_device { void *devdata; };
struct qmi_tmd_client;
struct qmi_tmd {
    const char *name;
    struct thermal_cooling_device *cdev;
    unsigned int cur_state, max_state, remote;
    bool state_valid;
    struct qmi_tmd_client *qmi_tmd_cli;
};
struct work_struct { int id; };
struct qmi_tmd_client {
    struct device *dev;
    pthread_mutex_t mutex;
    bool exiting, connection_active;
    struct work_struct svc_arrive_work;
    int num_tmds;
    struct qmi_tmd tmds[4];
};
struct tmd_dev_list {
    struct { const char *mitigation_dev_id; } mitigation_dev_id;
    int max_mitigation_level;
};
struct tmd_get_dev_list_resp {
    struct { int result; } resp;
    int mitigation_device_list_len;
    struct tmd_dev_list mitigation_device_list[4];
};
struct tmd_get_dev_list_req { int id; };
struct qmi_txn { int id; };
static struct tmd_get_dev_list_resp response;
static struct device device;
static struct qmi_tmd_client client = { .dev = &device, .mutex = PTHREAD_MUTEX_INITIALIZER };
static int fail_at = -1, attempted;
static bool race;
static _Thread_local bool updater;
static pthread_t writer;
static sem_t entering_mutex;

static pthread_mutex_t *lock(pthread_mutex_t *mutex)
{
    if (updater)
        assert(sem_post(&entering_mutex) == 0);
    assert(pthread_mutex_lock(mutex) == 0);
    return mutex;
}

static void unlock(pthread_mutex_t **mutex)
{
    assert(pthread_mutex_unlock(*mutex) == 0);
}

#define guard(type) pthread_mutex_t *held __attribute__((cleanup(unlock), unused)) = lock
#define scoped_guard(type, mutex) \
    for (pthread_mutex_t *held __attribute__((cleanup(unlock))) = lock(mutex), *once = held; \
         once; once = NULL)
#define QMI_RESULT_SUCCESS_V01 0
#define QMI_TMD_DEV_ID_LEN_MAX 32
#define IS_ERR(p) false
#define PTR_ERR(p) (-ENOMEM)
#define thermal_of_cooling_device_register(n, i, l, t, ops) ((void)(n), NULL)
#define __free(x)
#define kzalloc_obj(...) (&response)
#define qmi_txn_init(h, t, ei, r) ((void)(t), 0)
#define qmi_send_request(h, addr, t, id, len, ei, req) ((void)(req), 0)
#define qmi_txn_wait(...) 0
#define qmi_txn_cancel(...) ((void)0)
#define min(a,b) ((a) < (b) ? (a) : (b))
static int qmi_tmd_send_state_request(struct qmi_tmd *tmd, int state);
"""

QMI_CASES = r"""
static void *set_state(void *cdev)
{
    updater = true;
    assert(qmi_tmd_set_cur_state(cdev, 3) == 0);
    return NULL;
}

static int qmi_tmd_send_state_request(struct qmi_tmd *tmd, int state)
{
    assert(pthread_mutex_trylock(&client.mutex) == EBUSY);
    if (race) {
        race = false;
        assert(pthread_create(&writer, NULL, set_state, tmd->cdev) == 0);
        assert(sem_wait(&entering_mutex) == 0);
    }
    int index = tmd - client.tmds;
    attempted |= 1 << index;
    if (index == fail_at)
        return -ETIMEDOUT;
    tmd->remote = state;
    return 0;
}

int main(void)
{
    const char *names[] = { "cdsp_hw", "cdsp_sw", "cdsp_sw_hvx", "cdsp_sw_hmx" };
    struct thermal_cooling_device devices[4];
    client.num_tmds = response.mitigation_device_list_len = 4;
    for (int i = 0; i < 4; i++) {
        devices[i].devdata = &client.tmds[i];
        client.tmds[i] = (struct qmi_tmd) {
            .name = names[i], .cdev = &devices[i], .cur_state = 1, .max_state = 9,
            .qmi_tmd_cli = &client,
        };
        response.mitigation_device_list[i] = (struct tmd_dev_list) { { names[i] }, 9 };
    }

    assert(sem_init(&entering_mutex, 0, 0) == 0);
    race = true;
    qmi_tmd_svc_arrive(&client.svc_arrive_work);
    assert(pthread_join(writer, NULL) == 0);
    assert(client.tmds[0].cur_state == 3 && client.tmds[0].remote == 3);
    printf("QMI concurrent replay: cache=%u firmware=%u\n",
           client.tmds[0].cur_state, client.tmds[0].remote);

    for (int i = 0; i < 4; i++) {
        fail_at = i;
        attempted = 0;
        client.tmds[i].remote = 0;
        qmi_tmd_svc_arrive(&client.svc_arrive_work);
        assert(attempted == 0xf && !client.tmds[i].state_valid);
        printf("QMI endpoint %d failed: attempted=0x%x\n", i, attempted);
        fail_at = -1;
        assert(qmi_tmd_set_cur_state(&devices[i], client.tmds[i].cur_state) == 0);
        assert(client.tmds[i].remote == client.tmds[i].cur_state);
    }
    assert(sem_destroy(&entering_mutex) == 0);
}
"""

GLINK_STUBS = r"""
struct glink_channel {
    const char *name;
    int refcount, lcid, rcid;
    bool closing;
    void *rpdev;
};
struct qcom_glink { struct glink_channel *lcids[3]; bool idr_lock; };
struct glink_msg { int cmd, param1, param2; char data[32]; };
struct rpmsg_channel_info { char name[32]; int src, dst; };
static bool inject_ack;
static int unregister_count;
static void after_unlock(struct qcom_glink *glink);
#define spin_lock_irqsave(l,f) do { assert(!*(l)); *(l) = true; (f) = 0; } while (0)
#define spin_unlock_irqrestore(l,f) do { (void)(f); *(l) = false; after_unlock(glink); } while (0)
#define DEFINE_RAW_FLEX(type, name, field, size) type storage, *name = &storage
#define GLINK_CMD_OPEN 2
#define ALIGN(n,a) (((n) + (a) - 1) & ~((a) - 1))
#define cpu_to_le16(x) (x)
#define cpu_to_le32(x) (x)
#define idr_alloc_cyclic(idr,ch,start,end,gfp) ((*(idr))[2] = (ch), 2)
#define idr_find(idr,id) ((*(idr))[id])
#define idr_remove(idr,id) ((*(idr))[id] = NULL)
#define strscpy_pad(dst,src,n) strcpy(dst,src)
#define RPMSG_ADDR_ANY -1
#define rpmsg_unregister_device(dev,info) (++unregister_count)
#define kref_get(r) (++*(r))
#define kref_put(r,release) (--*(r))
#define trace_qcom_glink_cmd_open_tx(...) ((void)0)
#define trace_qcom_glink_cmd_close_ack_rx(...) ((void)0)
#define WARN(cond,...) (cond)
#define wake_up_all(...) ((void)0)
#define qcom_glink_tx(g,r,len,...) ((void)(len), 0)
"""

GLINK_CASES = r"""
static void after_unlock(struct qcom_glink *glink)
{
    if (inject_ack && glink->lcids[2]) {
        inject_ack = false;
        qcom_glink_rx_close_ack(glink, 1);
    }
}

int main(void)
{
    for (int early = 0; early <= 1; early++) {
        struct qcom_glink link = { 0 };
        struct glink_channel channel = { "test", 2, 1, 7, true, &link };
        link.lcids[1] = &channel;
        inject_ack = early;
        unregister_count = 0;
        assert(qcom_glink_send_open_req(&link, &channel) == 0);
        if (!early)
            qcom_glink_rx_close_ack(&link, 1);
        assert(!link.lcids[1] && link.lcids[2] == &channel && channel.lcid == 2);
        assert(!channel.closing && channel.rpdev && unregister_count == 0);
        assert(channel.refcount == 2);
        printf("GLINK old ACK at unlock=%d: LCID=%d, unregisters=%d\n",
               early, channel.lcid, unregister_count);
    }
}
"""

RM_STUBS = r"""
typedef int spinlock_t;
typedef int64_t ktime_t;
enum hrtimer_restart { HRTIMER_NORESTART };
struct hrtimer { ktime_t expires; };
struct work_struct { bool queued; };
struct device { void *driver_data; };
struct rpmsg_device { struct device dev; };
struct dev_pm_qos_request { int value; };
static u64 qtimer_ticks;
static ktime_t clock_ns;
#define NSEC_PER_SEC 1000000000ULL
#define DIV_ROUND_UP_ULL(n,d) (((n) + (d) - 1) / (d))
#define __arch_counter_get_cntvct() qtimer_ticks
#define ktime_get_boottime() clock_ns
#define ktime_add_ns(base,delta) ((base) + (delta))
#define ktime_before(a,b) ((a) < (b))
#define hrtimer_start(t,when,mode) ((t)->expires = (when))
#define hrtimer_try_to_cancel(t) ((t)->expires = 0)
#define queue_work(wq,w) ((w)->queued = true)
#define spin_lock_irqsave(l,f) ((f) = 0)
#define spin_unlock_irqrestore(l,f) ((void)(f))
#define smp_load_acquire(p) (*(p))
#define dev_warn_ratelimited(...) ((void)0)
#define dev_pm_qos_request_active(p) ((p)->value != 0)
#define dev_pm_qos_remove_request(p) ((p)->value = 0)
#define dev_pm_qos_add_request(dev,p,type,v) ((p)->value = (v), 0)
static u32 get_unaligned_le32(const void *p) { u32 x; memcpy(&x, p, 4); return x; }
static u64 get_unaligned_le64(const void *p) { u64 x; memcpy(&x, p, 8); return x; }
"""

RM_CASES = r"""
static void expect_votes(struct qcom_cdsprm *rm, int level)
{
    for (int i = 0; i < 2; i++)
        assert(rm->cpus[i].qos.value == level);
}

static void run_work(struct qcom_cdsprm *rm)
{
    assert(rm->work.queued);
    rm->work.queued = false;
    qcom_cdsprm_work(&rm->work);
}

static void request(struct qcom_cdsprm *rm, u32 flag, unsigned ms, int expected)
{
    struct rpmsg_device rp = { .dev.driver_data = rm };
    u64 end = qtimer_ticks + ms * (u64)(CDSPRM_QTIMER_HZ / 1000);
    u32 msg[] = { CDSPRM_FEATURE_QOS, flag, (u32)end, (u32)(end >> 32), 20 };
    assert(qcom_cdsprm_callback(&rp, msg, sizeof(msg), NULL, 0) == expected);
}

int main(void)
{
    struct qcom_cdsprm *rm = calloc(1, sizeof(*rm) + 2 * sizeof(*rm->cpus));
    assert(rm);
    rm->num_cpus = 2;
    rm->latency_us = 70;
    rm->max_ticks = CDSPRM_QTIMER_HZ / 50;
    const unsigned intervals[] = { 1, 15, 19, 20 };
    request(rm, CDSPRM_QOS_ENABLE, 21, -ERANGE);
    for (unsigned i = 0; i < sizeof(intervals) / sizeof(*intervals); i++) {
        unsigned ms = intervals[i];
        request(rm, CDSPRM_QOS_ENABLE, ms, 0);
        assert(rm->expiry.expires - clock_ns == ms * 1000000LL);
        run_work(rm);
        expect_votes(rm, 70);
        clock_ns = rm->expiry.expires;
        qtimer_ticks += ms * (u64)(CDSPRM_QTIMER_HZ / 1000);
        assert(qcom_cdsprm_expire(&rm->expiry) == HRTIMER_NORESTART);
        run_work(rm);
        expect_votes(rm, 0);
        printf("CDSP RM: %u ms deadline, 70 us votes cleared at expiry\n", ms);
    }

    request(rm, CDSPRM_QOS_ENABLE, 1, 0);
    run_work(rm);
    clock_ns = rm->expiry.expires;
    qtimer_ticks += CDSPRM_QTIMER_HZ / 1000;
    qcom_cdsprm_expire(&rm->expiry);
    request(rm, CDSPRM_QOS_ENABLE, 20, 0);
    run_work(rm);
    expect_votes(rm, 70);
    request(rm, CDSPRM_QOS_DISABLE, 0, 0);
    run_work(rm);
    assert(!rm->expiry.expires);
    expect_votes(rm, 0);
    free(rm);
}
"""


def functions(source, *signatures):
    return "\n".join(extract_function(source, signature)[0] for signature in signatures)


def run(work, name, *pieces):
    source = work / f"{name}.c"
    binary = work / name
    source.write_text("\n".join((COMMON, *pieces)))
    subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-pthread", source, "-o", binary],
                   check=True)
    subprocess.run([binary], check=True, timeout=10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path)
    parser.add_argument("--work", required=True, type=Path)
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)

    qmi = (args.tree / "drivers/soc/qcom/qmi_tmd.c").read_text()
    run(args.work, "qmi", QMI_STUBS,
        functions(qmi, "static int qmi_tmd_set_cur_state(", "static int qmi_tmd_register(",
                  "static void qmi_tmd_svc_arrive("), QMI_CASES)

    glink = (args.tree / "drivers/rpmsg/qcom_glink_native.c").read_text()
    run(args.work, "glink", GLINK_STUBS,
        functions(glink, "static int qcom_glink_send_open_req(",
                  "static void qcom_glink_remove_rpmsg_device(",
                  "static void qcom_glink_rx_close_ack("), GLINK_CASES)

    rm = (args.tree / "drivers/soc/qcom/qcom_cdsp_rm.c").read_text()
    run(args.work, "rm", RM_STUBS,
        rm[rm.index("#define CDSPRM_FEATURE_QOS"):rm.index("static int qcom_cdsprm_probe(")],
        RM_CASES)


if __name__ == "__main__":
    main()
