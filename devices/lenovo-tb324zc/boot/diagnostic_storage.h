/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef WUJI_DIAGNOSTIC_STORAGE_H
#define WUJI_DIAGNOSTIC_STORAGE_H

#include <stddef.h>

#define WUJI_STORAGE_REPORT_SIZE 256

/* Reads the two GPT copies from the Qualcomm UFS controller's LUN 0.
 * Returns zero on agreement or a negative errno, with one line of evidence
 * in out. No filesystem is accessed and partition GUIDs stay out of the log.
 */
int wuji_storage_report(char *out, size_t out_size);

#endif
