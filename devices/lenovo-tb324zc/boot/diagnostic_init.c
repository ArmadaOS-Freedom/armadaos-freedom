/* SPDX-License-Identifier: GPL-2.0-only */
#define _POSIX_C_SOURCE 200809L
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/utsname.h>
#ifdef WUJI_DIAGNOSTIC_STORAGE
#include "diagnostic_storage.h"
#endif
#include <unistd.h>

#ifdef WUJI_UNIFIED_USB
#include "diagnostic_usb.h"
#endif
#ifdef WUJI_DIAGNOSTIC_DISPLAY
#include "diagnostic_display.h"
#endif

#define DIAGNOSTIC_SECONDS 75
#define RUN_DIGITS 12

static void write_text(int fd, const char *message)
{
    size_t remaining = strlen(message);
    while (remaining) {
        ssize_t written = write(fd, message, remaining);
        if (written < 0 && errno == EINTR)
            continue;
        if (written <= 0)
            break;
        message += written;
        remaining -= (size_t)written;
    }
}

static void write_console(const char *path, const char *message)
{
    int fd = open(path, O_WRONLY | O_NONBLOCK | O_NOCTTY | O_CLOEXEC);
    if (fd >= 0) {
        write_text(fd, message);
        close(fd);
    }
}

static int read_line(const char *path, char *value, size_t capacity)
{
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0)
        return -1;
    ssize_t bytes = read(fd, value, capacity - 1);
    close(fd);
    if (bytes <= 0)
        return -1;
    value[bytes] = '\0';
    value[strcspn(value, "\r\n")] = '\0';
    return 0;
}

/* Report only the diagnostic tag. Firmware may append device-specific fields. */
static void read_run(char run[RUN_DIGITS + 1])
{
    static const char prefix[] = "armada.wuji_run=";
    char cmdline[4096], *save = NULL;
    if (read_line("/proc/cmdline", cmdline, sizeof(cmdline)) < 0)
        return;
    for (char *p = strtok_r(cmdline, " \t", &save); p; p = strtok_r(NULL, " \t", &save)) {
        if (strncmp(p, prefix, sizeof(prefix) - 1))
            continue;
        p += sizeof(prefix) - 1;
        if (strlen(p) == RUN_DIGITS && strspn(p, "0123456789abcdef") == RUN_DIGITS)
            memcpy(run, p, RUN_DIGITS + 1);
        return;
    }
}

static unsigned read_memory(char *summary, size_t size)
{
    FILE *stream = fopen("/proc/iomem", "r");
    unsigned count = 0;
    unsigned long long first = 0, last = 0, total = 0;
    if (stream) {
        char line[256];
        while (fgets(line, sizeof(line), stream)) {
            unsigned long long start, end;
            char name[64];
            if (sscanf(line, "%llx-%llx : %63[^\n]", &start, &end, name) != 3 ||
                strcmp(name, "System RAM") != 0 || end <= start)
                continue;
            if (!count)
                first = start;
            last = end;
            total += end - start + 1;
            count++;
        }
        fclose(stream);
    }
    snprintf(summary, size,
             "WUJI_IOMEM System RAM ranges=%u first=%llx last=%llx bytes=%llu\n",
             count, first, last, total);
    return count;
}

static int has_udc(void)
{
    DIR *dir = opendir("/sys/class/udc");
    if (!dir)
        return 0;
    struct dirent *entry;
    int found = 0;
    while ((entry = readdir(dir))) {
        if (entry->d_name[0] != '.') {
            found = 1;
            break;
        }
    }
    closedir(dir);
    return found;
}

static int bound(const char *name)
{
    char path[160];
    snprintf(path, sizeof(path), "/sys/bus/platform/devices/%s/driver", name);
    return access(path, F_OK) == 0;
}

static void report_usb(char *out, size_t size, unsigned second)
{
    snprintf(out, size,
             "WUJI_USB t=%u smmu=%d i2c=%d phy=%d dwc3=%d udc=%d acm=%d\n",
             second, bound("15000000.iommu"), bound("a94000.i2c"), bound("88e3000.phy"),
             bound("a600000.usb"), has_udc(), access("/dev/ttyGS0", F_OK) == 0);
}

