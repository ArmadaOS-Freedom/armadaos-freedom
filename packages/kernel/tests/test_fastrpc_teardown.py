#!/usr/bin/env python3
"""Exercise FastRPC completion and removal ordering with host-side stubs."""

import argparse
import subprocess
from pathlib import Path

from test_q6apm_lifecycle import extract_function


STUBS = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <linux/list.h>

#define ERESTARTSYS 512
#define FASTRPC_INIT_HANDLE 1
#define IS_ERR(p) false
#define PTR_ERR(p) (-ENOMEM)
#define spin_lock(l) ((void)0)
#define spin_unlock(l) ((void)0)
#define spin_lock_irqsave(l, f) ((void)(l), (f) = 0)
#define spin_unlock_irqrestore(l, f) ((void)(f))
#define dev_warn_ratelimited(...) ((void)0)
#define fatal_signal_pending(t) false
#define dma_wmb() ((void)0)
#define dma_rmb() ((void)0)
#define complete(p) (++*(p))
#define wait_for_completion_timeout(p, t) (*(p))
#define wait_for_completion_interruptible(p) (!*(p))
#define fastrpc_get_args(k, c) 0
#define fastrpc_put_args(c, k) (++copies, 0)
#define fastrpc_restore_interrupted(...) NULL
#define fastrpc_context_alloc(fl, ...) new_context(fl)
#define fastrpc_invoke_send(ctx, ...) send_call(ctx)

struct fastrpc_invoke_args;
struct fastrpc_channel_ctx { bool stopping; int lock; };
struct fastrpc_user {
    struct fastrpc_channel_ctx *cctx;
    struct list_head pending;
    bool sctx;
};
struct fastrpc_invoke_ctx {
    struct list_head node;
    bool awaiting_reply, interrupted;
    int work, retval, refs;
};
static struct fastrpc_channel_ctx channel;
static struct fastrpc_user user = { .cctx = &channel, .sctx = true };
static struct fastrpc_invoke_ctx call;
static int copies;
static enum { REMOVE, REPLY, DSP_EPIPE, NO_REPLY, SEND_FAIL } scenario;

static struct fastrpc_invoke_ctx *new_context(struct fastrpc_user *fl)
{
    call = (struct fastrpc_invoke_ctx){ .refs = 1 };
    list_add_tail(&call.node, &fl->pending);
    return &call;
}

static void fastrpc_context_put(struct fastrpc_invoke_ctx *ctx)
{
    assert(ctx->refs > 0);
    ctx->refs--;
}

static int send_call(struct fastrpc_invoke_ctx *ctx);
"""

CASES = r"""
static void stop_channel(void)
{
    channel.stopping = true;
    fastrpc_notify_users(&user);
}

static int send_call(struct fastrpc_invoke_ctx *ctx)
{
    if (scenario == SEND_FAIL)
        return -EPIPE;
    ctx->refs++;
    ctx->awaiting_reply = true;
    if (scenario == REMOVE) {
        stop_channel();
    } else if (scenario == REPLY || scenario == DSP_EPIPE) {
        /* The callback wins the lock. Defer the worker until after removal. */
        assert(fastrpc_context_claim_reply(ctx));
        ctx->retval = scenario == REPLY ? 0 : -EPIPE;
        complete(&ctx->work);
        stop_channel();
    }
    return 0;
}

static void check(int event, bool kernel, int expected)
{
    scenario = event;
    copies = 0;
    channel.stopping = false;
    INIT_LIST_HEAD(&user.pending);
    assert(fastrpc_internal_invoke(&user, kernel, 2, 0, NULL) == expected);
    assert(copies == (event == REPLY));
    if (event == REPLY || event == DSP_EPIPE || event == SEND_FAIL)
        assert(list_empty(&user.pending));
    if (!channel.stopping)
        stop_channel();
    fastrpc_reclaim_pending(&user);
    assert(list_empty(&user.pending));
    if (event == REPLY || event == DSP_EPIPE)
        fastrpc_context_put(&call); /* reply worker */
    printf("event=%d kernel=%d remaining refs=%d\n", event, kernel, call.refs);
    assert(!call.refs && !call.awaiting_reply);
}

int main(void)
{
    setbuf(stdout, NULL);
    for (int kernel = 0; kernel <= 1; kernel++) {
        check(REMOVE, kernel, -EPIPE);
        check(REPLY, kernel, 0);
        check(DSP_EPIPE, kernel, -EPIPE);
        check(NO_REPLY, kernel, kernel ? -ETIMEDOUT : -ERESTARTSYS);
        check(SEND_FAIL, kernel, -EPIPE);
    }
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
        "static void fastrpc_notify_users(",
        "static void fastrpc_reclaim_pending(",
        "static int fastrpc_internal_invoke(",
    )
    bodies = [extract_function(source, sig)[0] for sig in signatures]
    args.work.mkdir(parents=True, exist_ok=True)
    test = args.work / "fastrpc.c"
    binary = args.work / "fastrpc"
    test.write_text("\n".join([STUBS, *bodies, CASES]))
    subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-I",
                    args.tree / "tools/include", test, "-o", binary], check=True)
    subprocess.run([binary], check=True)


if __name__ == "__main__":
    main()
