// SPDX-License-Identifier: GPL-2.0
/* aw882xx_calib.c cali_module
 *
 * Copyright (c) 2020 AWINIC Technology CO., LTD
 *
 *  Author: Nick Li <liweilei@awinic.com.cn>
 *
 * This program is free software; you can redistribute  it and/or modify it
 * under  the terms of  the GNU General  Public License as published by the
 * Free Software Foundation;  either version 2 of the  License, or (at your
 * option) any later version.
 */
/*#define DEBUG*/
#include <linux/module.h>
#include <asm/ioctls.h>
#include <linux/uaccess.h>
#include <linux/delay.h>
#include <linux/slab.h>
#include <linux/fs.h>
#include <linux/miscdevice.h>
#include <linux/device.h>
#include <linux/kernel.h>
#include <linux/of.h>
#include <sound/core.h>
#include <sound/pcm.h>
#include <sound/pcm_params.h>
#include <sound/soc.h>

#include "aw882xx.h"
#include "aw882xx_dsp.h"
#include "aw882xx_log.h"
#include "aw882xx_calib.h"

static bool is_single_cali; /*if mutli_dev cali false, single dev true*/

static const char *cali_str[CALI_STR_MAX] = {"none", "start_cali", "cali_re",
	"cali_f0", "store_re", "show_re", "show_r0", "show_cali_f0", "show_f0",
	"show_te", "show_st", "dev_sel", "get_ver", "get_dev_num",
	"cali_q_f0", "show_q_f0", "get_re_range"
};

static char *ch_name[AW_DEV_CH_MAX] = {"pri_l", "pri_r", "sec_l", "sec_r",
						"tert_l", "tert_r", "quat_l", "quat_r"};
static unsigned int g_cali_re_time = AW_CALI_RE_DEFAULT_TIMER;
static unsigned int g_msic_wr_flag = CALI_STR_NONE;
static unsigned int g_dev_select = AW_DEV_CH_PRI_L;
static struct miscdevice *g_misc_dev;
static unsigned int g_cali_users;
static unsigned int g_class_users;
static DEFINE_MUTEX(g_cali_lock);

#ifndef AW_AUDIOREACH_PLATFORM
#define AW_CALI_STORE_EXAMPLE
#endif

#ifdef AW_CALI_STORE_EXAMPLE
 /*write cali to persist file example*/
#define AWINIC_CALI_FILE  "/mnt/vendor/persist/factory/audio/aw_cali.bin"
#define AW_INT_DEC_DIGIT 10

static void aw_fs_read(struct file *file, char *buf, size_t count, loff_t *pos)
{
#ifdef AW_KERNEL_VER_OVER_5_4_0
	kernel_read(file, buf, count, pos);
#else
	vfs_read(file, buf, count, pos);
#endif
}

static void aw_fs_write(struct file *file, char *buf, size_t count, loff_t *pos)
{
#ifdef AW_KERNEL_VER_OVER_5_4_0
	kernel_write(file, buf, count, pos);
#else
	vfs_write(file, buf, count, pos);
#endif
}

static int aw_cali_write_cali_re_to_file(int32_t cali_re, int channel)
{
	struct file *fp = NULL;
	char buf[50] = {0};
	loff_t pos = 0;
#if !defined AW_KERNEL_VER_OVER_6_1_0
	mm_segment_t fs;
#endif

	fp = filp_open(AWINIC_CALI_FILE, O_RDWR | O_CREAT, 0644);
	if (IS_ERR(fp)) {
		aw_pr_err("channel:%d open %s failed, error=%ld",
		channel, AWINIC_CALI_FILE, PTR_ERR(fp));
		return -EINVAL;
	}

	pos = AW_INT_DEC_DIGIT * channel;

	snprintf(buf, sizeof(buf), "%10d", cali_re);

#ifdef AW_KERNEL_VER_OVER_6_1_0
#elif defined AW_KERNEL_VER_OVER_5_10_0
	fs = force_uaccess_begin();
#else
	fs = get_fs();
	set_fs(KERNEL_DS);
#endif

	aw_fs_write(fp, buf, strlen(buf), &pos);

#ifdef AW_KERNEL_VER_OVER_6_1_0
#elif defined AW_KERNEL_VER_OVER_5_10_0
	force_uaccess_end(fs);
#else
	set_fs(fs);
#endif

	aw_pr_info("channel:%d buf:%s cali_re:%d",
			channel, buf, cali_re);

	filp_close(fp, NULL);
	return 0;
}

static int aw_cali_get_read_cali_re(int32_t *cali_re, int channel)
{
	struct file *fp = NULL;
	/*struct inode *node;*/
	int f_size;
	char *buf = NULL;
	int32_t int_cali_re = 0;
	loff_t pos = 0;
#if !defined AW_KERNEL_VER_OVER_6_1_0
	mm_segment_t fs;
#endif

	char *re_buf = NULL;

	fp = filp_open(AWINIC_CALI_FILE, O_RDONLY, 0);
	if (IS_ERR(fp)) {
		aw_pr_err("channel:%d open %s failed, error=%ld",
			channel, AWINIC_CALI_FILE, PTR_ERR(fp));
		return -EINVAL;
	}

	pos = AW_INT_DEC_DIGIT * channel;

	/*node = fp->f_dentry->d_inode;*/
	/*f_size = node->i_size;*/
	f_size = AW_INT_DEC_DIGIT;

	buf = kzalloc(f_size + 1, GFP_ATOMIC);
	if (!buf) {
		filp_close(fp, NULL);
		return -ENOMEM;
	}

#ifdef AW_KERNEL_VER_OVER_6_1_0
#elif defined AW_KERNEL_VER_OVER_5_10_0
		fs = force_uaccess_begin();
#else
		fs = get_fs();
		set_fs(KERNEL_DS);
#endif

	aw_fs_read(fp, buf, f_size, &pos);

#ifdef AW_KERNEL_VER_OVER_6_1_0
#elif defined AW_KERNEL_VER_OVER_5_10_0
		force_uaccess_end(fs);
#else
		set_fs(fs);
#endif

	re_buf = skip_spaces(buf);

	if (kstrtoint(re_buf, 10, &int_cali_re) == 0)
		*cali_re = int_cali_re;
	else
		*cali_re = AW_ERRO_CALI_VALUE;

	re_buf = NULL;
	aw_pr_info("channel:%d buf:%s int_cali_re: %d",
		channel, buf, int_cali_re);

	kfree(buf);
	buf = NULL;
	filp_close(fp, NULL);

	return  0;
}
#endif

/*custom need add to set/get cali_re form/to nv*/
static int aw_cali_write_re_to_nvram(int32_t cali_re, int32_t channel)
{
#ifdef AW_CALI_STORE_EXAMPLE
	if (channel >= AW_DEV_CH_MAX) {
		aw_pr_err("unsupported channel [%d]", channel);
		return -EINVAL;
	}
	return aw_cali_write_cali_re_to_file(cali_re, channel);
#else
	return 0;
#endif
}

int aw882xx_cali_read_re_from_nvram(int32_t *cali_re, int32_t channel)
{
	/*custom add, if success return value is 0 , else -1*/
#ifdef AW_CALI_STORE_EXAMPLE
	if (channel >= AW_DEV_CH_MAX) {
		aw_pr_err("unsupported channel [%d]", channel);
		return -EINVAL;
	}
	return aw_cali_get_read_cali_re(cali_re, channel);
#else
	return 0;
#endif
}

bool aw882xx_cali_check_result(struct aw_cali_desc *cali_desc)
{
	if (cali_desc->cali_check_st &&
		(cali_desc->cali_result == CALI_RESULT_ERROR)) {
		return false;
	} else {
		return true;
	}
}

static void aw_cali_svc_run_mute(struct aw_device *aw_dev, int8_t cali_result)
{
	aw_dev_dbg(aw_dev->dev, "enter");

	if (aw_dev->cali_desc.cali_check_st) {
		if (cali_result == CALI_RESULT_ERROR)
			aw882xx_dev_mute(aw_dev, true);
		else if (cali_result == CALI_RESULT_NORMAL)
			aw882xx_dev_mute(aw_dev, false);
		else
			aw_dev_info(aw_dev->dev, "unsupported result");
	} else {
		aw_dev_info(aw_dev->dev, "cali check disable");
	}

	aw_dev_info(aw_dev->dev, "done");
}

static int aw_cali_svc_get_dev_re_range(struct aw_device *aw_dev,
						uint32_t *data_buf)
{
	data_buf[RE_MIN_FLAG] = aw_dev->re_min;
	data_buf[RE_MAX_FLAG] = aw_dev->re_max;

	return 0;
}

/* Return a channel mask. Removing one amplifier can leave gaps in the arrays. */
static int aw_cali_svc_get_devs_re_range(struct aw_device *aw_dev,
						uint32_t *data_buf, int num)
{
	int ret, channels = 0;
	struct list_head *dev_list = NULL;
	struct list_head *pos = NULL;
	struct aw_device *local_dev = NULL;

	/*get dev list*/
	ret = aw882xx_dev_get_list_head(&dev_list);
	if (ret) {
		aw_dev_err(aw_dev->dev, "get dev list failed");
		return ret;
	}

	list_for_each(pos, dev_list) {
		local_dev = container_of(pos, struct aw_device, list_node);
		if (local_dev->channel < num) {
			/*buf[0]:pri_l_re_min, buf[1]:pri_l_re_min, buf[2]:pri_r_re_min, buf[3]:pri_r_re_min*/
			data_buf[RE_MIN_FLAG + local_dev->channel * 2] =
				local_dev->re_min;
			data_buf[RE_MAX_FLAG + local_dev->channel * 2] =
				local_dev->re_max;
			channels |= BIT(local_dev->channel);
		} else {
			aw_dev_err(local_dev->dev, "channel num[%d] overflow buf num[%d]",
						local_dev->channel, num);
			return -EINVAL;
		}
	}

	return channels;
}

static int aw_cali_store_cali_re(struct aw_device *aw_dev, int32_t re)
{
	int ret = 0;

	if (((re >= aw_dev->re_min) && (re <= aw_dev->re_max)) ||
			aw_dev->cali_desc.cali_check_st) {
		aw_dev->cali_desc.cali_re = re;
		ret = aw_cali_write_re_to_nvram(re, aw_dev->channel);
		if (ret) {
			aw_dev_err(aw_dev->dev, "write re to nvram failed!");
			goto store_cali_re_failed;
		}
		aw_dev_info(aw_dev->dev, "store cali re is %d", re);
	}

	if ((re < aw_dev->re_min) || (re > aw_dev->re_max)) {
		aw_dev_info(aw_dev->dev, "re[%d] out of range {%d, %d}",
						re, aw_dev->re_min, aw_dev->re_max);
		ret = -EINVAL;
		goto store_cali_re_failed;
	}

	if (aw_dev->cali_desc.cali_check_st)
		aw_dev->cali_desc.cali_result = CALI_RESULT_NORMAL;

	return 0;

store_cali_re_failed:
	if (aw_dev->cali_desc.cali_check_st) {
		aw_dev->cali_desc.cali_result = CALI_RESULT_ERROR;
		aw_cali_svc_run_mute(aw_dev, aw_dev->cali_desc.cali_result);
	}
	return ret;
}

