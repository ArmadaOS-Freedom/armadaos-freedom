#!/usr/bin/env python3
"""Run the patched Elden PAS handshake against simulated firmware and failures."""

from pathlib import Path
import subprocess
import sys
import tempfile

source = (Path(sys.argv[1]) / 'drivers/remoteproc/qcom_q6v5_pas.c').read_text()


def section(start, end):
    pos = source.index(start)
    return source[pos:source.index(end, pos)]


stubs = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <errno.h>
#include <string.h>
#define BIT(n) (1U << (n))
#define GENMASK(h,l) (((2U << (h))-1) & ~(BIT(l)-1))
#define USEC_PER_MSEC 1000
#define READ_ONCE(x) (x)
#define RPROC_RUNNING 2
#define dev_warn(...) ((void)0)
#define dev_info(...) ((void)0)
typedef uint32_t u32;
struct rproc { unsigned state; const char *firmware; };
struct qcom_pas {
    struct rproc *rproc;
    struct { bool running, handover_issued; int state, path; } q6v5;
    bool soccp_held, soccp_requested;
    int xo, proxy_pds, proxy_pd_count, dstate, dstate_reg, soccp_spare;
};
static u32 fw_first, fw_active, spare_bit, fw_last, req[16];
static int reqs, fail_at, domains, xo, bw, fail_power, reads;
static int qcom_smem_state_update_bits(int state, u32 mask, u32 value)
{
    assert(mask == 0x600 && !(value & ~mask) && value != mask);
    assert(domains == 1 && xo == 1 && bw == 1200 && reqs < 16);
    req[reqs++] = value;
    return reqs == fail_at ? -EIO : 0;
}
#define qcom_pas_pds_enable(...) (fail_power == 1 ? -EIO : (++domains, 0))
#define qcom_pas_pds_disable(...) (--domains)
#define clk_prepare_enable(...) (fail_power == 2 ? -EIO : (++xo, 0))
#define clk_disable_unprepare(...) (--xo)
#define icc_set_bw(path, avg, peak) (fail_power == ((avg) ? 3 : 4) ? -EIO : (bw = (avg), 0))
#define regmap_read(map, reg, val) (*(val) = fw_first, 0)
#define regmap_read_poll_timeout(map, reg, v, cond, delay, budget) \
    ((v) = req[reqs-1] == 0x400 ? fw_active : fw_last, (cond) ? 0 : -ETIMEDOUT)
#define readl_poll_timeout(addr, v, cond, delay, budget) \
    (++reads, (v) = spare_bit, (cond) ? 0 : -ETIMEDOUT)
'''

checks = r'''
static void clean(struct qcom_pas *p)
{
    assert(!p->soccp_held && !domains && !xo && !bw);
}
static void retry(struct qcom_pas *p)
{
    assert(p->soccp_held && domains == 1 && xo == 1 && bw == 1200);
    assert(soccp_cycle(p, false) == -EBUSY);
    fw_last = 8;
    fail_power = fail_at = 0;
    assert(soccp_cycle(p, true) == 0);
    assert(req[reqs-2] == 0 && req[reqs-1] == 0x200);
    clean(p);
    reqs = 0;
}
int main(void)
{
    struct rproc rp = {RPROC_RUNNING, "qcom/sm8750/lenovo/elden/soccp.mbn"};
    struct qcom_pas p = {.rproc = &rp, .q6v5.running = true};
    fw_first = 1; fw_active = 2; spare_bit = 1; fw_last = 8;
    assert(soccp_cycle(&p, false) == -EAGAIN);
    p.q6v5.handover_issued = true;
    assert(soccp_cycle(&p, true) == -EBUSY);
    for (fw_first = 0; fw_first < 16; fw_first++) {
        if (fw_first != 1 && fw_first != 8)
            assert(soccp_cycle(&p, false) == -EBUSY);
    }
    fw_first = 1;
    for (fail_power = 1; fail_power < 4; fail_power++) {
        assert(soccp_cycle(&p, false) == -EIO);
        clean(&p);
    }
    assert(!reqs && !reads);
    fail_power = 0;
    for (fw_active = 2; fw_active <= 4; fw_active += 2) {
        assert(!soccp_cycle(&p, false));
        assert(reqs == 2 && req[0] == 0x400 && req[1] == 0x200);
        clean(&p);
        reqs = 0;
    }
    fw_active = 1;
    assert(soccp_cycle(&p, false) == -ETIMEDOUT && reads == 2);
    assert(req[1] == 0x200);
    clean(&p);
    fw_first = fw_active = 8;
    assert(soccp_cycle(&p, false) == -ETIMEDOUT);
    retry(&p);
    fw_first = 1; fw_active = 2; spare_bit = 0;
    assert(soccp_cycle(&p, false) == -ETIMEDOUT && reads == 3);
    clean(&p);
    spare_bit = 1; fw_last = 1;
    assert(soccp_cycle(&p, false) == -ETIMEDOUT);
    retry(&p);
    fail_at = 1;
    assert(soccp_cycle(&p, false) == -EIO);
    clean(&p);
    fail_at = 2; reqs = 0;
    assert(soccp_cycle(&p, false) == -EIO && req[2] == 0);
    retry(&p);
    fail_power = 4;
    assert(soccp_cycle(&p, false) == -EIO);
    retry(&p);
    return 0;
}
'''

with tempfile.TemporaryDirectory() as work:
    path = Path(work) / 'soccp.c'
    path.write_text(stubs + section('#define SOCCP_DSTATE_MASK', 'static int qcom_pas_boot_vote')
                    + section('#define SOCCP_WAKE', '/* Pong is diagnostic')
                    + section('static int soccp_request(', 'static void soccp_phase(') + checks)
    binary = path.with_suffix('')
    subprocess.run(['cc', '-std=gnu11', '-Wall', '-Werror', str(path), '-o', str(binary)], check=True)
    subprocess.run([str(binary)], check=True)
print('Elden SoCCP handshake checks passed')
