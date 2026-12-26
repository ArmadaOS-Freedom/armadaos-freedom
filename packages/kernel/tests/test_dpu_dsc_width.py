#!/usr/bin/env python3
"""Run the DPU's DSC timing branch with padded and unpadded line lengths."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

from test_dpu_rotation import function


PREFIX = r"""
#include <assert.h>
#include <stdbool.h>
#include <string.h>
#define INTF_DP 1
#define DIV_ROUND_UP(n, d) (((n) + (d) - 1) / (d))
#define drm_dsc_get_bpp_int(d) ((d)->bpp)
#define msm_dsc_get_bytes_per_line(d) ((d)->bytes)
#define dpu_encoder_get_dsc_config(d) (d)
#define of_machine_is_compatible(n) (!strcmp(n, board))
struct drm_dsc_config { int bits_per_component, dsc_version_minor, bpp, bytes; };
struct cap { int type; };
struct intf { struct cap *cap; };
struct enc { struct intf *hw_intf; struct drm_dsc_config *parent; };
struct timing { int compression_en, width, xres, dce_bytes_per_line; };

static void check(const char *board, int dp, int compressed, int width,
                  int bpc, int minor, int bytes, int expected) {
    struct drm_dsc_config cfg = {bpc, minor, 8, bytes};
    struct cap cap = {dp};
    struct intf hw = {&cap};
    struct enc enc = {&hw, &cfg}, *phys_enc = &enc;
    struct timing t = {compressed, width, width, 0}, *timing = &t;
"""

CASES = r"""
    assert(t.width == expected && t.xres == expected);
    assert(t.dce_bytes_per_line == (dp || !compressed ? 0 : bytes));
}
int main(void) {
    check("lenovo,elden",   0, 1,  952, 10, 2,  956, 255);
    check("lenovo,elden",   0, 1,  952, 10, 1,  956, 254);
    check("lenovo,elden",   0, 1,  952,  8, 2,  956, 318);
    check("lenovo,baldur",  0, 1,  952, 10, 2,  952, 254);
    check("lenovo,tb710fu", 0, 1, 1600,  8, 1, 1600, 534);
    check("lenovo,tb710fu", 0, 1, 1600, 10, 2, 1600, 427);
    check("other",          0, 1,  952, 10, 2,  956, 254);
    check("lenovo,elden",   1, 1,  952, 10, 2,  956, 952);
    check("lenovo,elden",   0, 0,  952, 10, 2,  956, 952);
    return 0;
}
"""


def main():
    tree = Path(os.environ["KERNEL_TREE"])
    source = tree / "drivers/gpu/drm/msm/disp/dpu1/dpu_encoder_phys_vid.c"
    body = function(source.read_text(), "drm_mode_to_intf_timing_params")
    start = body.index("if (phys_enc->hw_intf->cap->type != INTF_DP && timing->compression_en)")
    branch = body[start:body.rindex("}")]
    compiler = shlex.split(os.environ.get("CC", "cc"))
    with tempfile.TemporaryDirectory() as directory:
        binary = Path(directory) / "dsc-width"
        subprocess.run(compiler + ["-Wall", "-Werror", "-std=gnu11", "-x", "c", "-",
                                   "-o", str(binary)], input=PREFIX + branch + CASES,
                       text=True, check=True, timeout=30)
        subprocess.run([binary], check=True, timeout=10)
    print("DPU DSC width: 9 cases passed")


if __name__ == "__main__":
    main()