/*********************************aw_cali_sevice*********************************************************/
static int aw_cali_svc_dev_get_re(struct aw_device *aw_dev)
{
	int ret, i;
	int32_t re[AW_CALI_READ_RE_TIMES] = {0};
	int32_t sum = 0;

	for (i = 0; i < AW_CALI_READ_RE_TIMES; i++) {
		ret = aw882xx_dsp_read_r0(aw_dev, &re[i]);
		if (ret) {
			aw_dev_err(aw_dev->dev, "get re failed!");
			if (aw_dev->cali_desc.cali_check_st) {
				aw_dev->cali_desc.cali_result = CALI_RESULT_ERROR;
				aw_cali_svc_run_mute(aw_dev, aw_dev->cali_desc.cali_result);
			}
			return ret;
		}
		sum += re[i];
		usleep_range(AW_32000_US, AW_32000_US + 10);
	}
	re[0] = sum / AW_CALI_READ_RE_TIMES;

	aw_dev->cali_desc.cali_re = re[0];

	ret = aw_cali_store_cali_re(aw_dev, aw_dev->cali_desc.cali_re);
	return ret;
}

static int aw_cali_svc_dev_get_f0(struct aw_device *aw_dev)
{
	int ret, i;
	int32_t f0[AW_CALI_READ_F0_Q_TIMES] = {0};
	int32_t sum = 0;

	for (i = 0; i < AW_CALI_READ_F0_Q_TIMES; i++) {
		ret = aw882xx_dsp_read_f0(aw_dev, &f0[i]);
		if (ret) {
			aw_dev_err(aw_dev->dev, "get f0 failed!");
			return ret;
		}
		sum += f0[i];
		usleep_range(AW_70000_US, AW_70000_US + 10);
	}
	f0[0] = sum / AW_CALI_READ_F0_Q_TIMES;

	aw_dev->cali_desc.cali_f0 = f0[0];
	return 0;
}

static int aw_cali_svc_dev_get_f0_q(struct aw_device *aw_dev)
{
	int ret, i;
	int32_t f0[AW_CALI_READ_F0_Q_TIMES] = {0};
	int32_t q[AW_CALI_READ_F0_Q_TIMES] = {0};
	int32_t sum_f0 = 0, sum_q = 0;

	for (i = 0; i < AW_CALI_READ_F0_Q_TIMES; i++) {
		ret = aw882xx_dsp_read_f0_q(aw_dev, &f0[i], &q[i]);
		if (ret) {
			aw_dev_err(aw_dev->dev, "get f0 failed!");
			return ret;
		}
		sum_f0 += f0[i];
		sum_q += q[i];
		usleep_range(AW_70000_US, AW_70000_US + 10);
	}
	f0[0] = sum_f0 / AW_CALI_READ_F0_Q_TIMES;
	q[0] = sum_q / AW_CALI_READ_F0_Q_TIMES;
	aw_dev->cali_desc.cali_f0 = f0[0];
	aw_dev->cali_desc.cali_q = q[0];
	aw_dev_dbg(aw_dev->dev, "cali f0 is %d, q is %d",
			aw_dev->cali_desc.cali_f0, aw_dev->cali_desc.cali_q);
	return 0;
}


/* Legacy primary and secondary pairs each share one DSP command endpoint.
 * Later protocols include the channel in the message. IV writes are local.
 * A NULL target requests all channels for an automatic measurement.
 */
static bool aw_cali_target_busy(struct list_head *devices, struct aw_device *target,
				struct file *owner)
{
	struct aw_device *dev;

	lockdep_assert_held(&aw882xx_dev_lock);
	list_for_each_entry(dev, devices, list_node) {
		struct aw_cali_desc *desc = &dev->cali_desc;

		if (!desc->status)
			continue;
		if (dev == target && owner && desc->manual_owner == owner)
			continue;
		if (!target || dev == target)
			return true;
		if (target->channel < AW_DEV_CH_TERT_L &&
		    dev->channel == (target->channel ^ 1) &&
		    desc->status != CALI_OPS_IV)
			return true;
	}
	return false;
}

/* Noise has distinct left/right opcodes, even on a shared legacy endpoint. */
static int aw_cali_peer_noise(struct aw_device *aw_dev, bool enable)
{
	uint32_t id = (aw_dev->channel & 1) ? AW_MSG_ID_NOISE_L : AW_MSG_ID_NOISE_R;
	int32_t value = enable;

	return aw882xx_dsp_write_dsp_msg(aw_dev, id, (char *)&value, sizeof(value));
}

/* Keep each operation pending until the corresponding write succeeds. */
static int aw_cali_restore(struct aw_device *aw_dev)
{
	struct aw_cali_desc *desc = &aw_dev->cali_desc;
	unsigned int pending = desc->status;
	int ret, err = 0;

	lockdep_assert_held(&aw882xx_dev_lock);
	if (!pending || desc->manual_owner)
		return 0;

	if (pending & CALI_OPS_DISABLE) {
		ret = aw882xx_dsp_cali_en(aw_dev, MSG_CALI_DISABLE_DATA);
		if (ret < 0)
			err = ret;
		else
			pending &= ~CALI_OPS_DISABLE;
	}
	if ((pending & CALI_OPS_HMUTE) && !(pending & CALI_OPS_DISABLE)) {
		ret = aw882xx_dsp_hmute_en(aw_dev, false);
		if (ret < 0)
			err = ret;
		else
			pending &= ~CALI_OPS_HMUTE;
	}
	if (pending & CALI_OPS_NOISE) {
		ret = aw882xx_dsp_noise_en(aw_dev, false);
		if (ret < 0)
			err = ret;
		else
			pending &= ~CALI_OPS_NOISE;
	}
	if (pending & CALI_OPS_PEER_NOISE) {
		ret = aw_cali_peer_noise(aw_dev, false);
		if (ret < 0)
			err = ret;
		else
			pending &= ~CALI_OPS_PEER_NOISE;
	}
	if (pending == CALI_OPS_IV) {
		ret = aw882xx_dev_iv_forbidden_output(aw_dev, true);
		if (ret < 0)
			err = ret;
		else
			pending &= ~CALI_OPS_IV;
	}
	WRITE_ONCE(desc->status, pending);
	return err;
}

static int aw_cali_restore_or_retry(struct aw_device *aw_dev)
{
	int ret = aw_cali_restore(aw_dev);

	if (ret < 0) {
		dev_err_ratelimited(aw_dev->dev, "calibration cleanup pending: %d\n", ret);
		queue_delayed_work(system_freezable_wq, &aw_dev->cali_desc.restore_work,
				   msecs_to_jiffies(1000));
	}
	return ret;
}

/* Playback owns subsequent mute decisions. Calibration already unmuted at
 * entry. Apply an error mute synchronously, never from a delayed retry.
 */
static void aw_cali_end_session(struct aw_device *aw_dev)
{
	struct aw_cali_desc *desc = &aw_dev->cali_desc;

	lockdep_assert_held(&aw882xx_dev_lock);
	if ((desc->status & (CALI_OPS_MANUAL | CALI_OPS_MEASURE)) &&
	    desc->cali_result == CALI_RESULT_ERROR)
		aw_cali_svc_run_mute(aw_dev, CALI_RESULT_ERROR);
	desc->manual_owner = NULL;
	WRITE_ONCE(desc->status, desc->status & ~(CALI_OPS_MANUAL | CALI_OPS_MEASURE));
}

static int aw_cali_set_manual(struct aw_device *aw_dev, struct file *file, bool enable)
{
	struct aw_cali_desc *desc = &aw_dev->cali_desc;

	lockdep_assert_held(&aw882xx_dev_lock);
	if (desc->status && desc->manual_owner != file)
		return -EBUSY;
	if (!enable) {
		aw_cali_end_session(aw_dev);
		return aw_cali_restore_or_retry(aw_dev);
	}
	if (!(desc->status & CALI_OPS_MANUAL)) {
		desc->manual_owner = file;
		WRITE_ONCE(desc->status, desc->status | CALI_OPS_MANUAL);
		aw_cali_svc_run_mute(aw_dev, CALI_RESULT_NORMAL);
	}
	return 0;
}

/* Firmware can accept an enable even when the transport reports a failure.
 * Retain responsibility until a disable succeeds or recovery takes over.
 */
static int aw_cali_manual_write(struct aw_device *aw_dev, struct file *file,
				unsigned int op, int32_t value)
{
	struct aw_cali_desc *desc = &aw_dev->cali_desc;
	int ret;

	lockdep_assert_held(&aw882xx_dev_lock);
	if (value) {
		desc->manual_owner = file;
		WRITE_ONCE(desc->status, desc->status | op);
	}
	switch (op) {
	case CALI_OPS_DISABLE:
		ret = aw882xx_dsp_cali_en(aw_dev, value);
		break;
	case CALI_OPS_HMUTE:
		ret = aw882xx_dsp_hmute_en(aw_dev, value);
		break;
	case CALI_OPS_NOISE:
		ret = aw882xx_dsp_noise_en(aw_dev, value);
		break;
	case CALI_OPS_PEER_NOISE:
		ret = aw_cali_peer_noise(aw_dev, value);
		break;
	default:
		return -EINVAL;
	}
	if (!value && !ret) {
		WRITE_ONCE(desc->status, desc->status & ~op);
		if (!desc->status)
			desc->manual_owner = NULL;
	}
	return ret;
}

static void aw_cali_restore_work(struct work_struct *work)
{
	struct aw_cali_desc *desc = container_of(to_delayed_work(work),
						struct aw_cali_desc, restore_work);
	struct aw_device *aw_dev = container_of(desc, struct aw_device, cali_desc);

	guard(mutex)(&aw882xx_dev_lock);
	if (!list_empty(&aw_dev->list_node))
		aw_cali_restore_or_retry(aw_dev);
}

void aw882xx_cali_detach(struct aw_device *aw_dev)
{
	struct list_head *devices;
	struct aw_device *peer;
	unsigned int pending, shared;

	lockdep_assert_held(&aw882xx_dev_lock);
	aw_cali_end_session(aw_dev);
	if (!aw_cali_restore(aw_dev))
		return;

	pending = aw_dev->cali_desc.status;
	aw_dev_err(aw_dev->dev, "calibration cleanup at unbind: %#x", pending);
	/* The old protocol addresses one DSP endpoint per pair. The survivor
	 * can finish DSP writes, but cannot restore the departing chip's IV.
	 */
	if (aw_dev->channel >= AW_DEV_CH_TERT_L ||
	    aw882xx_dev_get_list_head(&devices))
		return;
	shared = pending & (CALI_OPS_DISABLE | CALI_OPS_HMUTE);
	if (pending & CALI_OPS_NOISE)
		shared |= CALI_OPS_PEER_NOISE;
	if (pending & CALI_OPS_PEER_NOISE)
		shared |= CALI_OPS_NOISE;
	if (!shared)
		return;
	list_for_each_entry(peer, devices, list_node) {
		struct aw_cali_desc *desc = &peer->cali_desc;

		if (peer->channel != (aw_dev->channel ^ 1))
			continue;
		WRITE_ONCE(desc->status, desc->status | shared);
		queue_delayed_work(system_freezable_wq, &desc->restore_work,
				   msecs_to_jiffies(1000));
		break;
	}
}

