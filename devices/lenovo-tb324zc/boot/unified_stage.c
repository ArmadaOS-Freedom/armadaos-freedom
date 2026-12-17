/* SPDX-License-Identifier: GPL-2.0-only */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/reboot.h>
#include <stdio.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>

#ifndef NEXT_BOOTARGS
#error Specify the fixed command line at build time
#endif

static int load(const char *path, size_t expected)
{
    int fd = open(path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    struct stat st;
    if (fd < 0)
        return -1;
    if (fstat(fd, &st) < 0) {
        int error = errno;
        close(fd);
        errno = error;
        return -1;
    }
    if (!S_ISREG(st.st_mode) || st.st_size != (off_t)expected) {
        close(fd);
        errno = EINVAL;
        return -1;
    }
    return fd;
}

static void safe_return(const char *step)
{
    dprintf(STDOUT_FILENO, "WUJI_STAGE_FAIL step=%s errno=%d\n", step, errno);
    sleep(2);
    reboot(RB_AUTOBOOT);
    for (;;)
        pause();
}

int main(void)
{
    static const char cmdline[] = NEXT_BOOTARGS;
    char board[128] = {0};
    if (mount("sysfs", "/sys", "sysfs", MS_RDONLY | MS_NODEV | MS_NOSUID | MS_NOEXEC, ""))
        safe_return("sysfs");
    int dt = open("/sys/firmware/devicetree/base/compatible", O_RDONLY | O_CLOEXEC);
    if (dt < 0)
        safe_return("compatible");
    ssize_t bytes = read(dt, board, sizeof(board));
    close(dt);
    static const char compatible[] = EXPECTED_BOARD;
    if (bytes != sizeof(compatible) || memcmp(board, compatible, sizeof(compatible))) {
        errno = ENODEV;
        safe_return("board");
    }
    int kernel = load("/kernel", KERNEL_BYTES);
    if (kernel < 0)
        safe_return("kernel");
    int initrd = load("/initrd", INITRD_BYTES);
    if (initrd < 0)
        safe_return("initrd");
    dprintf(STDOUT_FILENO, "WUJI_STAGE board=%s kernel=%d initrd=%d\n",
            board, KERNEL_BYTES, INITRD_BYTES);
    if (syscall(SYS_kexec_file_load, kernel, initrd, sizeof(cmdline), cmdline, 0UL))
        safe_return("kexec_file_load");
    close(kernel);
    close(initrd);
    dprintf(STDOUT_FILENO, "WUJI_STAGE_HANDOFF\n");
    reboot(LINUX_REBOOT_CMD_KEXEC);
    safe_return("kexec");
}
