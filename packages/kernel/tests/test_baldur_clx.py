#!/usr/bin/env python3
"""Exercise the CLX policy in the actual patched MSM driver functions."""
import os
import re
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


def function(source, signature):
    start = source.index(signature)
    return source[start:source.index("\n}", start) + 2]


def run_cases(driver, cases):
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "clx.c"
        binary = source.with_suffix("")
        source.write_text(driver + cases)
        compiler = shlex.split(os.environ.get("CC", "cc"))
        subprocess.run(compiler + ["-std=gnu11", "-Wall", "-Werror", str(source),
                                    "-o", str(binary)], check=True, timeout=30)
        subprocess.run([str(binary)], check=True, timeout=10)


class BaldurClxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tree = Path(os.environ["KERNEL_TREE"]) / "drivers/gpu/drm/msm"
        makefile = Path(os.environ["KERNEL_TREE"]) / "Makefile"
        cls.legacy = re.search(r"^PATCHLEVEL\s*=\s*2$", makefile.read_text(), re.M) is not None
        cls.msm = (tree / "msm_drv.c").read_text()
        cls.hfi = (tree / "adreno/a6xx_hfi.c").read_text()
        cls.gmu = (tree / "adreno/a6xx_gmu.c").read_text()

    def test_board_gate_and_required_firmware_tables(self):
        self.assertNotIn("module_param(baldur_clx", self.msm)
        self.assertNotIn("baldur_clx_disabled", self.hfi + self.gmu)
        stubs = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#define container_of(p, type, field) ((type *)((char *)(p) - offsetof(type, field)))
#define DRM_DEV_ERROR(...) do {} while (0)
#define GFP_KERNEL 0
#define kfree free
struct a6xx_gmu { bool baldur_clx_attempted; void *dev; };
struct a6xx_hfi_clx_table_v2_cmd { int version; };
struct a6xx_hfi_limits_tbl { int limit; };
struct a6xx_limits_tbl { unsigned int count; struct a6xx_hfi_limits_tbl *tbl; };
struct a6xx_info {
    const struct a6xx_hfi_clx_table_v2_cmd *clx_tbl;
    const struct a6xx_limits_tbl *limits_tbl;
};
struct adreno_info { const struct a6xx_info *a6xx; };
struct adreno_gpu { const struct adreno_info *info; };
struct a6xx_gpu { struct adreno_gpu base; struct a6xx_gmu gmu; };
struct a6xx_hfi_table_entry { unsigned int count, stride; char data[0]; };
struct a6xx_hfi_table { int type; struct a6xx_hfi_table_entry entry[0]; };
enum { HFI_FEATURE_CLX = 1, HFI_H2F_MSG_CLX_TBL, HFI_FEATURE_IFF_PCLX,
       HFI_H2F_MSG_TABLE, HFI_TABLE_LIMITS_MIT };
static const char *board;
static int sends, fail_at;
static bool of_machine_is_compatible(const char *name) { return !strcmp(board, name); }
static void *kzalloc(size_t size, int flags) { return calloc(1, size); }
static int send(int opcode) { assert(opcode == ++sends); return sends == fail_at ? -EIO : 0; }
static int a6xx_hfi_feature_ctrl_msg(struct a6xx_gmu *gmu, int feature, int enable, int data)
{
    assert(enable == 1 && data == 0);
    return send(feature);
}
static int a6xx_hfi_send_msg(struct a6xx_gmu *gmu, int id, void *msg, size_t size,
                            void *response, size_t response_size)
{
    if (id == HFI_H2F_MSG_CLX_TBL) {
        struct a6xx_hfi_clx_table_v2_cmd *tbl = msg;
        assert(size == sizeof(*tbl) && tbl->version == 2);
    } else {
        struct a6xx_hfi_table *tbl = msg;
        struct a6xx_hfi_table_entry *entry = &tbl->entry[0];
        struct a6xx_hfi_limits_tbl value;
        assert(tbl->type == HFI_TABLE_LIMITS_MIT && entry->count == 1);
        assert(entry->stride == sizeof(value) / 4);
        assert(size == sizeof(*tbl) + sizeof(*entry) + sizeof(value));
        memcpy(&value, entry->data, sizeof(value));
        assert(value.limit == 42);
    }
    return send(id);
}
"""
        driver = "\n".join(function(src, signature) for src, signature in (
            (self.msm, "bool msm_baldur_clx_required("),
            (self.hfi, "static int a6xx_hfi_enable_iff_pclx("),
            (self.hfi, "static int a6xx_hfi_enable_clx("),
        ))
        cases = ("\n#define LEGACY_CLX 1\n" if self.legacy else "") + r"""