static int aw_cali_start(struct aw_device *aw_dev, int data_type, unsigned int flag)
{
	struct aw_cali_desc *desc = &aw_dev->cali_desc;
	bool re = data_type == CALI_DATA_RE;
	unsigned int pending = re ? flag & CALI_OPS_HMUTE : flag & CALI_OPS_NOISE;
	int ret;

	WRITE_ONCE(desc->status, CALI_OPS_MEASURE | CALI_OPS_IV);
	aw_cali_svc_run_mute(aw_dev, CALI_RESULT_NORMAL);
	ret = aw882xx_dev_iv_forbidden_output(aw_dev, false);
	if (ret < 0)
		return ret;

	/* A failed enable can still have reached the DSP. */
	WRITE_ONCE(desc->status, pending | CALI_OPS_DISABLE | CALI_OPS_MEASURE | CALI_OPS_IV);
	if (pending & CALI_OPS_HMUTE) {
		ret = aw882xx_dsp_hmute_en(aw_dev, true);
		if (ret < 0)
			return ret;
	}
	if (pending & CALI_OPS_NOISE) {
		ret = aw882xx_dsp_noise_en(aw_dev, true);
		if (ret < 0)
			return ret;
	}
	return aw882xx_dsp_cali_en(aw_dev, re ? MSG_CALI_RE_ENABLE_DATA :
				   MSG_CALI_F0_ENABLE_DATA);
}

static int aw_cali_measure(struct aw_device *aw_dev, bool single,
			   int data_type, unsigned int flag)
{
	struct list_head *devices;
	struct aw_device *dev;
	int ret, err;

	ret = aw882xx_dev_get_list_head(&devices);
	if (ret)
		return ret;

	if (aw_cali_target_busy(devices, single ? aw_dev : NULL, NULL))
		return -EBUSY;

	list_for_each_entry(dev, devices, list_node) {
		if (single && dev != aw_dev)
			continue;
		ret = aw_cali_start(dev, data_type, flag);
		if (ret < 0)
			goto restore;
	}

	ret = aw882xx_dev_wait_calibration(data_type == CALI_DATA_RE ?
					  READ_ONCE(g_cali_re_time) : 5000);
	if (ret)
		goto restore;

	list_for_each_entry(dev, devices, list_node) {
		if (single && dev != aw_dev)
			continue;
		if (data_type == CALI_DATA_RE)
			ret = aw_cali_svc_dev_get_re(dev);
		else if (data_type == CALI_DATA_F0)
			ret = aw_cali_svc_dev_get_f0(dev);
		else
			ret = aw_cali_svc_dev_get_f0_q(dev);
		if (ret < 0)
			break;
	}

restore:
	/* Attempt every channel even if the first restore failed. */
	list_for_each_entry(dev, devices, list_node) {
		if (single && dev != aw_dev)
			continue;
		aw_cali_end_session(dev);
		err = aw_cali_restore_or_retry(dev);
		if (err < 0)
			ret = err;
	}
	return ret;
}

static int aw_cali_svc_cali_cmd(struct aw_device *aw_dev, int cmd,
				bool single, unsigned int flag)
{
	int ret;

	switch (cmd) {
	case AW_CALI_CMD_RE:
		return aw_cali_measure(aw_dev, single, CALI_DATA_RE, flag);
	case AW_CALI_CMD_RE_F0:
	case AW_CALI_CMD_RE_F0_Q:
		ret = aw_cali_measure(aw_dev, single, CALI_DATA_RE, flag);
		if (ret < 0)
			return ret;
		fallthrough;
	case AW_CALI_CMD_F0:
	case AW_CALI_CMD_F0_Q:
		if (cmd == AW_CALI_CMD_F0_Q || cmd == AW_CALI_CMD_RE_F0_Q)
			return aw_cali_measure(aw_dev, single, CALI_DATA_F0_Q, flag);
		return aw_cali_measure(aw_dev, single, CALI_DATA_F0, flag);
	default:
		return -EINVAL;
	}
}

static int aw_cali_svc_get_devs_cali_re(struct aw_device *aw_dev, int32_t *re_buf, int num)
{
	int ret, channels = 0;
	struct list_head *dev_list = NULL;
	struct list_head *pos = NULL;
	struct aw_device *local_dev = NULL;

	/* get dev list */
	ret = aw882xx_dev_get_list_head(&dev_list);
	if (ret) {
		aw_dev_err(aw_dev->dev, "get dev list failed");
		return ret;
	}

	list_for_each(pos, dev_list) {
		local_dev = container_of(pos, struct aw_device, list_node);
		if (local_dev->channel < num) {
			re_buf[local_dev->channel] = local_dev->cali_desc.cali_re;
			channels |= BIT(local_dev->channel);
		} else {
			aw_dev_err(aw_dev->dev, "channel num[%d] overflow buf num[%d]",
						local_dev->channel, num);
			return -EINVAL;
		}
	}

	return channels;
}

static int aw_cali_svc_get_devs_r0(struct aw_device *aw_dev, int32_t *re_buf, int num)
{
	int ret, channels = 0;
	struct list_head *dev_list = NULL;
	struct list_head *pos = NULL;
	struct aw_device *local_dev = NULL;

	/* get dev list */
	ret = aw882xx_dev_get_list_head(&dev_list);
	if (ret) {
		aw_dev_err(aw_dev->dev, "get dev list failed");
		return ret;
	}

	list_for_each(pos, dev_list) {
		local_dev = container_of(pos, struct aw_device, list_node);
		if (local_dev->channel < num) {
			ret = aw882xx_dsp_read_r0(local_dev, &re_buf[local_dev->channel]);
			if (ret) {
				aw_dev_err(local_dev->dev, "get re failed!");
				return ret;
			}
			channels |= BIT(local_dev->channel);
		} else {
			aw_dev_err(aw_dev->dev, "channel num[%d] overflow buf num[%d] ",
						 local_dev->channel, num);
		}
	}
	return channels;
}

static int aw_cali_svc_get_devs_te(struct aw_device *aw_dev, int32_t *te_buf, int num)
{
	int ret, channels = 0;
	struct list_head *dev_list = NULL;
	struct list_head *pos = NULL;
	struct aw_device *local_dev = NULL;

	/* get dev list */
	ret = aw882xx_dev_get_list_head(&dev_list);
	if (ret) {
		aw_dev_err(aw_dev->dev, "get dev list failed");
		return ret;
	}

	list_for_each(pos, dev_list) {
		local_dev = container_of(pos, struct aw_device, list_node);
		if (local_dev->channel < num) {
			ret = aw882xx_dsp_read_te(local_dev, &te_buf[local_dev->channel]);
			if (ret) {
				aw_dev_err(local_dev->dev, "get re failed!");
				return ret;
			}
			channels |= BIT(local_dev->channel);
		} else {
			aw_dev_err(aw_dev->dev, "channel num[%d] overflow buf num[%d]",
					local_dev->channel, num);
		}
	}

	return channels;
}

static int aw_cali_svc_get_devs_st(struct aw_device *aw_dev, int32_t *st_buf, int num)
{
	int ret, channels = 0;
	struct list_head *dev_list = NULL;
	struct list_head *pos = NULL;
	struct aw_device *local_dev = NULL;

	/*get dev list*/
	ret = aw882xx_dev_get_list_head(&dev_list);
	if (ret) {
		aw_dev_err(aw_dev->dev, "get dev list failed");
		return ret;
	}

	list_for_each(pos, dev_list) {
		local_dev = container_of(pos, struct aw_device, list_node);
		if (local_dev->channel < num) {
			ret = aw882xx_dsp_read_st(local_dev, &st_buf[local_dev->channel << 1], &st_buf[(local_dev->channel << 1) + 1]);
			if (ret) {
				aw_dev_err(local_dev->dev, "get re failed!");
				return ret;
			}
			channels |= BIT(local_dev->channel);
		} else {
			aw_dev_err(aw_dev->dev, "channel num[%d] overflow buf num[%d]",
						local_dev->channel, num);
		}
	}
	return channels;
}

static int aw_cali_svc_get_devs_cali_f0(struct aw_device *aw_dev, int32_t *f0_buf, int num)
{
	int ret, channels = 0;
	struct list_head *dev_list = NULL;
	struct list_head *pos = NULL;
	struct aw_device *local_dev = NULL;

	/*get dev list*/
	ret = aw882xx_dev_get_list_head(&dev_list);
	if (ret) {
		aw_dev_err(aw_dev->dev, "get dev list failed");
		return ret;
	}

	list_for_each(pos, dev_list) {
		local_dev = container_of(pos, struct aw_device, list_node);
		if (local_dev->channel < num) {
			f0_buf[local_dev->channel] = local_dev->cali_desc.cali_f0;
			channels |= BIT(local_dev->channel);
		} else {
			aw_dev_err(aw_dev->dev, "channel num[%d] overflow buf num[%d]",
						local_dev->channel, num);
		}
	}

	return channels;
}

static int aw_cali_svc_get_devs_f0(struct aw_device *aw_dev, int32_t *f0_buf, int num)
{
	int ret, channels = 0;
	struct list_head *dev_list = NULL;
	struct list_head *pos = NULL;
	struct aw_device *local_dev = NULL;

	/* get dev list */
	ret = aw882xx_dev_get_list_head(&dev_list);
	if (ret) {
		aw_dev_err(aw_dev->dev, "get dev list failed");
		return ret;
	}

	list_for_each(pos, dev_list) {
		local_dev = container_of(pos, struct aw_device, list_node);
		if (local_dev->channel < num) {
			ret = aw882xx_dsp_read_f0(local_dev, &f0_buf[local_dev->channel]);
			if (ret) {
				aw_dev_err(local_dev->dev, "get re failed!");
				return ret;
			}
			channels |= BIT(local_dev->channel);
		} else {
			aw_dev_err(aw_dev->dev, "channel num[%d] overflow buf num[%d]",
					local_dev->channel, num);
		}
	}
	return channels;
}

