#!/usr/bin/env python3
"""Exercise FastRPC polling, completion and removal with host-side stubs."""

import argparse
import subprocess
from pathlib import Path

from test_q6apm_lifecycle import extract_function


STUBS = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <linux/list.h>
#include "fastrpc.h"

#define ERESTARTSYS 512
#define FASTRPC_INIT_HANDLE 1
#define FASTRPC_MAX_STATIC_HANDLE 20
#define FASTRPC_CTXID_MASK 0xff0
#define FASTRPC_CTXID_SEQ_SHIFT 16
#define FASTRPC_POLL_RESPONSE 0xdecaf
#define FASTRPC_POLL_MAX_TIMEOUT_US 10000
#define USER_PD 1
#define __user
#define IS_ERR(p) false
#define PTR_ERR(p) (-ENOMEM)
#define spin_lock(l) ((void)0)
#define spin_unlock(l) ((void)0)
#define spin_lock_irqsave(l, f) ((void)(l), (f) = 0)
#define spin_unlock_irqrestore(l, f) ((void)(f))
#define dev_warn_ratelimited(...) ((void)0)
#define dev_dbg(...) ((void)0)
#define dma_wmb() ((void)0)
#define dma_rmb() ((void)0)
#define TASK_KILLABLE 1
#define TASK_FREEZABLE 2
#define DECLARE_COMPLETION_ONSTACK(name) struct completion name = { 0 }
#define complete(p) (++(p)->count)
#define completion_done(p) ((p)->count)
#define read_poll_timeout_atomic(op, val, condition, delay, timeout, before, addr) +    (poll_checks++, (val) = op(addr), (condition) ? 0 : -ETIMEDOUT)
#define wait_for_completion_timeout(p, t) ((p)->count)
#define up_read(l) do { assert(*(l)); *(l) = false; } while (0)
#define down_read(l) do { assert(!*(l)); *(l) = true; } while (0)
#define fastrpc_context_alloc(fl, sc, args) new_context(fl, args)
#define fastrpc_invoke_send(ctx, kernel, handle, work) send_call(ctx, work)

struct fastrpc_invoke_args;
struct fastrpc_channel_ctx {
    bool stopping, poll_mode_supported, device_lock;
    int lock, ctx_idr;
    void *dev;
};
struct fastrpc_user {
    struct fastrpc_channel_ctx *cctx;
    struct list_head pending;
    bool sctx, poll_mode;
    int pd, lock;
};
struct completion { int count; };
struct fastrpc_invoke_ctx {
    struct fastrpc_channel_ctx *cctx;
    struct list_head node;
    bool awaiting_reply;
    struct completion *waiter;
    const struct fastrpc_invoke_args *args;
    int retval, refs, put_work;
    u32 *poll_addr;
    u64 ctxid;
};
struct rpmsg_device { struct fastrpc_channel_ctx *dev; };
struct fastrpc_invoke_rsp { u64 ctx; int retval; };
static struct fastrpc_channel_ctx channel;
static struct rpmsg_device rpmsg = { .dev = &channel };
static struct fastrpc_user user = { .cctx = &channel, .sctx = true };
static struct fastrpc_invoke_ctx call;
static u32 poll_word;
static unsigned input, output, dsp_result;
static int copies, poll_checks, reply_workers, sends;
static enum {
    REMOVE, REPLY, DSP_EPIPE, NO_REPLY, SEND_FAIL,
    POLL, POLL_REPLY, POLL_REMOVE, POLL_TIMEOUT, FREEZE, REMOVE_FROZEN,
} scenario;

#define dev_get_drvdata(dev) (*(dev))
#define idr_find(idr, id) ((id) == 1 ? &call : NULL)
#define schedule_work(work) (++reply_workers)

static struct fastrpc_invoke_ctx *new_context(struct fastrpc_user *fl,
                                            const struct fastrpc_invoke_args *args)
{
    call = (struct fastrpc_invoke_ctx){
        .refs = 1, .cctx = fl->cctx, .ctxid = (2ULL << FASTRPC_CTXID_SEQ_SHIFT) | 0x10,
        .args = args,
    };
    list_add_tail(&call.node, &fl->pending);
    return &call;
}

static void fastrpc_context_put(struct fastrpc_invoke_ctx *ctx)
{
    assert(ctx->refs > 0);
    ctx->refs--;
}

