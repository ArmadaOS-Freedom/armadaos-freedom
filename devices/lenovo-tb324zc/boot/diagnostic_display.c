/* SPDX-License-Identifier: GPL-2.0-only */
#define _POSIX_C_SOURCE 200809L
#include "diagnostic_display.h"

#include <errno.h>
#include <fcntl.h>
#include <linux/fb.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

#define MARKER_SIZE 256U
#define MARKER_BORDER 8U

static bool supported_layout(const struct fb_fix_screeninfo *fix,
                             const struct fb_var_screeninfo *var)
{
    if (strncmp(fix->id, "simpledrm", sizeof("simpledrm") - 1) != 0 ||
        fix->type != FB_TYPE_PACKED_PIXELS ||
        fix->visual != FB_VISUAL_TRUECOLOR ||
        var->xres != 1600 || var->yres != 2560 ||
        var->bits_per_pixel != 32 || var->grayscale || var->nonstd)
        return false;

    if (var->red.length != 8 || var->green.length != 8 || var->blue.length != 8 ||
        var->green.offset != 8 || var->red.msb_right || var->green.msb_right ||
        var->blue.msb_right || var->transp.msb_right ||
        (var->transp.length && (var->transp.length != 8 || var->transp.offset != 24)))
        return false;

    if (!((var->red.offset == 16 && var->blue.offset == 0) ||
          (var->red.offset == 0 && var->blue.offset == 16)))
        return false;

    uint64_t right = (uint64_t)var->xoffset + var->xres;
    uint64_t bottom = (uint64_t)var->yoffset + var->yres;
    uint64_t row_bytes = right * sizeof(uint32_t);
    return right <= var->xres_virtual && bottom <= var->yres_virtual &&
           row_bytes <= fix->line_length &&
           (bottom - 1) * fix->line_length + row_bytes <= fix->smem_len;
}

static uint32_t marker_color(const struct fb_var_screeninfo *var, unsigned frame)
{
    uint32_t red = frame == 1 ? 4 : 250;
    uint32_t green = frame == 1 ? 182 : 131;
    uint32_t blue = frame == 1 ? 212 : 36;

    return UINT32_C(0xff000000) | (red << var->red.offset) |
           (green << var->green.offset) | (blue << var->blue.offset);
}

static bool white_pixel(unsigned frame, unsigned row, unsigned col)
{
    if (row < MARKER_BORDER || row >= MARKER_SIZE - MARKER_BORDER ||
        col < MARKER_BORDER || col >= MARKER_SIZE - MARKER_BORDER)
        return true;

    if (row < 108 || row >= 148)
        return false;

    if (frame == 1)
        return col >= 108 && col < 148;

    return (col >= 78 && col < 118) || (col >= 138 && col < 178);
}

static int write_marker(int fd, const struct fb_fix_screeninfo *fix,
                        const struct fb_var_screeninfo *var, unsigned frame)
{
    uint32_t pixels[MARKER_SIZE];
    uint32_t color = marker_color(var, frame);
    uint64_t x = var->xoffset + (var->xres - MARKER_SIZE) / 2;
    uint64_t y = var->yoffset + (var->yres - MARKER_SIZE) * 2 / 3;

    for (unsigned row = 0; row < MARKER_SIZE; ++row) {
        for (unsigned col = 0; col < MARKER_SIZE; ++col)
            pixels[col] = white_pixel(frame, row, col) ? UINT32_MAX : color;

        /* fbdev write reports damage to simpledrm's shadow framebuffer. */
        off_t offset = (off_t)((y + row) * fix->line_length + x * sizeof(pixels[0]));
        ssize_t bytes;
        do {
            bytes = pwrite(fd, pixels, sizeof(pixels), offset);
        } while (bytes < 0 && errno == EINTR);

        if (bytes < 0)
            return -errno;
        if ((size_t)bytes != sizeof(pixels))
            return -EIO;
    }
    return 0;
}

static int check_marker(int fd, const struct fb_fix_screeninfo *fix,
                        const struct fb_var_screeninfo *var, unsigned frame)
{
    /* Check color, border and the two different center patterns in fbdev. */
    static const unsigned samples[][2] = {
        { 32, 32 }, { 0, 128 }, { 128, 128 }, { 128, 96 }, { 128, 156 },
    };
    uint64_t x = var->xoffset + (var->xres - MARKER_SIZE) / 2;
    uint64_t y = var->yoffset + (var->yres - MARKER_SIZE) * 2 / 3;
    for (size_t i = 0; i < sizeof(samples) / sizeof(samples[0]); i++) {
        unsigned row = samples[i][0], col = samples[i][1];
        off_t off = (off_t)((y + row) * fix->line_length + (x + col) * sizeof(uint32_t));
        uint32_t pixel;
        uint32_t expected = white_pixel(frame, row, col) ? UINT32_MAX : marker_color(var, frame);
        ssize_t bytes;
        do {
            bytes = pread(fd, &pixel, sizeof(pixel), off);
        } while (bytes < 0 && errno == EINTR);
        if (bytes < 0)
            return -errno;
        if (bytes != sizeof(pixel) || ((pixel ^ expected) & 0x00ffffffU))
            return -EIO;
    }
    return 0;
}

int wuji_display_frame(unsigned frame, char *status, size_t status_size)
{
    const char *stage = "frame";
    int result = -EINVAL;
    if (frame != 1 && frame != 2)
        goto report_error;

    stage = "open";
    int fd = open("/dev/fb0", O_RDWR | O_CLOEXEC);
    if (fd < 0) {
        result = -errno;
        goto report_error;
    }

    struct fb_fix_screeninfo fix;
    struct fb_var_screeninfo var;
    stage = "ioctl";
    if (ioctl(fd, FBIOGET_FSCREENINFO, &fix) < 0 ||
        ioctl(fd, FBIOGET_VSCREENINFO, &var) < 0) {
        result = -errno;
    } else if (!supported_layout(&fix, &var)) {
        close(fd);
        snprintf(status, status_size,
                 "WUJI_DISPLAY_FRAME %u unsupported fb=%.*s mode=%ux%u bpp=%u stride=%u\n",
                 frame, (int)sizeof(fix.id), fix.id, var.xres, var.yres,
                 var.bits_per_pixel, fix.line_length);
        return -EOPNOTSUPP;
    } else {
        stage = "write";
        result = write_marker(fd, &fix, &var, frame);
        if (!result) {
            stage = "readback";
            result = check_marker(fd, &fix, &var, frame);
        }
    }
    close(fd);

    if (result == 0) {
        snprintf(status, status_size,
                 "WUJI_DISPLAY_FRAME %u wrote 256x256 marker fbdev_readback=5/5 rgb=%s\n",
                 frame, frame == 1 ? "04b6d4" : "fa8324");
        return 0;
    }

report_error:
    snprintf(status, status_size, "WUJI_DISPLAY_FRAME %u %s errno=%d\n", frame, stage, -result);
    return result;
}