static int aw_cali_svc_get_devs_cali_f0_q(struct aw_device *aw_dev,
			int32_t *f0_buf, int32_t *q_buf, int num)
{
	int ret, channels = 0;
	struct list_head *dev_list = NULL;
	struct list_head *pos = NULL;
	struct aw_device *local_dev = NULL;

	/*get dev list*/
	ret = aw882xx_dev_get_list_head(&dev_list);
	if (ret) {
		aw_dev_err(aw_dev->dev, "get dev list failed");
		return ret;
	}

	list_for_each(pos, dev_list) {
		local_dev = container_of(pos, struct aw_device, list_node);
		if (local_dev->channel < num) {
			f0_buf[local_dev->channel] = local_dev->cali_desc.cali_f0;
			q_buf[local_dev->channel] = local_dev->cali_desc.cali_q;
			channels |= BIT(local_dev->channel);
		} else {
			aw_dev_err(aw_dev->dev, "channel num[%d] overflow buf num[%d]",
					local_dev->channel, num);
		}
	}
	return channels;
}

static int aw_cali_svc_set_devs_re_str(struct aw_device *aw_dev, const char *re_str)
{
	int ret, cnt = 0;
	struct list_head *dev_list, *pos = NULL;
	struct aw_device *local_dev = NULL;
	int re_data[AW_DEV_CH_MAX] = {0};

	/* get dev list */
	ret = aw882xx_dev_get_list_head(&dev_list);
	if (ret) {
		aw_dev_err(aw_dev->dev, "get dev list failed");
		return ret;
	}

	ret = sscanf(re_str, "pri_l:%d pri_r:%d sec_l:%d sec_r:%d tert_l:%d tert_r:%d quat_l:%d quat_r:%d",
					&re_data[AW_DEV_CH_PRI_L],
					&re_data[AW_DEV_CH_PRI_R],
					&re_data[AW_DEV_CH_SEC_L],
					&re_data[AW_DEV_CH_SEC_R],
					&re_data[AW_DEV_CH_TERT_L],
					&re_data[AW_DEV_CH_TERT_R],
					&re_data[AW_DEV_CH_QUAT_L],
					&re_data[AW_DEV_CH_QUAT_R]);

	if (ret <= 0) {
		aw_dev_err(aw_dev->dev, "unsupport str[%s]", re_str);
		return -EINVAL;
	}

	aw_dev_dbg(aw_dev->dev, "pri_l:%d pri_r:%d sec_l:%d sec_r:%d tert_l:%d tert_r:%d quat_l:%d quat_r:%d",
					re_data[AW_DEV_CH_PRI_L],
					re_data[AW_DEV_CH_PRI_R],
					re_data[AW_DEV_CH_SEC_L],
					re_data[AW_DEV_CH_SEC_R],
					re_data[AW_DEV_CH_TERT_L],
					re_data[AW_DEV_CH_TERT_R],
					re_data[AW_DEV_CH_QUAT_L],
					re_data[AW_DEV_CH_QUAT_R]);

	list_for_each(pos, dev_list) {
		local_dev = container_of(pos, struct aw_device, list_node);
		if (local_dev->channel < AW_DEV_CH_MAX) {
			ret = aw_cali_store_cali_re(local_dev, re_data[local_dev->channel]);
			if (ret < 0)
				return ret;
			cnt++;
		}
	}
	return cnt;

}

static int aw_cali_svc_get_cmd_form_str(struct aw_device *aw_dev, const char *buf)
{
	int i;

	for (i = 0; i < CALI_STR_MAX; i++) {
		if (!strncmp(cali_str[i], buf, strlen(cali_str[i])))
			break;

	}

	if (i == CALI_STR_MAX) {
		aw_dev_err(aw_dev->dev, "supported cmd [%s]!", buf);
		return -EINVAL;
	}

	aw_dev_info(aw_dev->dev, "find str [%s]", cali_str[i]);
	return i;
}

/*********************************aw_cali_sevice*********************************************************/


/*****************************attr   start***************************************************/
static ssize_t cali_time_store(struct device *dev,
	struct device_attribute *attr, const char *buf, size_t count)
{
	int ret;
	uint32_t time;
	struct aw882xx *aw882xx = dev_get_drvdata(dev);
	struct aw_device *aw_dev = aw882xx->aw_pa;

	ret = kstrtoint(buf, 0, &time);
	if (ret < 0) {
		aw_dev_err(aw_dev->dev, "read buf %s failed\n",
			buf);
		return ret;
	}

	if (time < 400) {
		aw_dev_err(aw_dev->dev, "time:%d is too short, no set",
			time);
		return -EINVAL;
	}

	WRITE_ONCE(g_cali_re_time, time);
	aw_dev_dbg(aw_dev->dev, "time:%d", time);

	return count;
}

static ssize_t cali_time_show(struct device *dev,
	struct device_attribute *attr, char *buf)
{
	ssize_t len = 0;

	len += snprintf(buf+len, PAGE_SIZE-len,
		"time: %d\n", READ_ONCE(g_cali_re_time));

	return len;
}

static ssize_t cali_store(struct device *dev,
	struct device_attribute *attr, const char *buf, size_t count)
{
	int ret;
	struct aw882xx *aw882xx = dev_get_drvdata(dev);
	struct aw_device *aw_dev = aw882xx->aw_pa;

	guard(mutex)(&aw882xx_dev_lock);
	if (list_empty(&aw_dev->list_node))
		return -ENODEV;

	ret = aw_cali_svc_get_cmd_form_str(aw_dev, buf);
	if (ret < 0) {
		aw_dev_err(aw_dev->dev, "supported cmd [%s]!", buf);
		return -EPERM;
	}

	switch (ret) {
	case CALI_STR_CALI_RE_F0:
		ret = aw_cali_svc_cali_cmd(aw_dev, AW_CALI_CMD_RE_F0,
			is_single_cali, CALI_OPS_HMUTE|CALI_OPS_NOISE);
		break;
	case CALI_STR_CALI_RE:
		ret = aw_cali_svc_cali_cmd(aw_dev, AW_CALI_CMD_RE,
			is_single_cali, CALI_OPS_HMUTE);
		break;
	case CALI_STR_CALI_F0:
		ret = aw_cali_svc_cali_cmd(aw_dev, AW_CALI_CMD_F0,
			is_single_cali, CALI_OPS_NOISE);
		break;
	default:
		aw_dev_err(aw_dev->dev, "supported cmd [%s]!", buf);
		return -EPERM;
	}
	if (ret < 0)
		return ret;
	return count;
}

static ssize_t cali_re_store(struct device *dev,
	struct device_attribute *attr, const char *buf, size_t count)
{
	int ret;
	struct aw882xx *aw882xx = dev_get_drvdata(dev);
	struct aw_device *aw_dev = aw882xx->aw_pa;
	int data = 0;

	guard(mutex)(&aw882xx_dev_lock);
	if (list_empty(&aw_dev->list_node))
		return -ENODEV;

	if (is_single_cali) {
		ret = kstrtoint(buf, 0, &data);
		if (ret < 0) {
			aw_dev_err(aw882xx->dev, " read buf %s failed", buf);
			return ret;
		}
		ret = aw_cali_store_cali_re(aw_dev, data);
		if (ret < 0) {
			aw_dev_err(aw_dev->dev, "set re %d failed", data);
			return -EPERM;
		}
	} else {
		ret = aw_cali_svc_set_devs_re_str(aw_dev, buf);
		if (ret <= 0) {
			aw_dev_err(aw_dev->dev, "set re str %s failed", buf);
			return -EPERM;
		}
	}

	return count;
}

static ssize_t cali_re_show(struct device *dev,
	struct device_attribute *attr, char *buf)
{
	int ret, i;
	unsigned long channels;
	struct aw882xx *aw882xx = dev_get_drvdata(dev);
	struct aw_device *aw_dev = aw882xx->aw_pa;
	ssize_t len = 0;
	int32_t cali_re[AW_DEV_CH_MAX] = {0};

	guard(mutex)(&aw882xx_dev_lock);
	if (list_empty(&aw_dev->list_node))
		return -ENODEV;

	ret = aw_cali_svc_cali_cmd(aw_dev, AW_CALI_CMD_RE, is_single_cali, CALI_OPS_HMUTE);
	if (ret < 0)
		return ret;

	if (is_single_cali) {
		len += snprintf(buf+len, PAGE_SIZE-len, "%d\n", aw_dev->cali_desc.cali_re);
	} else {
		ret = aw_cali_svc_get_devs_cali_re(aw_dev, cali_re, AW_DEV_CH_MAX);
		if (ret <= 0) {
			aw_dev_err(aw_dev->dev, "get re failed ");
			len += snprintf(buf+len, PAGE_SIZE-len, "get re failed\n");
		} else {
			channels = ret;
			for_each_set_bit(i, &channels, AW_DEV_CH_MAX)
				len += snprintf(buf+len, PAGE_SIZE-len, "%s:%d mOhms ", ch_name[i], cali_re[i]);
			len += snprintf(buf+len, PAGE_SIZE-len, "\n");
		}
	}

	return len;
}

static ssize_t cali_f0_store(struct device *dev,
	struct device_attribute *attr, const char *buf, size_t count)
{
	int ret;
	struct aw882xx *aw882xx = dev_get_drvdata(dev);
	struct aw_device *aw_dev = aw882xx->aw_pa;

	guard(mutex)(&aw882xx_dev_lock);
	if (list_empty(&aw_dev->list_node))
		return -ENODEV;

	ret = aw_cali_svc_cali_cmd(aw_dev, AW_CALI_CMD_F0, is_single_cali, CALI_OPS_NOISE);
	if (ret < 0)
		return ret;
	return count;
}

static ssize_t cali_f0_show(struct device *dev,
	struct device_attribute *attr, char *buf)
{
	int ret, i;
	unsigned long channels;
	struct aw882xx *aw882xx = dev_get_drvdata(dev);
	struct aw_device *aw_dev = aw882xx->aw_pa;
	ssize_t len = 0;
	int32_t cali_f0[AW_DEV_CH_MAX] = {0};

	guard(mutex)(&aw882xx_dev_lock);
	if (list_empty(&aw_dev->list_node))
		return -ENODEV;

	ret = aw_cali_svc_cali_cmd(aw_dev, AW_CALI_CMD_F0, is_single_cali, CALI_OPS_NOISE);
	if (ret < 0)
		return ret;

	if (is_single_cali) {
		len += snprintf(buf+len, PAGE_SIZE-len, "%d\n", aw_dev->cali_desc.cali_f0);
	} else {
		ret = aw_cali_svc_get_devs_cali_f0(aw_dev, cali_f0, AW_DEV_CH_MAX);
		if (ret <= 0) {
			aw_dev_err(aw_dev->dev, "get f0 failed ");
			len += snprintf(buf+len, PAGE_SIZE-len, "get f0 failed\n");
		} else {
			channels = ret;
			for_each_set_bit(i, &channels, AW_DEV_CH_MAX)
				len += snprintf(buf+len, PAGE_SIZE-len, "%s:%d ", ch_name[i], cali_f0[i]);
			len += snprintf(buf+len, PAGE_SIZE-len, "\n");
		}
	}

