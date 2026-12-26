#!/usr/bin/env python3
"""Run with a patched Linux source directory. No target hardware required."""
import re
import subprocess
import sys
import tempfile
from pathlib import Path


def main(root):
    source = (root / "drivers/power/supply/qcom_battmgr.c").read_text()
    expected = {"battery_soh": 36}
    for name, base in (("temp", 12), ("current", 14), ("voltage", 16),
                       ("soh", 22), ("cycle_count", 24), ("soc", 44)):
        for n in (1, 2):
            expected[f"fg{n}_{name}"] = base + n - 1
    for name, prop in expected.items():
        assert f"ELDEN_GAUGE({name}, {prop});" in source
        assert f"&elden_{name}.dev_attr.attr," in source
    assert "__ATTR(_name, 0444, elden_gauge_show, NULL)" in source
    assert "#define BATTMGR_ELDEN_PROPERTY_GET" in source
    assert re.search(r"#define BATTMGR_ELDEN_PROPERTY_GET\s+0x60\b", source)

    case = source.split("case BATTMGR_ELDEN_PROPERTY_GET:", 1)[1].split(
        "case BATTMGR_USB_PROPERTY_SET:", 1)[0]
    request = source.split("static int qcom_battmgr_request_property(", 1)[1]
    request = "static int qcom_battmgr_request_property(" + request.split("\n}", 1)[0] + "\n}"
    harness = r"""
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stddef.h>
typedef uint32_t u32;
#define le32_to_cpu(x) (x)
#define cpu_to_le32(x) (x)
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x, y) ((x) = (y))
#define lockdep_assert_held(x) ((void)0)
#define complete(x) (++*(x))
enum { PMIC_GLINK_OWNER_BATTMGR, PMIC_GLINK_REQ_RESP, BATTMGR_ELDEN_PROPERTY_GET = 96 };
struct qcom_battmgr {
    int elden_vendor_error, elden_vendor_ack;
    u32 elden_pending, elden_vendor_raw;
};
struct qcom_battmgr_property_request {
    struct { u32 owner, type, opcode; } hdr;
    u32 battery, property, value;
};
struct response { struct { u32 property, value, result; } intval; };
static void reply(struct qcom_battmgr *battmgr, struct response *resp, size_t payload_len)
{
    u32 property;
    @CASE@
}
static int mode;
static int qcom_battmgr_request(struct qcom_battmgr *b, struct qcom_battmgr_property_request *r,
                                size_t len)
{
    assert(len == 24 && r->hdr.opcode == 96 && !r->battery && !r->value);
    assert(b->elden_pending == r->property);
    struct response resp = {{r->property ^ 1u, 1234, 0}};
    b->elden_vendor_ack = 0;
    reply(b, &resp, 12);
    assert(!b->elden_vendor_ack);
    if (mode == 1) return -ETIMEDOUT;
    resp.intval.property = r->property;
    resp.intval.result = mode == 2;
    resp.intval.value = (u32)-812;
    reply(b, &resp, mode == 3 ? 8 : 12);
    assert(b->elden_vendor_ack == 1);
    return b->elden_vendor_error;
}
@REQUEST@
int main(void)
{
    struct qcom_battmgr b = {0};
    int errors[] = {0, -ETIMEDOUT, -EREMOTEIO, -EPROTO, 0};
    int props[] = {44, 45, 36, 48, 14};
    for (mode = 0; mode < 5; mode++) {
        b.elden_vendor_raw = 7;
        assert(qcom_battmgr_request_property(&b, 96, props[mode], 0) == errors[mode]);
        assert(!b.elden_pending);
        assert((int32_t)b.elden_vendor_raw == (errors[mode] ? 7 : -812));
        struct response late = {{props[mode], 999, 0}};
        b.elden_vendor_ack = 0;
        reply(&b, &late, 12);
        assert(!b.elden_vendor_ack);
    }
}
"""
    with tempfile.TemporaryDirectory() as directory:
        exe = Path(directory) / "elden-gauge-test"
        subprocess.run(["cc", "-Wall", "-Werror", "-x", "c", "-", "-o", str(exe)],
                       input=harness.replace("@REQUEST@", request).replace("@CASE@", case),
                       text=True, check=True)
        subprocess.run([exe], check=True)
    print("PASS: 13 HQ mappings, signed data, mismatched/late replies, timeout, firmware error, short reply and recovery")


if __name__ == "__main__":
    main(Path(sys.argv[1]))