#ifdef WUJI_DIAGNOSTIC_STORAGE
static void start_storage_probe(void)
{
    if (fork() != 0)
        return;
    char report[WUJI_STORAGE_REPORT_SIZE] = "";
    for (unsigned tries = 0; tries < 12; ++tries) {
        if (wuji_storage_report(report, sizeof(report)) == 0)
            break;
        sleep(1);
    }
    int fd = open("/wuji-storage-report", O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    if (fd >= 0) {
        write_text(fd, report);
        write_text(fd, "\n");
        close(fd);
    }
    _exit(0);
}
#endif

int main(void)
{
    (void)mount("devtmpfs", "/dev", "devtmpfs", MS_NOSUID, "mode=0755");
    (void)mount("proc", "/proc", "proc", MS_NODEV | MS_NOSUID | MS_NOEXEC, "");
    (void)mount("sysfs", "/sys", "sysfs", MS_NODEV | MS_NOSUID | MS_NOEXEC, "");

    char model[128] = "unknown device";
    char run[RUN_DIGITS + 1] = "untagged";
    char memory[160], usb[160];
    struct utsname uts;
    const char *release = uname(&uts) == 0 ? uts.release : "unknown release";
    read_line("/sys/firmware/devicetree/base/model", model, sizeof(model));
    read_run(run);
    read_memory(memory, sizeof(memory));
    char message[600];
    snprintf(message, sizeof(message),
             "\nARMADA_WUJI_RAM_INIT\nLinux %s\nDevice: %s\nWUJI_RUN %s\n%s"
             "This temporary diagnostic returns to Android automatically.\n",
             release, model, run, memory);
    write_console("/dev/console", message);

#ifdef WUJI_DIAGNOSTIC_DISPLAY
    char frame_status[2][160] = { { 0 } };
    write_console("/dev/tty1", message);
#endif

#ifdef WUJI_UNIFIED_USB
    wuji_start_usb(run);
#endif
#ifdef WUJI_DIAGNOSTIC_STORAGE
    start_storage_probe();
    char mode_value[8], mode[80];
    if (read_line("/sys/module/ufshcd_core/parameters/use_mcq_mode",
                  mode_value, sizeof(mode_value)))
        snprintf(mode_value, sizeof(mode_value), "unknown");
    snprintf(mode, sizeof(mode), "WUJI_UFS_USE_MCQ %s\n", mode_value);
    write_console("/dev/console", mode);
#endif
    int serial = -1;
    for (unsigned second = 0; second < DIAGNOSTIC_SECONDS; ++second) {
#ifndef WUJI_DIAGNOSTIC_DISPLAY
        if (second % 5 == 0) {
            char screen[720];
            snprintf(screen, sizeof(screen), "\033[2J\033[H%s\n"
                     "Returning to Android in %u seconds\n",
                     message, DIAGNOSTIC_SECONDS - second);
            write_console("/dev/tty1", screen);
        }
#else
        if (second == 2 || second == 22) {
            unsigned index = second == 2 ? 0 : 1;
            wuji_display_frame(index + 1, frame_status[index], sizeof(frame_status[index]));
            write_console("/dev/console", frame_status[index]);
        }
#endif
        report_usb(usb, sizeof(usb), second);
        if (second == 3 || second == 23)
            write_console("/dev/console", usb);

        /* Keep the endpoint open and repeat results for late host enumeration. */
        if (serial < 0)
            serial = open("/dev/ttyGS0", O_WRONLY | O_NONBLOCK | O_NOCTTY | O_CLOEXEC);
        if (serial >= 0) {
            write_text(serial, message);
            write_text(serial, usb);
#ifdef WUJI_DIAGNOSTIC_DISPLAY
            write_text(serial, frame_status[0]);
            write_text(serial, frame_status[1]);
#endif
#ifdef WUJI_DIAGNOSTIC_STORAGE
            write_text(serial, mode);
            char storage[WUJI_STORAGE_REPORT_SIZE];
            if (read_line("/wuji-storage-report", storage, sizeof(storage)) == 0) {
                write_text(serial, storage);
                write_text(serial, "\n");
            }
#endif
            write_text(serial, "WUJI_END\n");
        }
        sleep(1);
    }

    /* DWC3 removes the gadget during shutdown. g_serial waits for last close. */
    if (serial >= 0)
        close(serial);

    write_console("/dev/console", "Wuji RAM diagnostic is rebooting.\n");
    (void)reboot(RB_AUTOBOOT);
    for (;;)
        pause();
}