	return len;
}

static ssize_t re_show_show(struct device *dev,
	struct device_attribute *attr, char *buf)
{
	int ret, i;
	unsigned long channels;
	struct aw882xx *aw882xx = dev_get_drvdata(dev);
	struct aw_device *aw_dev = aw882xx->aw_pa;
	ssize_t len = 0;
	int32_t cali_re[AW_DEV_CH_MAX] = {0};

	guard(mutex)(&aw882xx_dev_lock);
	if (list_empty(&aw_dev->list_node))
		return -ENODEV;

	if (is_single_cali) {
		len += snprintf(buf+len, PAGE_SIZE-len, "%d\n", aw_dev->cali_desc.cali_re);
	} else {
		ret = aw_cali_svc_get_devs_cali_re(aw_dev, cali_re, AW_DEV_CH_MAX);
		if (ret <= 0) {
			aw_dev_err(aw_dev->dev, "get re failed ");
		} else {
			channels = ret;
			for_each_set_bit(i, &channels, AW_DEV_CH_MAX)
				len += snprintf(buf+len, PAGE_SIZE-len, "%s:%d mOhms ", ch_name[i], cali_re[i]);
		}
		len += snprintf(buf+len, PAGE_SIZE-len, "\n");
	}

	return len;
}

static ssize_t f0_show_show(struct device *dev,
	struct device_attribute *attr, char *buf)
{
	int ret, i;
	unsigned long channels;
	struct aw882xx *aw882xx = dev_get_drvdata(dev);
	struct aw_device *aw_dev = aw882xx->aw_pa;
	ssize_t len = 0;
	int32_t cali_f0[AW_DEV_CH_MAX] = {0};

	guard(mutex)(&aw882xx_dev_lock);
	if (list_empty(&aw_dev->list_node))
		return -ENODEV;

	if (is_single_cali) {
		len += snprintf(buf+len, PAGE_SIZE-len, "%d\n", aw_dev->cali_desc.cali_f0);
	} else {
		ret = aw_cali_svc_get_devs_cali_f0(aw_dev, cali_f0, AW_DEV_CH_MAX);
		if (ret <= 0) {
			aw_dev_err(aw_dev->dev, "get f0 failed");
		} else {
			channels = ret;
			for_each_set_bit(i, &channels, AW_DEV_CH_MAX)
				len += snprintf(buf+len, PAGE_SIZE-len, "%s:%d", ch_name[i], cali_f0[i]);
			len += snprintf(buf+len, PAGE_SIZE-len, "\n");
		}
	}

	return len;
}

static ssize_t re_range_show(struct device *dev,
	struct device_attribute *attr, char *buf)
{
	ssize_t len = 0;
	struct aw882xx *aw882xx = dev_get_drvdata(dev);
	struct aw_device *aw_dev = aw882xx->aw_pa;
	uint32_t range_buf[RE_RANGE_NUM] = { 0 };

	aw_cali_svc_get_dev_re_range(aw_dev, range_buf);

	len += snprintf(buf + len, PAGE_SIZE - len,
		"re_min value: [%d] mOhms\n", range_buf[RE_MIN_FLAG]);
	len += snprintf(buf + len, PAGE_SIZE - len,
		"re_max value: [%d] mOhms\n", range_buf[RE_MAX_FLAG]);

	return len;
}

/*set cali time*/
static DEVICE_ATTR_RW(cali_time);
/*start cali*/
static DEVICE_ATTR_WO(cali);
/*cali re*/
static DEVICE_ATTR_RW(cali_re);
/*cali_f0*/
static DEVICE_ATTR_RW(cali_f0);
/*show cali_re*/
static DEVICE_ATTR_RO(re_show);
/*show cali_f0*/
static DEVICE_ATTR_RO(f0_show);
/*show re_range*/
static DEVICE_ATTR_RO(re_range);

static struct attribute *aw_cali_attr[] = {
	&dev_attr_cali_time.attr,
	&dev_attr_cali.attr,
	&dev_attr_cali_re.attr,
	&dev_attr_cali_f0.attr,
	&dev_attr_re_show.attr,
	&dev_attr_f0_show.attr,
	&dev_attr_re_range.attr,
	NULL
};

static struct attribute_group aw_cali_attr_group = {
	.attrs = aw_cali_attr
};

static void aw_cali_attr_init(struct aw_device *aw_dev)
{
	int ret;

	aw_dev_info(aw_dev->dev, "enter");

	ret = sysfs_create_group(&aw_dev->dev->kobj, &aw_cali_attr_group);
	if (ret < 0)
		aw_dev_info(aw_dev->dev, "error creating sysfs cali attr files");
}

static void aw_cali_attr_deinit(struct aw_device *aw_dev)
{
	sysfs_remove_group(&aw_dev->dev->kobj, &aw_cali_attr_group);
	aw_dev_info(aw_dev->dev, "attr files deinit");
}

/*****************************attr   end***************************************************/

/*****************************class node******************************************************/
static ssize_t aw_cali_class_time_show(const struct class *class, const struct class_attribute *attr, char *buf)
{
	ssize_t len = 0;

	len += snprintf(buf+len, PAGE_SIZE-len,
		"time: %d\n", READ_ONCE(g_cali_re_time));

	return len;
}

static ssize_t aw_cali_class_time_store(const struct class *class,
					const struct class_attribute *attr, const char *buf, size_t len)
{
	int ret;
	uint32_t time;

	ret = kstrtoint(buf, 0, &time);
	if (ret < 0) {
		aw_pr_err("read buf %s failed", buf);
		return ret;
	}

	if (time < 400) {
		aw_pr_err("time:%d is too short, no set", time);
		return -EINVAL;
	}

	WRITE_ONCE(g_cali_re_time, time);
	aw_pr_dbg("time:%d", time);

	return len;
}

static ssize_t aw_cali_class_cali_re_show(const struct class *class, const struct class_attribute *attr, char *buf)
{
	int ret, i;
	unsigned long channels;
	struct list_head *dev_list = NULL;
	struct aw_device *local_dev = NULL;
	ssize_t len = 0;
	int32_t cali_re[AW_DEV_CH_MAX] = {0};

	guard(mutex)(&aw882xx_dev_lock);
	ret = aw882xx_dev_get_list_head(&dev_list);
	if (ret) {
		aw_pr_err("get dev list failed");
		return ret;
	}

	local_dev = list_first_entry(dev_list, struct aw_device, list_node);

	ret = aw_cali_svc_cali_cmd(local_dev, AW_CALI_CMD_RE, false, CALI_OPS_HMUTE);
	if (ret < 0)
		return ret;

	ret = aw_cali_svc_get_devs_cali_re(local_dev, cali_re, AW_DEV_CH_MAX);
	if (ret <= 0) {
		aw_dev_err(local_dev->dev, "get re failed");
		len += snprintf(buf+len, PAGE_SIZE-len, "get re failed\n");
	} else {
		channels = ret;
		for_each_set_bit(i, &channels, AW_DEV_CH_MAX)
			len += snprintf(buf+len, PAGE_SIZE-len, "%s:%d mOhms ", ch_name[i], cali_re[i]);
		len += snprintf(buf+len, PAGE_SIZE-len, "\n");
	}

	return len;
}

static ssize_t aw_cali_class_cali_re_store(const struct class *class,
					const struct class_attribute *attr, const char *buf, size_t len)
{
	int ret;
	struct list_head *dev_list = NULL;
	struct aw_device *local_dev = NULL;

	guard(mutex)(&aw882xx_dev_lock);
	ret = aw882xx_dev_get_list_head(&dev_list);
	if (ret) {
		aw_pr_err("get dev list failed");
		return ret;
	}

	local_dev = list_first_entry(dev_list, struct aw_device, list_node);

	ret = aw_cali_svc_set_devs_re_str(local_dev, buf);
	if (ret <= 0) {
		aw_dev_err(local_dev->dev, "set re str %s failed", buf);
		return -EPERM;
	}

	return len;
}

static ssize_t aw_cali_class_cali_f0_show(const struct class *class, const struct class_attribute *attr, char *buf)
{
	int ret, i;
	unsigned long channels;
	struct list_head *dev_list = NULL;
	struct aw_device *local_dev = NULL;
	ssize_t len = 0;
	int32_t cali_f0[AW_DEV_CH_MAX] = {0};

	guard(mutex)(&aw882xx_dev_lock);
	ret = aw882xx_dev_get_list_head(&dev_list);
	if (ret) {
		aw_pr_err("get dev list failed");
		return ret;
	}

	local_dev = list_first_entry(dev_list, struct aw_device, list_node);

	ret = aw_cali_svc_cali_cmd(local_dev, AW_CALI_CMD_F0, false, CALI_OPS_NOISE);
	if (ret < 0)
		return ret;

	ret = aw_cali_svc_get_devs_cali_f0(local_dev, cali_f0, AW_DEV_CH_MAX);
	if (ret <= 0) {
		aw_dev_err(local_dev->dev, "get f0 failed ");
		len += snprintf(buf+len, PAGE_SIZE-len, "get f0 failed\n");
	} else {
		channels = ret;
		for_each_set_bit(i, &channels, AW_DEV_CH_MAX)
			len += snprintf(buf+len, PAGE_SIZE-len, "%s:%d ", ch_name[i], cali_f0[i]);
		len += snprintf(buf+len, PAGE_SIZE-len, "\n");
	}

	return len;
}

static ssize_t aw_cali_class_cali_f0_store(const struct class *class,
				const struct class_attribute *attr, const char *buf, size_t len)
{
	int ret;
	struct list_head *dev_list = NULL;
	struct aw_device *local_dev = NULL;

	guard(mutex)(&aw882xx_dev_lock);
	ret = aw882xx_dev_get_list_head(&dev_list);
	if (ret) {
		aw_pr_err("get dev list failed");
		return ret;
	}

	local_dev = list_first_entry(dev_list, struct aw_device, list_node);

	ret = aw_cali_svc_cali_cmd(local_dev, AW_CALI_CMD_F0, false, CALI_OPS_NOISE);
	if (ret < 0)
		return ret;
	return len;
}

static ssize_t aw_cali_class_f0_show(const struct class *class, const struct class_attribute *attr, char *buf)
{
	int ret, i;
	unsigned long channels;
	struct list_head *dev_list = NULL;
	struct aw_device *local_dev = NULL;
	ssize_t len = 0;
	int32_t cali_f0[AW_DEV_CH_MAX] = {0};

	guard(mutex)(&aw882xx_dev_lock);
	ret = aw882xx_dev_get_list_head(&dev_list);
	if (ret) {
		aw_pr_err("get dev list failed");
		return ret;
	}

	local_dev = list_first_entry(dev_list, struct aw_device, list_node);

	ret = aw_cali_svc_get_devs_cali_f0(local_dev, cali_f0, AW_DEV_CH_MAX);
	if (ret <= 0) {
		aw_dev_err(local_dev->dev, "get re failed");
	} else {
		channels = ret;
		for_each_set_bit(i, &channels, AW_DEV_CH_MAX)
			len += snprintf(buf+len, PAGE_SIZE-len, "%s:%d", ch_name[i], cali_f0[i]);
		len += snprintf(buf+len, PAGE_SIZE-len, "\n");
	}

	return len;
}

