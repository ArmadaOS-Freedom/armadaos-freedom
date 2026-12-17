/* SPDX-License-Identifier: GPL-2.0-only */
#define _POSIX_C_SOURCE 200809L
#define _XOPEN_SOURCE 700

#include "diagnostic_storage.h"

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <linux/fs.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>

#define UFS_PATH "/sys/bus/platform/devices/1d84000.ufs"
#define GPT_HEADER_MIN 92u
#define GPT_ENTRY_MIN 128u
#define GPT_TABLE_MAX (1024u * 1024u)

struct wuji_gpt {
    uint64_t first_usable, last_usable;
    uint64_t userdata_start, userdata_end;
    uint32_t header_block_crc, entries_crc, entry_count, entry_size;
    uint8_t disk_guid[16];
    uint8_t *entries;
    size_t entries_bytes;
};

static uint32_t from_le32(const uint8_t *p)
{
    return p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

static uint64_t from_le64(const uint8_t *p)
{
    return from_le32(p) | (uint64_t)from_le32(p + 4) << 32;
}

static uint32_t crc32(const uint8_t *data, size_t size)
{
    uint32_t crc = UINT32_MAX;
    for (size_t i = 0; i < size; ++i) {
        crc ^= data[i];
        for (unsigned bit = 0; bit < 8; ++bit)
            crc = (crc & 1u ? UINT32_C(0xedb88320) : 0) ^ (crc >> 1);
    }
    return ~crc;
}

static int open_ufs_lun0(void)
{
    char controller[PATH_MAX];
    if (!realpath(UFS_PATH, controller))
        return -errno;

    DIR *blocks = opendir("/sys/class/block");
    if (!blocks)
        return -errno;

    const size_t len = strlen(controller);
    int fd = -ENODEV;
    for (struct dirent *entry; (entry = readdir(blocks));) {
        const char *name = entry->d_name;
        if (name[0] != 's' || name[1] != 'd' || name[2] == '\0')
            continue;
        char path[PATH_MAX], device[PATH_MAX];
        snprintf(path, sizeof(path), "/sys/class/block/%s/partition", name);
        if (access(path, F_OK) == 0)
            continue;
        snprintf(path, sizeof(path), "/sys/class/block/%s/device", name);
        if (!realpath(path, device) || strncmp(device, controller, len) ||
            device[len] != '/')
            continue;

        const char *address = strrchr(device, '/') + 1;
        unsigned host, channel, target, lun;
        int consumed = 0;
        if (sscanf(address, "%u:%u:%u:%u%n", &host, &channel, &target, &lun,
                   &consumed) != 4 || address[consumed] != '\0' || lun != 0)
            continue;
        if (fd >= 0) {
            close(fd);
            fd = -ENOTUNIQ;
            break;
        }

        snprintf(path, sizeof(path), "/sys/class/block/%s/dev", name);
        FILE *devnum = fopen(path, "r");
        if (!devnum) {
            fd = -errno;
            break;
        }
        unsigned dev_major, dev_minor;
        int fields = fscanf(devnum, "%u:%u", &dev_major, &dev_minor);
        fclose(devnum);
        if (fields != 2) {
            fd = -EPROTO;
            break;
        }

        snprintf(path, sizeof(path), "/dev/%s", name);
        fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        if (fd < 0) {
            fd = -errno;
            break;
        }
        struct stat st;
        if (fstat(fd, &st) == 0 && S_ISBLK(st.st_mode) &&
            major(st.st_rdev) == dev_major && minor(st.st_rdev) == dev_minor)
            continue;
        close(fd);
        fd = -ENODEV;
        break;
    }
    closedir(blocks);
    return fd;
}

static int read_at(int fd, uint64_t offset, uint8_t *data, size_t size)
{
    while (size) {
        ssize_t n = pread(fd, data, size, (off_t)offset);
        if (n < 0) {
            if (errno == EINTR)
                continue;
            return -errno;
        }
        if (n == 0)
            return -EIO;
        offset += (size_t)n;
        data += n;
        size -= (size_t)n;
    }
    return 0;
}

static int read_gpt(int fd, unsigned sector, uint64_t blocks, int backup,
                    struct wuji_gpt *gpt)
{
    uint8_t header[4096];
    const uint64_t here = backup ? blocks - 1 : 1;
    const uint64_t there = backup ? 1 : blocks - 1;
    int rc = read_at(fd, here * sector, header, sector);
    if (rc)
        return rc;

    const uint32_t header_size = from_le32(header + 12);
    if (memcmp(header, "EFI PART", 8) || from_le32(header + 8) != 0x10000 ||
        header_size < GPT_HEADER_MIN || header_size > sector ||
        from_le32(header + 20) != 0 || from_le64(header + 24) != here ||
        from_le64(header + 32) != there)
        return -EBADMSG;
    gpt->header_block_crc = crc32(header, sector);
    const uint32_t stored_crc = from_le32(header + 16);
    memset(header + 16, 0, 4);
    if (crc32(header, header_size) != stored_crc)
        return -EBADMSG;

    gpt->first_usable = from_le64(header + 40);
    gpt->last_usable = from_le64(header + 48);
    memcpy(gpt->disk_guid, header + 56, sizeof(gpt->disk_guid));
    const uint64_t entry_lba = from_le64(header + 72);
    gpt->entry_count = from_le32(header + 80);
    gpt->entry_size = from_le32(header + 84);
    gpt->entries_crc = from_le32(header + 88);
    const uint64_t entries_bytes = (uint64_t)gpt->entry_count * gpt->entry_size;
    if (entries_bytes == 0 || entries_bytes > GPT_TABLE_MAX ||
        gpt->entry_size < GPT_ENTRY_MIN ||
        (gpt->entry_size & (gpt->entry_size - 1u)) != 0 ||
        gpt->first_usable < 2 || gpt->first_usable > gpt->last_usable ||
        gpt->last_usable >= blocks - 1 || entry_lba < 2 || entry_lba >= blocks - 1)
        return -ERANGE;
    const uint64_t table_blocks = (entries_bytes + sector - 1) / sector;
    if (backup ? (entry_lba <= gpt->last_usable || table_blocks > here - entry_lba)
               : (entry_lba >= gpt->first_usable ||
                  table_blocks > gpt->first_usable - entry_lba))
        return -ERANGE;

    gpt->entries_bytes = (size_t)entries_bytes;
    gpt->entries = malloc(gpt->entries_bytes);
    if (!gpt->entries)
        return -ENOMEM;
    rc = read_at(fd, entry_lba * sector, gpt->entries, gpt->entries_bytes);
    if (rc)
        return rc;
    return crc32(gpt->entries, gpt->entries_bytes) == gpt->entries_crc ? 0 : -EBADMSG;
}

static int find_userdata(struct wuji_gpt *gpt)
{
    static const uint8_t unused[16] = { 0 };
    static const uint8_t userdata_name[72] = "u\0s\0e\0r\0d\0a\0t\0a";
    int found = 0;

    for (uint32_t i = 0; i < gpt->entry_count; ++i) {
        const uint8_t *entry = gpt->entries + (size_t)i * gpt->entry_size;
        if (!memcmp(entry, unused, sizeof(unused)) ||
            memcmp(entry + 56, userdata_name, sizeof(userdata_name)))
            continue;
        if (found)
            return -ENOTUNIQ;
        gpt->userdata_start = from_le64(entry + 32);
        gpt->userdata_end = from_le64(entry + 40);
        if (gpt->userdata_start < gpt->first_usable ||
            gpt->userdata_end > gpt->last_usable ||
            gpt->userdata_start > gpt->userdata_end)
            return -ERANGE;
        found = 1;
    }
    return found ? 0 : -ENOENT;
}

int wuji_storage_report(char *out, size_t out_size)
{
    if (!out || out_size < WUJI_STORAGE_REPORT_SIZE)
        return -EINVAL;

    const char *stage = "find-lun";
    struct wuji_gpt primary = { 0 }, backup = { 0 };
    int fd = open_ufs_lun0();
    int rc = fd;
    unsigned sector = 0;
    uint64_t bytes = 0, blocks = 0;
    if (fd < 0)
        goto done;

    stage = "capacity";
    if (ioctl(fd, BLKSSZGET, &sector) < 0 || ioctl(fd, BLKGETSIZE64, &bytes) < 0) {
        rc = -errno;
        goto done;
    }
    if ((sector != 512 && sector != 4096) || bytes > INT64_MAX ||
        bytes % sector != 0 || (blocks = bytes / sector) < 6) {
        rc = -ERANGE;
        goto done;
    }

    stage = "primary";
    rc = read_gpt(fd, sector, blocks, 0, &primary);
    if (rc)
        goto done;
    stage = "backup";
    rc = read_gpt(fd, sector, blocks, 1, &backup);
    if (rc)
        goto done;
    stage = "compare";
    if (primary.first_usable != backup.first_usable ||
        primary.last_usable != backup.last_usable ||
        memcmp(primary.disk_guid, backup.disk_guid, sizeof(primary.disk_guid)) ||
        primary.entry_count != backup.entry_count ||
        primary.entry_size != backup.entry_size ||
        primary.entries_crc != backup.entries_crc ||
        memcmp(primary.entries, backup.entries, primary.entries_bytes)) {
        rc = -EBADMSG;
        goto done;
    }
    stage = "userdata";
    rc = find_userdata(&primary);

done:
    if (fd >= 0)
        close(fd);
    free(primary.entries);
    free(backup.entries);

    if (rc)
        snprintf(out, out_size, "WUJI_STORAGE stage=%s rc=%d", stage, rc);
    else
        snprintf(out, out_size, "WUJI_STORAGE rc=0 lun=0 sector=%u blocks=%" PRIu64
                 " primary=%08" PRIx32 " backup=%08" PRIx32 " entries=%08" PRIx32
                 " userdata_start=%" PRIu64 " userdata_end=%" PRIu64,
                 sector, blocks, primary.header_block_crc, backup.header_block_crc,
                 primary.entries_crc, primary.userdata_start, primary.userdata_end);
    return rc;
}