static int send_call(struct fastrpc_invoke_ctx *ctx, struct completion *work);
static int wait_for_completion_state(struct completion *work, unsigned state);

static int fastrpc_put_args(struct fastrpc_invoke_ctx *ctx, u32 kernel)
{
    *(unsigned *)(uintptr_t)ctx->args[1].ptr = dsp_result;
    copies++;
    return 0;
}

static int copy_from_user(void *dst, const void *src, size_t len)
{
    if (!src)
        return 1;
    memcpy(dst, src, len);
    return 0;
}

static const void *memchr_inv(const void *start, int value, size_t len)
{
    const unsigned char *bytes = start;

    for (size_t i = 0; i < len; i++)
        if (bytes[i] != value)
            return &bytes[i];
    return NULL;
}

static int fastrpc_get_args(u32 kernel, struct fastrpc_invoke_ctx *ctx, bool poll)
{
    if (poll)
        ctx->poll_addr = &poll_word;
    return 0;
}
"""

CASES = r"""
static void stop_channel(void)
{
    channel.stopping = true;
    fastrpc_notify_users(&user);
}

static int reply(u64 ctxid, int retval)
{
    struct fastrpc_invoke_rsp rsp = { .ctx = ctxid | USER_PD, .retval = retval };

    return fastrpc_rpmsg_callback(&rpmsg, &rsp, sizeof(rsp), NULL, 0);
}

static int wait_for_completion_state(struct completion *work, unsigned state)
{
    assert(!channel.device_lock && state == (TASK_KILLABLE | TASK_FREEZABLE));
    if (scenario == POLL_TIMEOUT || scenario == FREEZE) {
        assert(poll_checks == (scenario == POLL_TIMEOUT) && !work->count);
        assert(reply(call.ctxid, 0) == 0);
    }
    if (scenario == REMOVE_FROZEN) {
        stop_channel();
        fastrpc_reclaim_pending(&user);
        assert(!call.refs && !call.waiter && work->count);
    }
    return work->count ? 0 : -ERESTARTSYS;
}

static int send_call(struct fastrpc_invoke_ctx *ctx, struct completion *work)
{
    if (scenario == SEND_FAIL)
        return -EPIPE;
    sends++;
    dsp_result = *(unsigned *)(uintptr_t)ctx->args[0].ptr * 2;
    ctx->waiter = work;
    ctx->refs++;
    ctx->awaiting_reply = true;
    if (scenario == POLL || scenario == POLL_REPLY || scenario == POLL_REMOVE)
        poll_word = FASTRPC_POLL_RESPONSE;
    if (scenario == REMOVE || scenario == POLL_REMOVE) {
        stop_channel();
    } else if (scenario == REPLY || scenario == DSP_EPIPE || scenario == POLL_REPLY) {
        /* A stale reply arrives for the same IDR slot before the real reply. */
        assert(reply(ctx->ctxid - (1ULL << FASTRPC_CTXID_SEQ_SHIFT), 0) == -ENOENT);
        assert(ctx->awaiting_reply && !ctx->waiter->count);
        assert(reply(ctx->ctxid, scenario == REPLY ? 0 : -EPIPE) == 0);
    }
    return 0;
}

static void check(int event, bool kernel, u32 handle, bool poll, int expected)
{
    struct fastrpc_invoke_args args[] = {
        { .ptr = (uintptr_t)&input, .length = sizeof(input), .fd = -1 },
        { .ptr = (uintptr_t)&output, .length = sizeof(output), .fd = -1 },
    };

    scenario = event;
    copies = poll_checks = reply_workers = poll_word = 0;
    channel.stopping = false;
    INIT_LIST_HEAD(&user.pending);
    down_read(&channel.device_lock);
    assert(fastrpc_internal_invoke(&user, kernel, handle, 0x10100, args) == expected);
    up_read(&channel.device_lock);
    assert(poll_checks == poll);
    assert(copies == (expected == 0));
    if (event == NO_REPLY)
        assert(!call.waiter);
    if (event == REMOVE || event == POLL_REMOVE || event == NO_REPLY) {
        assert(!list_empty(&user.pending) && call.refs == 2 && call.awaiting_reply);
    } else {
        assert(list_empty(&user.pending));
    }
    if (!channel.stopping)
        stop_channel();
    fastrpc_reclaim_pending(&user);
    assert(list_empty(&user.pending));
    if (reply_workers) {
        assert(reply_workers == 1);
        fastrpc_context_put(&call);
    }
    printf("event=%d kernel=%d remaining refs=%d\n", event, kernel, call.refs);
    assert(!call.refs && !call.awaiting_reply);
}

