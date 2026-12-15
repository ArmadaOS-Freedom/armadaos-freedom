/* SPDX-License-Identifier: GPL-2.0-only */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>

#include "diagnostic_usb.h"

#define GADGET "/sys/kernel/config/usb_gadget/wuji"
#define COMPAT "/sys/firmware/devicetree/base/compatible"

static int load_module(const char *path)
{
    int fd = open(path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0)
        return -errno;
    int rc = syscall(SYS_finit_module, fd, "", 0) == 0 ? 0 : -errno;
    close(fd);
    return rc == -EEXIST ? 0 : rc;
}

static int config(const char *file, const char *value)
{
    int fd = open(file, O_WRONLY | O_CLOEXEC);
    if (fd < 0)
        return -errno;
    ssize_t count = write(fd, value, strlen(value));
    int rc = count < 0 ? -errno : count == (ssize_t)strlen(value) ? 0 : -EIO;
    close(fd);
    return rc;
}

static int find_udc(char name[256])
{
    DIR *dir = opendir("/sys/class/udc");
    if (!dir)
        return -errno;
    struct dirent *item;
    int rc = -ENODEV;
    while ((item = readdir(dir))) {
        if (item->d_name[0] == '.')
            continue;
        if (!rc) {
            rc = -EEXIST;
            break;
        }
        snprintf(name, 256, "%s", item->d_name);
        rc = 0;
    }
    closedir(dir);
    return rc;
}

/* One CDC ACM port, matching the diagnostic kernel's g_serial configuration. */
int wuji_bind_console(const char *tag)
{
    char target[256];
    int rc = -ENODEV;
    for (unsigned i = 0; i < 50; i++) {
        rc = find_udc(target);
        if (rc != -ENODEV && rc != -ENOENT)
            break;
        usleep(200000);
    }
    if (rc)
        return rc;
    if (mount("configfs", "/sys/kernel/config", "configfs",
              MS_NODEV | MS_NOSUID | MS_NOEXEC, "") < 0)
        return -errno;
    if (mkdir(GADGET, 0755) || mkdir(GADGET "/strings/0x409", 0755) ||
        mkdir(GADGET "/configs/c.2", 0755) || mkdir(GADGET "/functions/acm.usb0", 0755))
        return -errno;
    if ((rc = config(GADGET "/idVendor", "0x0525")) ||
        (rc = config(GADGET "/idProduct", "0xa4a7")) ||
        (rc = config(GADGET "/bDeviceClass", "2")) ||
        (rc = config(GADGET "/strings/0x409/manufacturer", "Linux")) ||
        (rc = config(GADGET "/strings/0x409/product", "Wuji RAM diagnostic")) ||
        (rc = config(GADGET "/strings/0x409/serialnumber", tag)))
        return rc;
    if (symlink(GADGET "/functions/acm.usb0", GADGET "/configs/c.2/acm.usb0"))
        return -errno;
    return config(GADGET "/UDC", target);
}

static int setup(const char *tag)
{
    static const char expected[] = "lenovo,wuji\0qcom,kaanapali";
    char data[sizeof(expected) + 1];
    int dt = open(COMPAT, O_RDONLY | O_CLOEXEC);
    if (dt < 0)
        return -errno;
    ssize_t length = read(dt, data, sizeof(data));
    close(dt);
    if (length != sizeof(expected) || memcmp(data, expected, sizeof(expected)))
        return -ENODEV;

    int rc = load_module("/phy-nxp-ptn3222.ko");
    if (rc)
        return rc;
    rc = load_module("/dwc3-qcom.ko");
    if (rc)
        return rc;
    return wuji_bind_console(tag);
}

void wuji_start_usb(const char *tag)
{
    if (strlen(tag) != 12 || strspn(tag, "0123456789abcdef") != 12) {
        dprintf(1, "WUJI_ACM missing run tag\n");
        return;
    }
    /* A stalled probe must not block PID 1's automatic return to Android. */
    signal(SIGCHLD, SIG_IGN);
    pid_t child = fork();
    if (child < 0) {
        dprintf(1, "WUJI_ACM fork errno=%d\n", errno);
    } else if (child == 0) {
        int rc = setup(tag);
        dprintf(1, "WUJI_ACM setup=%d\n", rc);
        _exit(rc != 0);
    }
}