static ssize_t aw_cali_class_re_show(const struct class *class, const struct class_attribute *attr, char *buf)
{
	int ret, i;
	unsigned long channels;
	struct list_head *dev_list = NULL;
	struct aw_device *local_dev = NULL;
	ssize_t len = 0;
	int32_t cali_re[AW_DEV_CH_MAX] = {0};

	guard(mutex)(&aw882xx_dev_lock);
	ret = aw882xx_dev_get_list_head(&dev_list);
	if (ret) {
		aw_pr_err("get dev list failed");
		return ret;
	}

	local_dev = list_first_entry(dev_list, struct aw_device, list_node);

	ret = aw_cali_svc_get_devs_cali_re(local_dev, cali_re, AW_DEV_CH_MAX);
	if (ret <= 0) {
		aw_dev_err(local_dev->dev, "get re failed");
	} else {
		channels = ret;
		for_each_set_bit(i, &channels, AW_DEV_CH_MAX)
			len += snprintf(buf+len, PAGE_SIZE-len, "%s:%d mOhms", ch_name[i], cali_re[i]);
		len += snprintf(buf+len, PAGE_SIZE-len, "\n");
	}

	return len;
}

static ssize_t aw_class_re_range_show(const struct class *class, const struct class_attribute *attr, char *buf)
{
	int ret, i;
	unsigned long channels;
	ssize_t len = 0;
	struct list_head *dev_list = NULL;
	struct aw_device *local_dev = NULL;
	uint32_t re_value[AW_DEV_RE_RANGE] = { 0 };

	aw_pr_info("enter");

	guard(mutex)(&aw882xx_dev_lock);
	ret = aw882xx_dev_get_list_head(&dev_list);
	if (ret < 0) {
		aw_pr_err("get dev list failed");
		return ret;
	}

	local_dev = list_first_entry(dev_list, struct aw_device, list_node);
	ret = aw_cali_svc_get_devs_re_range(local_dev, re_value, AW_DEV_CH_MAX);
	if (ret <= 0) {
		aw_dev_err(local_dev->dev, "get re range failed");
		return -EINVAL;
	}

	channels = ret;
	for_each_set_bit(i, &channels, AW_DEV_CH_MAX) {
		len += snprintf(buf+len, PAGE_SIZE-len, "%s:re_min:%d mOhms re_max:%d mOhms ",
			ch_name[i], re_value[RE_MIN_FLAG + i * RE_RANGE_NUM],
			re_value[RE_MAX_FLAG + i * RE_RANGE_NUM]);
	}
	len += snprintf(buf+len, PAGE_SIZE-len, "\n");

	return len;
}

static struct class_attribute class_attr_cali_time =
		__ATTR(cali_time, 0644,
		aw_cali_class_time_show, aw_cali_class_time_store);

static struct class_attribute class_attr_re25_calib =
		__ATTR(re25_calib, 0644,
		aw_cali_class_cali_re_show, aw_cali_class_cali_re_store);

static struct class_attribute class_attr_f0_calib =
		__ATTR(f0_calib, 0644,
		aw_cali_class_cali_f0_show, aw_cali_class_cali_f0_store);

static struct class_attribute class_attr_re_show =
		__ATTR(re_show, 0444,
		aw_cali_class_re_show, NULL);

static struct class_attribute class_attr_f0_show =
		__ATTR(f0_show, 0444,
		aw_cali_class_f0_show, NULL);

static struct class_attribute class_att_re_range =
		__ATTR(re_range, 0444,
		aw_class_re_range_show, NULL);

static struct attribute *aw_cali_class_attrs[] = {
	&class_attr_re25_calib.attr,
	&class_attr_f0_calib.attr,
	&class_attr_cali_time.attr,
	&class_attr_re_show.attr,
	&class_attr_f0_show.attr,
	&class_att_re_range.attr,
	NULL,
};
ATTRIBUTE_GROUPS(aw_cali_class);

static const struct class aw_cali_class = {
	.name = "smartpa",
	.class_groups = aw_cali_class_groups,
};

static bool aw_cali_class_get(struct aw_device *aw_dev)
{
	int ret;

	guard(mutex)(&g_cali_lock);
	if (!g_class_users) {
		ret = class_register(&aw_cali_class);
		if (ret) {
			aw_dev_err(aw_dev->dev, "cannot register smartpa class: %d", ret);
			return false;
		}
	}
	g_class_users++;
	return true;
}

static void aw_cali_class_put(void)
{
	guard(mutex)(&g_cali_lock);
	if (!--g_class_users)
		class_unregister(&aw_cali_class);
}
/*****************************class node******************************************************/

/*****************************misc node******************************************************/
static int aw_cali_misc_open(struct inode *inode, struct file *file)
{
	int ret;
	struct list_head *dev_list = NULL;
	struct list_head *pos = NULL;
	struct aw_device *local_dev = NULL;

	guard(mutex)(&aw882xx_dev_lock);
	ret = aw882xx_dev_get_list_head(&dev_list);
	if (ret) {
		aw_pr_err("get dev list failed");
		file->private_data = NULL;
		return -EINVAL;
	}

	/* find select dev */
	list_for_each(pos, dev_list) {
		local_dev = container_of(pos, struct aw_device, list_node);
		if (local_dev->channel == g_dev_select)
			break;

	}

	if (local_dev == NULL) {
		aw_pr_err("can't find dev num %d", g_dev_select);
		return -EINVAL;
	}

	/* cannot find sel dev, use list first dev */
	if (local_dev->channel != g_dev_select) {
		local_dev = list_first_entry(dev_list, struct aw_device, list_node);
		aw_dev_dbg(local_dev->dev, "can not find dev num %d, use default", g_dev_select);
	}

	refcount_inc(&local_dev->refs);
	file->private_data = local_dev;

	aw_dev_dbg(local_dev->dev, "misc open success");
	return 0;
}

static int aw_cali_misc_release(struct inode *inode, struct file *file)
{
	struct aw_device *aw_dev = file->private_data;

	{
		guard(mutex)(&aw882xx_dev_lock);
		if (aw_dev->cali_desc.manual_owner == file)
			aw_cali_set_manual(aw_dev, file, false);
		file->private_data = NULL;
	}
	aw882xx_dev_put(aw_dev);

	aw_pr_dbg("misc release success");
	return 0;
}

static int aw_cali_misc_dispatch(struct file *file, struct aw_device *aw_dev,
				 unsigned int cmd, const aw_ioctl_msg_t *msg,
				 void *data, size_t len)
{
	struct list_head *devices;
	int32_t *values = data;
	int ret;

	lockdep_assert_held(&aw882xx_dev_lock);
	ret = aw882xx_dev_get_list_head(&devices);
	if (ret)
		return ret;
	if (aw_cali_target_busy(devices, aw_dev, file))
		return -EBUSY;
	if (msg->type == AW_IOCTL_MSG_RD_DSP)
		return aw882xx_dsp_read_dsp_msg(aw_dev, msg->opcode_id, data, len);
	if (msg->type == AW_IOCTL_MSG_WR_DSP) {
		unsigned int op;

		switch (msg->opcode_id) {
		case AW_MSG_ID_ENABLE_CALI:
			op = CALI_OPS_DISABLE;
			break;
		case AW_MSG_ID_ENABLE_HMUTE:
			op = CALI_OPS_HMUTE;
			break;
		case AW_MSG_ID_NOISE_L:
			op = aw_dev->channel & 1 ? CALI_OPS_PEER_NOISE : CALI_OPS_NOISE;
			break;
		case AW_MSG_ID_NOISE_R:
			op = aw_dev->channel & 1 ? CALI_OPS_NOISE : CALI_OPS_PEER_NOISE;
			break;
		default:
			return aw882xx_dsp_write_dsp_msg(aw_dev, msg->opcode_id, data, len);
		}
		if (len != sizeof(*values))
			return -EINVAL;
		return aw_cali_manual_write(aw_dev, file, op, *values);
	}

	switch (cmd) {
	case AW_IOCTL_ENABLE_CALI:
		return aw_cali_set_manual(aw_dev, file, *(int8_t *)data);
	case AW_IOCTL_SET_CALI_CFG:
		return aw882xx_dsp_write_cali_cfg(aw_dev, data, len);
	case AW_IOCTL_SET_NOISE:
		return aw_cali_manual_write(aw_dev, file, CALI_OPS_NOISE, *values);
	case AW_IOCTL_SET_VMAX:
		return aw882xx_dsp_write_vmax(aw_dev, data, len);
	case AW_IOCTL_SET_PARAM:
		return aw882xx_dsp_write_params(aw_dev, data, len);
	case AW_IOCTL_SET_CALI_RE:
		return aw_cali_store_cali_re(aw_dev, *values);
	case AW_IOCTL_SET_DSP_HMUTE:
		return aw_cali_manual_write(aw_dev, file, CALI_OPS_HMUTE, *values);
	case AW_IOCTL_SET_CALI_CFG_FLAG:
		return aw_cali_manual_write(aw_dev, file, CALI_OPS_DISABLE, *values);
	case AW_IOCTL_GET_CALI_CFG:
		return aw882xx_dsp_read_cali_cfg(aw_dev, data, len);
	case AW_IOCTL_GET_CALI_DATA:
		return aw882xx_dsp_read_cali_data(aw_dev, data, len);
	case AW_IOCTL_GET_F0:
		return aw882xx_dsp_read_f0(aw_dev, values);
	case AW_IOCTL_GET_CALI_RE:
		return aw882xx_dsp_read_cali_re(aw_dev, values);
	case AW_IOCTL_GET_VMAX:
		return aw882xx_dsp_read_vmax(aw_dev, data, len);
	case AW_IOCTL_GET_F0_Q:
		return aw882xx_dsp_read_f0_q(aw_dev, &values[0], &values[1]);
	case AW_IOCTL_GET_RE_RANGE:
		return aw_cali_svc_get_dev_re_range(aw_dev, data);
	default:
		return -EINVAL;
	}
}

/* Decode both the command envelope and its optional indirect buffer before
 * locking the list. An embedded ioctl is a command, not another envelope.
 */