static void check_reuse(void)
{
    input = 11;
    sends = 0;
    check(FREEZE, false, 21, false, 0);
    assert(output == 22 && sends == 1);
    printf("FastRPC resumed original: input=%u output=%u sends=%d\n", input, output, sends);

    input = 37;
    check(REPLY, false, 21, false, 0);
    assert(output == 74 && sends == 2);
    printf("FastRPC reused buffers: input=%u output=%u sends=%d\n", input, output, sends);
}

static void check_poll_ioctl(void)
{
    struct fastrpc_ioctl_set_option opt = {
        .request_id = FASTRPC_POLL_MODE, .value = FASTRPC_POLL_MODE_ENABLE,
    };
    char *argp = (char *)&opt;

    _Static_assert(sizeof(opt) == 32 && FASTRPC_IOCTL_SET_OPTION == 0xc020520c,
                   "FastRPC poll ioctl ABI changed");
    assert(fastrpc_set_option(&user, NULL) == -EFAULT);
    assert(fastrpc_set_option(&user, argp) == -EOPNOTSUPP);
    channel.poll_mode_supported = true;
    opt.request_id = 0;
    assert(fastrpc_set_option(&user, argp) == -EINVAL);
    opt.request_id = FASTRPC_POLL_MODE;
    opt.reserved[5] = 1;
    assert(fastrpc_set_option(&user, argp) == -EINVAL);
    opt.reserved[5] = 0;
    opt.value = 2;
    assert(fastrpc_set_option(&user, argp) == -EINVAL);
    opt.value = FASTRPC_POLL_MODE_ENABLE;
    assert(fastrpc_set_option(&user, argp) == 0 && user.poll_mode);
    opt.value = FASTRPC_POLL_MODE_DISABLE;
    assert(fastrpc_set_option(&user, argp) == 0 && !user.poll_mode);
    opt.value = FASTRPC_POLL_MODE_ENABLE;
    assert(fastrpc_set_option(&user, argp) == 0 && user.poll_mode);
}

int main(void)
{
    setbuf(stdout, NULL);
    for (int kernel = 0; kernel <= 1; kernel++) {
        check(REMOVE, kernel, 2, false, -EPIPE);
        check(REPLY, kernel, 2, false, 0);
        check(DSP_EPIPE, kernel, 2, false, -EPIPE);
        check(NO_REPLY, kernel, 2, false, kernel ? -ETIMEDOUT : -ERESTARTSYS);
        check(SEND_FAIL, kernel, 2, false, -EPIPE);
    }
    check_poll_ioctl();
    check(REPLY, false, 21, false, 0); /* Root PD */
    user.pd = USER_PD;
    check(REPLY, false, 20, false, 0);
    check(REPLY, true, 21, false, 0);
    check(POLL, false, 21, true, 0);
    check(POLL_REPLY, false, 21, true, -EPIPE);
    check(POLL_REMOVE, false, 21, true, -EPIPE);
    check(POLL_TIMEOUT, false, 21, true, 0);
    check(NO_REPLY, false, 21, true, -ERESTARTSYS);
    check(REMOVE_FROZEN, false, 2, false, -EPIPE);
    user.poll_mode = false;
    check_reuse();
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path)
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args()
    source = (args.tree / "drivers/misc/fastrpc.c").read_text()
    signatures = (
        "static bool fastrpc_context_claim_reply(",
        "static void fastrpc_context_complete(",
        "static int fastrpc_wait_for_response(",
        "static void fastrpc_notify_users(",
        "static void fastrpc_reclaim_pending(",
        "static bool fastrpc_poll_for_response(",
        "static int fastrpc_internal_invoke(",
        "static int fastrpc_set_option(",
        "static int fastrpc_rpmsg_callback(",
    )
    bodies = [extract_function(source, sig)[0] for sig in signatures]
    args.work.mkdir(parents=True, exist_ok=True)
    test = args.work / "fastrpc.c"
    binary = args.work / "fastrpc"
    test.write_text("\n".join([STUBS, *bodies, CASES]))
    subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-I",
                    args.tree / "tools/include", "-iquote", args.tree / "include/uapi/misc",
                    test, "-o", binary], check=True)
    subprocess.run([binary], check=True)


if __name__ == "__main__":
    main()