int main(void)
{
    struct a6xx_hfi_clx_table_v2_cmd clx = { .version = 2 };
    struct a6xx_hfi_limits_tbl limit = { .limit = 42 };
    struct a6xx_limits_tbl limits = { .count = 1, .tbl = &limit };
    struct a6xx_info info = { .clx_tbl = &clx, .limits_tbl = &limits };
    struct adreno_info adreno = { .a6xx = &info };
    struct a6xx_gpu gpu = { .base.info = &adreno };

#ifdef LEGACY_CLX
    board = "lenovo,elden";
    assert(a6xx_hfi_enable_clx(&gpu.gmu) == 0 && sends == 0 && !gpu.gmu.baldur_clx_attempted);
    board = "qcom,kaanapali";
    assert(a6xx_hfi_enable_clx(&gpu.gmu) == 0 && sends == 0 && !gpu.gmu.baldur_clx_attempted);
#else
    /* Outside Baldur, the GPU catalogue controls CLX and optional IFF/PCLX. */
    board = "lenovo,elden";
    info.clx_tbl = NULL;
    assert(a6xx_hfi_enable_clx(&gpu.gmu) == 0 && sends == 0 && !gpu.gmu.baldur_clx_attempted);
    board = "qcom,kaanapali";
    info.clx_tbl = &clx;
    info.limits_tbl = NULL;
    assert(a6xx_hfi_enable_clx(&gpu.gmu) == 0 && sends == 2 && !gpu.gmu.baldur_clx_attempted);
    info.limits_tbl = &limits;
    sends = 0;
    assert(a6xx_hfi_enable_clx(&gpu.gmu) == 0 && sends == 4 && !gpu.gmu.baldur_clx_attempted);
    sends = 0;
    fail_at = 2;
    assert(a6xx_hfi_enable_clx(&gpu.gmu) == -EIO && sends == 2 && !gpu.gmu.baldur_clx_attempted);
#endif

    board = "lenovo,baldur";
    for (fail_at = 1; fail_at <= 4; fail_at++) {
        sends = 0;
        assert(a6xx_hfi_enable_clx(&gpu.gmu) == -EIO && sends == fail_at);
        assert(gpu.gmu.baldur_clx_attempted);
    }
    fail_at = 0;
    sends = 0;
    info.limits_tbl = NULL;
    assert(a6xx_hfi_enable_clx(&gpu.gmu) == -EINVAL && sends == 0);
    info.limits_tbl = &limits;
    info.clx_tbl = NULL;
    assert(a6xx_hfi_enable_clx(&gpu.gmu) == -EINVAL && sends == 0);
    info.clx_tbl = &clx;
    for (int boot = 0; boot < 2; boot++) {
        sends = 0;
        gpu.gmu.baldur_clx_attempted = false;
        assert(a6xx_hfi_enable_clx(&gpu.gmu) == 0 && sends == 4 && gpu.gmu.baldur_clx_attempted);
    }
    return 0;
}
"""
        run_cases(stubs + driver, cases)

    def test_resume_retries_only_with_clx(self):
        stubs = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#define dev_err(...) do { errors++; } while (0)
struct a6xx_gmu { bool baldur_clx_attempted; void *dev; };
struct a6xx_gpu { struct a6xx_gmu gmu; };
static bool baldur;
static int calls, slept, errors, result[2];
static void msleep(int delay) { assert(delay == 400); slept++; }
static int a6xx_gmu_resume_once(struct a6xx_gpu *gpu, bool force_cold)
{
    assert(calls < 2 && force_cold == (calls == 1));
    gpu->gmu.baldur_clx_attempted = baldur;
    return result[calls++];
}
"""
        driver = function(self.gmu, "int a6xx_gmu_resume(")
        cases = r"""
static void check(bool target, int first, int retry, int expected, int n, int logged)
{
    struct a6xx_gpu gpu = { 0 };
    baldur = target;
    calls = slept = errors = 0;
    result[0] = first;
    result[1] = retry;
    assert(a6xx_gmu_resume(&gpu) == expected);
    assert(calls == n && slept == n - 1 && errors == logged);
    assert(gpu.gmu.baldur_clx_attempted == target);
}
int main(void)
{
    check(false, 0, 0, 0, 1, 0);
    check(false, -ETIMEDOUT, 0, -ETIMEDOUT, 1, 0);
    check(true, 0, 0, 0, 1, 0);
    check(true, -ETIMEDOUT, 0, 0, 2, 0);
    check(true, -ETIMEDOUT, -ETIMEDOUT, -ETIMEDOUT, 2, 1);
    check(true, -EIO, 0, -EIO, 1, 1);
    return 0;
}
"""
        run_cases(stubs + driver, cases)


if __name__ == "__main__":
    unittest.main()