static int aw_cali_misc_transfer(struct file *file, struct aw_device *target,
				 unsigned int cmd, void __user *user)
{
	aw_ioctl_msg_t msg = { .type = AW_IOCTL_MSG_IOCTL };
	struct ptr_params_data params;
	bool read = false;
	size_t len;
	void *data;
	int ret;

	if (cmd == AW_IOCTL_MSG) {
		if (copy_from_user(&msg, user, sizeof(msg)))
			return -EFAULT;
		if (msg.version != AW_IOCTL_MSG_VERSION)
			return -EINVAL;
		user = (void __user *)msg.data_buf;
		if (msg.type == AW_IOCTL_MSG_IOCTL)
			cmd = msg.opcode_id;
		else if (msg.type != AW_IOCTL_MSG_RD_DSP && msg.type != AW_IOCTL_MSG_WR_DSP)
			return -EINVAL;
	}

	if (msg.type != AW_IOCTL_MSG_IOCTL) {
		if (msg.data_len <= 0)
			return -EINVAL;
		len = msg.data_len;
		read = msg.type == AW_IOCTL_MSG_RD_DSP;
	} else if (cmd == AW_IOCTL_SET_PTR_PARAM_NUM) {
		if (copy_from_user(&params, user, sizeof(params)))
			return -EFAULT;
		if (params.len <= 0)
			return -EINVAL;
		len = params.len;
		user = (void __user *)params.data;
		cmd = AW_IOCTL_SET_PARAM;
	} else {
		len = _IOC_SIZE(cmd);
		switch (cmd) {
		case AW_IOCTL_GET_CALI_CFG:
		case AW_IOCTL_GET_CALI_DATA:
		case AW_IOCTL_GET_F0:
		case AW_IOCTL_GET_CALI_RE:
		case AW_IOCTL_GET_VMAX:
		case AW_IOCTL_GET_F0_Q:
		case AW_IOCTL_GET_RE_RANGE:
			read = true;
			break;
		case AW_IOCTL_ENABLE_CALI:
		case AW_IOCTL_SET_CALI_CFG:
		case AW_IOCTL_SET_NOISE:
		case AW_IOCTL_SET_VMAX:
		case AW_IOCTL_SET_PARAM:
		case AW_IOCTL_SET_CALI_RE:
		case AW_IOCTL_SET_DSP_HMUTE:
		case AW_IOCTL_SET_CALI_CFG_FLAG:
			break;
		default:
			return -EINVAL;
		}
	}

	if (len > KMALLOC_MAX_SIZE)
		return -E2BIG;
	if (read) {
		data = kzalloc(len, GFP_KERNEL);
		if (!data)
			return -ENOMEM;
	} else {
		data = memdup_user(user, len);
		if (IS_ERR(data))
			return PTR_ERR(data);
	}

	{
		guard(mutex)(&aw882xx_dev_lock);
		if (list_empty(&target->list_node) || file->private_data != target)
			ret = -ENODEV;
		else
			ret = aw_cali_misc_dispatch(file, target, cmd, &msg, data, len);
	}

	if (!ret && read && copy_to_user(user, data, len))
		ret = -EFAULT;
	kfree(data);
	return ret;
}

/* A concurrent dev_sel can drop the file's reference while input faults in. */
static struct aw_device *aw_cali_misc_get_target(struct file *file)
{
	struct aw_device *target;

	guard(mutex)(&aw882xx_dev_lock);
	target = file->private_data;
	if (list_empty(&target->list_node))
		return NULL;
	refcount_inc(&target->refs);
	return target;
}

static long aw_cali_misc_unlocked_ioctl(struct file *file,
					unsigned int cmd, unsigned long arg)
{
	struct aw_device *target;
	int ret;

	if (_IOC_TYPE(cmd) != AW_IOCTL_MAGIC)
		return -EINVAL;

	target = aw_cali_misc_get_target(file);
	if (!target)
		return -ENODEV;
	ret = aw_cali_misc_transfer(file, target, cmd, (void __user *)arg);
	aw882xx_dev_put(target);
	return ret;
}

#ifdef CONFIG_COMPAT
static long aw_cali_misc_compat_ioctl(struct file *file,
	unsigned int cmd, unsigned long arg)
{
	return aw_cali_misc_unlocked_ioctl(file, cmd, arg);
}
#endif

static ssize_t aw_cali_misc_snapshot(struct file *filp, char *local_buf,
				    size_t capacity, size_t size, loff_t *pos)
{
	int ret, i;
	unsigned long channels;
	int len = 0;
	struct aw_device *aw_dev;
	unsigned int dev_num;
	int32_t temp_data[AW_DEV_CH_MAX << 1] = {0};
	int32_t temp_data1[AW_DEV_CH_MAX << 1] = {0};
	uint32_t re_value[AW_DEV_RE_RANGE] = { 0 };

	guard(mutex)(&aw882xx_dev_lock);
	aw_dev = filp->private_data;
	if (list_empty(&aw_dev->list_node))
		return -ENODEV;

	aw_dev_info(aw_dev->dev, "enter");

	if (*pos) {
		*pos = 0;
		return 0;
	}

	switch (g_msic_wr_flag) {
	case CALI_STR_SHOW_RE: {
		ret = aw_cali_svc_get_devs_cali_re(aw_dev, temp_data, AW_DEV_CH_MAX);
		if (ret <= 0) {
			aw_dev_err(aw_dev->dev, "get cali_re failed");
			return ret;
		}
		channels = ret;
		for_each_set_bit(i, &channels, AW_DEV_CH_MAX)
			len += scnprintf(local_buf+len, capacity-len,
						"%s:%d mOhms ", ch_name[i], temp_data[i]);

		len += scnprintf(local_buf+len, capacity-len, "\n");

	} break;
	case CALI_STR_SHOW_CALI_F0: {
		ret = aw_cali_svc_get_devs_cali_f0(aw_dev, temp_data, AW_DEV_CH_MAX);
		if (ret <= 0) {
			aw_dev_err(aw_dev->dev, "get cali f0 failed");
			return ret;
		}
		channels = ret;
		for_each_set_bit(i, &channels, AW_DEV_CH_MAX)
			len += scnprintf(local_buf+len, capacity-len,
						"%s:%d ", ch_name[i], temp_data[i]);

		len += scnprintf(local_buf+len, capacity-len, "\n");

	} break;
	case CALI_STR_SHOW_R0: {
		ret = aw_cali_svc_get_devs_r0(aw_dev, temp_data, AW_DEV_CH_MAX);
		if (ret <= 0) {
			aw_dev_err(aw_dev->dev, "get r0 failed");
			return ret;
		}
		channels = ret;
		for_each_set_bit(i, &channels, AW_DEV_CH_MAX)
			len += scnprintf(local_buf+len, capacity-len,
						"%s:%d mOhms ", ch_name[i], temp_data[i]);
		len += scnprintf(local_buf+len, capacity-len, "\n");

	} break;
	case CALI_STR_SHOW_TE: {
		ret = aw_cali_svc_get_devs_te(aw_dev, temp_data, AW_DEV_CH_MAX);
		if (ret <= 0) {
			aw_dev_err(aw_dev->dev, "get te failed");
			return ret;
		}
		channels = ret;
		for_each_set_bit(i, &channels, AW_DEV_CH_MAX)
			len += scnprintf(local_buf+len, capacity-len,
						"%s:%d ", ch_name[i], temp_data[i]);
		len += scnprintf(local_buf+len, capacity-len, "\n");

	} break;
	case CALI_STR_SHOW_ST: {
		ret = aw_cali_svc_get_devs_st(aw_dev, temp_data, AW_DEV_CH_MAX);
		if (ret <= 0) {
			aw_dev_err(aw_dev->dev, "get spkr status failed");
			return ret;
		}
		channels = ret;
		for_each_set_bit(i, &channels, AW_DEV_CH_MAX) {
			len += scnprintf(local_buf+len, capacity-len,
						"%s:R0 %d mOhms Te %d ",
					ch_name[i], temp_data[i << 1], temp_data[(i << 1) + 1]);
		}
		len += scnprintf(local_buf+len, capacity-len, "\n");

	} break;
	case CALI_STR_SHOW_F0: {
		ret = aw_cali_svc_get_devs_f0(aw_dev, temp_data, AW_DEV_CH_MAX);
		if (ret <= 0) {
			aw_dev_err(aw_dev->dev, "get f0 failed");
			return ret;
		}
		channels = ret;
		for_each_set_bit(i, &channels, AW_DEV_CH_MAX)
			len += scnprintf(local_buf+len, capacity-len,
						"%s:%d ", ch_name[i], temp_data[i]);

		len += scnprintf(local_buf+len, capacity - len, "\n");

	} break;
	case CALI_STR_VER: {
		if (aw_dev->ops.aw_get_version) {
			len = aw_dev->ops.aw_get_version(local_buf, capacity);
			if (len < 0 || len >= capacity) {
				aw_dev_err(aw_dev->dev, "get version failed");
				return -EINVAL;
			}
			len += scnprintf(local_buf+len, capacity - len, "\n");
		} else {
			aw_dev_err(aw_dev->dev, "get version is NULL");
			return -EINVAL;
		}
	} break;
	case CALI_STR_DEV_NUM: {
		if (aw_dev->ops.aw_get_dev_num) {
			dev_num = aw_dev->ops.aw_get_dev_num();
			len += scnprintf(local_buf + len, capacity - len, "dev_num:%d\n", dev_num);
		} else {
			aw_dev_err(aw_dev->dev, "get dev num is NULL");
			return -EINVAL;
		}
		break;
	}
	case CALI_STR_SHOW_F0_Q: {
		ret = aw_cali_svc_get_devs_cali_f0_q(aw_dev,
				temp_data, temp_data1, AW_DEV_CH_MAX);
		if (ret <= 0) {
			aw_dev_err(aw_dev->dev, "get q f0 failed");
			return ret;
		}
		channels = ret;
		for_each_set_bit(i, &channels, AW_DEV_CH_MAX)
			len += scnprintf(local_buf + len, capacity-len,
					"%s:f0:%d q:%d", ch_name[i], temp_data[i], temp_data1[i]);

		len += scnprintf(local_buf+len, capacity - len, "\n");

	} break;
	case CALI_STR_SHOW_RE_RANGE: {
		ret = aw_cali_svc_get_devs_re_range(aw_dev, re_value, AW_DEV_CH_MAX);
		if (ret <= 0) {
			aw_dev_err(aw_dev->dev, "get re range failed");
			return -EINVAL;
		}
		channels = ret;
		for_each_set_bit(i, &channels, AW_DEV_CH_MAX)
			len += scnprintf(local_buf + len, capacity - len,
				"%s:re_min:%d re_max:%d ",
				ch_name[i], re_value[RE_MIN_FLAG + i * RE_RANGE_NUM],
				re_value[RE_MAX_FLAG + i * RE_RANGE_NUM]);

		len += scnprintf(local_buf + len, capacity - len, "\n");

	} break;
	default: {
		if (g_msic_wr_flag == CALI_STR_NONE) {
			aw_dev_info(aw_dev->dev, "please write cmd first");
			return -EINVAL;
		}
		aw_dev_err(aw_dev->dev, "unsupported flag [%d]", g_msic_wr_flag);
		g_msic_wr_flag = CALI_STR_NONE;
		return -EINVAL;

	} break;
	}

	if (len > size)
		return -ENOSPC;

	g_msic_wr_flag = CALI_STR_NONE;
	return len;
}

