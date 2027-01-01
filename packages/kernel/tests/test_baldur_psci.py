#!/usr/bin/env python3
"""Check PSCI domain initialization in the patched Linux 7.4 tree."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


HARNESS = r"""
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <string.h>

#define READ_ONCE(x) (x)
#define GENPD_FLAG_IRQ_SAFE       (1U << 0)
#define GENPD_FLAG_CPU_DOMAIN     (1U << 1)
#define GENPD_FLAG_ACTIVE_WAKEUP  (1U << 2)
#define GENPD_FLAG_POWER_UNKNOWN  (1U << 3)
#define GENPD_FLAG_RPM_ALWAYS_ON  (1U << 4)
#define GENPD_FLAG_ALWAYS_ON      (1U << 5)
#define of_machine_is_compatible(s) (!strcmp(board, (s)))
#define of_node_name_eq(n, s) (!strcmp((n), (s)))

struct domain {
    unsigned int flags, state_count, state_idx;
    void *states;
    void (*power_off)(void);
};
static int pm_domain_cpu_gov;
static void psci_pd_power_off(void) {}

static int pm_genpd_init(struct domain *pd, void *gov, bool off)
{
    assert(gov == (pd->states ? &pm_domain_cpu_gov : NULL));
    /* The core rejects a powered-off always-on domain with -EINVAL. */
    assert(!(off && (pd->flags & (GENPD_FLAG_RPM_ALWAYS_ON | GENPD_FLAG_ALWAYS_ON))));
    assert(off == !!(pd->flags & GENPD_FLAG_POWER_UNKNOWN));
    return 0;
}

static void check(const char *board, const char *np, bool use_osi,
                  bool allow_cluster_off, bool allow_system_off, bool guarded,
                  unsigned int count)
{
    struct domain domain = { .state_count = count }, *pd = &domain;
    int *pd_gov, ret;

    if (count)
        pd->states = pd;
    /* PSCI_INIT */
    assert(!ret);
    assert(!!(pd->flags & GENPD_FLAG_ALWAYS_ON) == !use_osi);
    assert(!!(pd->flags & GENPD_FLAG_RPM_ALWAYS_ON) == guarded);
    assert(!!(pd->flags & GENPD_FLAG_POWER_UNKNOWN) == (use_osi && !guarded));
    assert(!!(pd->flags & GENPD_FLAG_ACTIVE_WAKEUP) == use_osi);
    assert(!!pd->power_off == use_osi);
    assert(pd->state_idx == (use_osi && !guarded && count ? count - 1 : 0));
}

int main(void)
{
    const char *system = "power-domain-system";
    for (unsigned int count = 0; count <= 3; ++count) {
        check("lenovo,baldur", system, true, false, false, true, count);
        check("lenovo,baldur", system, true, true, false, true, count);
        check("lenovo,baldur", system, true, true, true, true, count);
        check("lenovo,baldur", system, true, false, true, false, count);
        check("lenovo,baldur", system, false, false, false, false, count);
        check("lenovo,baldur", "power-domain-cpu0", true, false, false, false, count);
        check("lenovo,baldur", "power-domain-cluster", true, false, false, false, count);
        check("lenovo,elden", system, true, true, false, false, count);
    }
    return 0;
}
"""


@unittest.skipUnless(os.environ.get("KERNEL_TREE"), "requires patched Linux source")
class BaldurPsciTests(unittest.TestCase):
    def test_pm_domain_initial_state(self):
        tree = Path(os.environ["KERNEL_TREE"])
        driver = (tree / "drivers/cpuidle/cpuidle-psci-domain.c").read_text()
        start = driver.index("pd->flags |=", driver.index("static int psci_pd_init("))
        end = driver.index(";", driver.index("ret = pm_genpd_init(", start)) + 1
        source = HARNESS.replace("/* PSCI_INIT */", driver[start:end])
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "psci"
            cc = shlex.split(os.environ.get("CC", "cc"))
            subprocess.run(cc + ["-std=gnu11", "-Wall", "-Werror", "-x", "c", "-",
                                 "-o", str(binary)], input=source, text=True, check=True)
            subprocess.run([str(binary)], check=True, timeout=10)


if __name__ == "__main__":
    unittest.main()