static ssize_t aw_cali_misc_read(struct file *filp, char __user *buf, size_t size, loff_t *pos)
{
	char report[AW_DEV_CH_MAX * 64] = { 0 };
	ssize_t len;

	if (!size)
		return 0;
	len = aw_cali_misc_snapshot(filp, report, sizeof(report), size, pos);
	if (len <= 0)
		return len;
	if (copy_to_user(buf, report, len))
		return -EFAULT;
	*pos += len;
	return len;
}

static int aw_cali_misc_switch_dev(struct file *filp, struct aw_device *aw_dev, char *cmd_buf)
{
	int ret;
	int i;
	char dev_select[50] = { 0 };
	struct list_head *dev_list = NULL;
	struct list_head *pos = NULL;
	struct aw_device *local_dev = NULL;

	/* get sel dev str */
	ret = sscanf(cmd_buf, "dev_sel:%49s", dev_select);
	if (ret <= 0)
		return -EINVAL;

	for (i = 0; i < AW_DEV_CH_MAX; i++) {
		if (strnstr(dev_select,	ch_name[i], strlen(ch_name[i])))
			break;
	}

	if (i == AW_DEV_CH_MAX) {
		aw_dev_err(aw_dev->dev, "unsupport dev [%s]", dev_select);
		return -EINVAL;
	}

	/* get dev list */
	ret = aw882xx_dev_get_list_head(&dev_list);
	if (ret) {
		aw_dev_err(aw_dev->dev, "get dev list failed ");
		return ret;
	}

	/* find sel dev */
	list_for_each(pos, dev_list) {
		local_dev = container_of(pos, struct aw_device, list_node);
		if (local_dev->channel == i) {
			if (local_dev != aw_dev && aw_dev->cali_desc.manual_owner == filp)
				return -EBUSY;
			refcount_inc(&local_dev->refs);
			filp->private_data = local_dev;
			aw882xx_dev_put(aw_dev);
			g_dev_select = i;
			aw_dev_info(local_dev->dev, "switch dev to [%s]", ch_name[i]);
			return 0;
		}
	}
	aw_dev_err(aw_dev->dev, " unsupport [%s]", dev_select);
	return -EINVAL;
}

static ssize_t aw_cali_misc_command(struct file *filp, struct aw_device *aw_dev,
				    char *kernel_buf, size_t size)
{
	int ret;

	guard(mutex)(&aw882xx_dev_lock);
	if (list_empty(&aw_dev->list_node) || filp->private_data != aw_dev)
		return -ENODEV;

	ret = aw_cali_svc_get_cmd_form_str(aw_dev, kernel_buf);
	if (ret < 0)
		return -EINVAL;

	switch (ret) {
	case CALI_STR_CALI_RE_F0: {
		ret = aw_cali_svc_cali_cmd(aw_dev, AW_CALI_CMD_RE_F0,
					is_single_cali, CALI_OPS_HMUTE|CALI_OPS_NOISE);
	} break;
	case CALI_STR_CALI_RE: {
		ret = aw_cali_svc_cali_cmd(aw_dev, AW_CALI_CMD_RE,
					is_single_cali, CALI_OPS_HMUTE);
	} break;
	case CALI_STR_CALI_F0: {
		ret = aw_cali_svc_cali_cmd(aw_dev, AW_CALI_CMD_F0,
					is_single_cali, CALI_OPS_HMUTE|CALI_OPS_NOISE);
	} break;
	case CALI_STR_SET_RE: {
		if (size <= strlen(cali_str[CALI_STR_SET_RE]) + 1)
			return -EINVAL;
		ret = aw_cali_svc_set_devs_re_str(aw_dev,
				kernel_buf + strlen(cali_str[CALI_STR_SET_RE]) + 1);
	} break;
	case CALI_STR_DEV_SEL: {
		ret = aw_cali_misc_switch_dev(filp, aw_dev, kernel_buf);
	} break;
	case CALI_STR_CALI_F0_Q: {
		ret = aw_cali_svc_cali_cmd(aw_dev, AW_CALI_CMD_F0_Q,
					is_single_cali, CALI_OPS_HMUTE|CALI_OPS_NOISE);
	} break;
	case CALI_STR_SHOW_RE:			/*show cali_re*/
	case CALI_STR_SHOW_R0:			/*show real r0*/
	case CALI_STR_SHOW_CALI_F0:		/*GET DEV CALI_F0*/
	case CALI_STR_SHOW_F0:			/*SHOW REAL F0*/
	case CALI_STR_SHOW_TE:
	case CALI_STR_SHOW_ST:
	case CALI_STR_VER:
	case CALI_STR_DEV_NUM:
	case CALI_STR_SHOW_F0_Q:
	case CALI_STR_SHOW_RE_RANGE:{
		g_msic_wr_flag = ret;
		ret = 0;
	} break;
	default: {
		aw_dev_err(aw_dev->dev, "unsupported [%s]! ", kernel_buf);
		ret = -EINVAL;
	} break;
	};

	if (ret < 0)
		return ret;
	return size;
}

static ssize_t aw_cali_misc_write(struct file *filp, const char __user *buf,
				  size_t size, loff_t *pos)
{
	struct aw_device *target;
	ssize_t ret;
	char *command;

	target = aw_cali_misc_get_target(filp);
	if (!target)
		return -ENODEV;
	command = memdup_user_nul(buf, size);
	if (IS_ERR(command)) {
		ret = PTR_ERR(command);
	} else {
		ret = aw_cali_misc_command(filp, target, command, size);
		kfree(command);
	}
	aw882xx_dev_put(target);
	return ret;
}

static const struct file_operations aw_cali_misc_fops = {
	.owner = THIS_MODULE,
	.open = aw_cali_misc_open,
	.read = aw_cali_misc_read,
	.write = aw_cali_misc_write,
	.release = aw_cali_misc_release,
	.unlocked_ioctl = aw_cali_misc_unlocked_ioctl,
#ifdef CONFIG_COMPAT
	.compat_ioctl = aw_cali_misc_compat_ioctl,
#endif

};

static struct miscdevice misc_cali = {
	.name = "aw882xx_smartpa",
	.minor = MISC_DYNAMIC_MINOR,
	.fops  = &aw_cali_misc_fops,
};

static void aw_cali_misc_init(struct aw_device *aw_dev)
{
	int ret;

	mutex_lock(&g_cali_lock);
	/* All channels share one optional calibration interface. */
	g_cali_users++;
	if (g_misc_dev == NULL) {
		ret = misc_register(&misc_cali);
		if (ret)
			aw_dev_err(aw_dev->dev, "misc register fail: %d\n", ret);
		else
			g_misc_dev = &misc_cali;
	}
	mutex_unlock(&g_cali_lock);
}

static void aw_cali_misc_deinit(void)
{
	mutex_lock(&g_cali_lock);
	if (--g_cali_users == 0 && g_misc_dev) {
		misc_deregister(g_misc_dev);
		g_misc_dev = NULL;
	}
	mutex_unlock(&g_cali_lock);
}

/*****************************misc node******************************************************/
static void aw_cali_parse_dt(struct aw_device *aw_dev)
{
	int ret = -1;
	struct device_node *np = aw_dev->dev->of_node;
	const char *cali_mode_str = NULL;
	uint32_t cali_check = CALI_CHECK_DISABLE;
	struct aw_cali_desc *desc = &aw_dev->cali_desc;

	ret = of_property_read_u32(np, "aw-cali-check", &cali_check);
	if (ret < 0) {
		aw_dev_info(aw_dev->dev, "cali-check get failed ,default turn off");
		cali_check = CALI_CHECK_DISABLE;
	}

	desc->cali_check_st = cali_check;
	aw_dev_info(aw_dev->dev, "cali check :%s",
			(desc->cali_check_st) ? "enable" : "disable");

	ret = of_property_read_string(np, "aw-cali-mode", &cali_mode_str);
	if (ret < 0) {
		desc->mode = AW_CALI_MODE_ALL;
		aw_dev_info(aw_dev->dev, "cali function in use");
		return;
	}

	if (!strcmp(cali_mode_str, "none"))
		desc->mode = AW_CALI_MODE_NONE;
	else
		desc->mode = AW_CALI_MODE_ALL;

	aw_dev_info(aw_dev->dev, "cali mode is %d", desc->mode);
}

static int aw_cali_parse_re_dt(struct aw_device *aw_dev)
{
	int ret;

	ret = of_property_read_u32(aw_dev->dev->of_node, "aw-re-min", &aw_dev->re_min);
	if (ret < 0) {
		aw_dev->re_min = AW_CALI_RE_DEFAULT_MIN;
		aw_dev_info(aw_dev->dev, "read aw-re-min failed, use default");
	}

	ret = of_property_read_u32(aw_dev->dev->of_node, "aw-re-max", &aw_dev->re_max);
	if (ret < 0) {
		aw_dev->re_max = AW_CALI_RE_DEFAULT_MAX;
		aw_dev_info(aw_dev->dev, "read aw-re-max failed, use default");
	}

	if (aw_dev->re_min >= aw_dev->re_max) {
		aw_dev_err(aw_dev->dev, "re max must be greater than re min");
		return -EINVAL;
	}

	aw_dev_info(aw_dev->dev, "re min: %d, re max: %d",
					aw_dev->re_min, aw_dev->re_max);
	return 0;
}

int aw882xx_cali_init(struct aw_cali_desc *cali_desc)
{
	int ret;

	struct aw_device *aw_dev =
		container_of(cali_desc, struct aw_device, cali_desc);

	cali_desc->cali_f0 = 0;
	cali_desc->cali_re = 0;
	cali_desc->cali_q = 0;
	cali_desc->status = 0;
	cali_desc->manual_owner = NULL;
	INIT_DELAYED_WORK(&cali_desc->restore_work, aw_cali_restore_work);

	aw_cali_parse_dt(aw_dev);
	ret = aw_cali_parse_re_dt(aw_dev);
	if (ret)
		return ret;

	if (cali_desc->mode == AW_CALI_MODE_ALL) {
		aw_cali_attr_init(aw_dev);
		aw_dev->cali_class_registered = aw_cali_class_get(aw_dev);
	} else {
		aw_dev_info(aw_dev->dev, "cali mode is %d", cali_desc->mode);
	}

	aw_cali_misc_init(aw_dev);
	cali_desc->cali_result = CALI_RESULT_NONE;

	return 0;
}

void aw882xx_cali_deinit(struct aw_cali_desc *cali_desc)
{
	struct aw_device *aw_dev =
		container_of(cali_desc, struct aw_device, cali_desc);

	cancel_delayed_work_sync(&cali_desc->restore_work);
	if (cali_desc->mode == AW_CALI_MODE_ALL) {
		aw_cali_attr_deinit(aw_dev);
		if (aw_dev->cali_class_registered)
			aw_cali_class_put();
	}

	aw_cali_misc_deinit();
}

