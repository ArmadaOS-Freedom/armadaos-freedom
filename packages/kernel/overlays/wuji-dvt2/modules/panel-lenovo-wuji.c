// SPDX-License-Identifier: GPL-2.0-only
/* Lenovo TB324ZC, Tianma RM693A0 DVT2, single-link command mode. */
#include <linux/backlight.h>
#include <linux/delay.h>
#include <linux/device-id/of.h>
#include <linux/gpio/consumer.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/regulator/consumer.h>
#include <linux/version.h>

#include <drm/display/drm_dsc.h>
#include <drm/display/drm_dsc_helper.h>
#include <drm/drm_atomic_state_helper.h>
#include <drm/drm_bridge.h>
#include <drm/drm_mipi_dsi.h>
#include <drm/drm_modes.h>
#include <drm/drm_of.h>
#include <drm/drm_panel.h>
#include <drm/drm_probe_helper.h>
#include <video/mipi_display.h>

struct wuji_packet {
	u8 type;
	u8 delay_ms;
	u8 length;
	u8 data[3];
};

#include "wuji-dvt2.h"

struct wuji_mode {
	struct drm_display_mode mode;
	const struct wuji_packet *on;
	size_t on_count;
	const struct wuji_packet *timing_switch;
	size_t switch_count;
};

struct wuji {
	struct drm_bridge *panel_bridge;
	const struct wuji_mode *mode;
	struct drm_panel panel;
	struct backlight_device *backlight;
	struct mipi_dsi_device *dsi;
	struct drm_dsc_config dsc;
	struct gpio_desc *reset;
	struct regulator *vddio;
	struct regulator *vci;
	enum drm_panel_orientation orientation;
	struct mutex lock; /* Serializes backlight writes against power transitions. */
	bool ready;
};

struct wuji_mode_bridge {
	struct drm_bridge bridge;
	struct wuji *panel;
};

#define WUJI_MODE(hz, hfp, hs, hbp, vfp, preferred) {			\
	.mode = {							\
		.clock = (((1600 + (hfp) + (hs) + (hbp)) *	\
					   (2560 + (vfp) + 2 + 24) * (hz) + 500) / 1000), \
		.hdisplay = 1600,					\
		.hsync_start = 1600 + (hfp),				\
		.hsync_end = 1600 + (hfp) + (hs),				\
		.htotal = 1600 + (hfp) + (hs) + (hbp),			\
		.vdisplay = 2560,					\
		.vsync_start = 2560 + (vfp),				\
		.vsync_end = 2560 + (vfp) + 2,				\
		.vtotal = 2560 + (vfp) + 2 + 24,				\
		.type = DRM_MODE_TYPE_DRIVER | (preferred),		\
	},								\
	.on = wuji_on_##hz,						\
	.on_count = ARRAY_SIZE(wuji_on_##hz),				\
	.timing_switch = wuji_switch_##hz,				\
	.switch_count = ARRAY_SIZE(wuji_switch_##hz),			\
}

/*
 * The command-mode MSM host treats horizontal blanking as DSC transfer
 * overhead. Keep the vendor's vertical timing, and limit the 165 Hz link
 * to 1.475 Gbps per lane with 24 pixels of horizontal overhead. Using the
 * vendor's video-style porches would request 1.605 Gbps on this host,
 * above the stock 1.489 Gbps link clock.
 */
static const struct wuji_mode wuji_modes[] = {
	WUJI_MODE(120, 32, 16, 16,   40, DRM_MODE_TYPE_PREFERRED),
	WUJI_MODE(60,  32, 16, 16, 2664, 0),
	WUJI_MODE(144, 32, 16, 16,   56, 0),
	WUJI_MODE(165,  8,  8,  8,   56, 0),
};

static const struct wuji_mode *wuji_find_mode(const struct drm_display_mode *mode)
{
	unsigned int i;

	for (i = 0; i < ARRAY_SIZE(wuji_modes); i++)
		if (drm_mode_match(mode, &wuji_modes[i].mode,
				   DRM_MODE_MATCH_TIMINGS | DRM_MODE_MATCH_CLOCK |
				   DRM_MODE_MATCH_FLAGS))
			return &wuji_modes[i];
	return NULL;
}

static int wuji_bridge_attach(struct drm_bridge *bridge, struct drm_encoder *encoder,
			      enum drm_bridge_attach_flags flags)
{
	struct wuji_mode_bridge *route = container_of(bridge, struct wuji_mode_bridge, bridge);

	return drm_bridge_attach(encoder, route->panel->panel_bridge, bridge, flags);
}

static enum drm_mode_status wuji_bridge_mode_valid(struct drm_bridge *bridge,
						   const struct drm_display_info *info,
						   const struct drm_display_mode *mode)
{
	return wuji_find_mode(mode) ? MODE_OK : MODE_BAD;
}

static void wuji_bridge_mode_set(struct drm_bridge *bridge,
				 const struct drm_display_mode *mode,
				 const struct drm_display_mode *adjusted_mode)
{
	struct wuji_mode_bridge *route = container_of(bridge, struct wuji_mode_bridge, bridge);

	/* The terminal panel bridge performs the full disable and prepare. */
	WRITE_ONCE(route->panel->mode, wuji_find_mode(mode));
}

static void wuji_bridge_destroy(struct drm_bridge *bridge)
{
	of_node_put(bridge->of_node);
}

static const struct drm_bridge_funcs wuji_mode_bridge_funcs = {
	.destroy = wuji_bridge_destroy,
	.attach = wuji_bridge_attach,
#if LINUX_VERSION_CODE >= KERNEL_VERSION(7, 4, 0)
	.atomic_create_state = drm_atomic_helper_bridge_create_state,
	.atomic_duplicate_state = drm_atomic_helper_bridge_duplicate_state,
	.atomic_destroy_state = drm_atomic_helper_bridge_destroy_state,
#endif
	.mode_valid = wuji_bridge_mode_valid,
	.mode_set = wuji_bridge_mode_set,
};

static int wuji_send(struct mipi_dsi_device *dsi, const struct wuji_packet *seq,
		     size_t count, bool lp)
{
	static const u8 dark[] = { MIPI_DCS_SET_DISPLAY_BRIGHTNESS, 0, 0 };
	struct mipi_dsi_msg msg = {
		.channel = dsi->channel,
		.flags = lp ? MIPI_DSI_MSG_USE_LPM : 0,
	};
	size_t i;

	if (!dsi->host->ops || !dsi->host->ops->transfer)
		return -EOPNOTSUPP;

	for (i = 0; i < count; i++) {
		const struct wuji_packet *cmd = &seq[i];
		ssize_t ret;

		/* Leave the panel dark until the DRM backlight is enabled. */
		if (lp && i == count - 3 && cmd->data[0] == MIPI_DCS_SET_DISPLAY_BRIGHTNESS)
			msg.tx_buf = dark;
		else
			msg.tx_buf = cmd->data;

		/* Preserve DCS long writes even for two-byte vendor commands. */
		msg.type = cmd->type;
		msg.tx_len = cmd->length;
		ret = dsi->host->ops->transfer(dsi->host, &msg);
		if (ret < cmd->length) {
			dev_err(&dsi->dev, "DSI packet %zu failed: %zd\n", i, ret);
			return ret < 0 ? ret : -EIO;
		}
		if (cmd->delay_ms)
			msleep(cmd->delay_ms);
	}
	return 0;
}

static int wuji_brightness(struct backlight_device *bl)
{
	struct wuji *ctx = bl_get_data(bl);
	int ret = 0;

	mutex_lock(&ctx->lock);
	if (ctx->ready)
		ret = mipi_dsi_dcs_set_display_brightness_large(ctx->dsi,
							    backlight_get_brightness(bl));
	mutex_unlock(&ctx->lock);
	return ret;
}

static const struct backlight_ops wuji_backlight_ops = {
	.update_status = wuji_brightness,
};

static int wuji_enable(struct drm_panel *panel)
{
	struct wuji *ctx = container_of(panel, struct wuji, panel);

	return backlight_enable(ctx->backlight);
}

static int wuji_disable(struct drm_panel *panel)
{
	struct wuji *ctx = container_of(panel, struct wuji, panel);
	int ret;

	ret = backlight_disable(ctx->backlight);
	if (ret)
		dev_warn(panel->dev, "Failed to blank panel: %d\n", ret);
	return 0;
}

static int wuji_prepare(struct drm_panel *panel)
{
	struct wuji *ctx = container_of(panel, struct wuji, panel);
	const struct wuji_mode *mode = READ_ONCE(ctx->mode);
	struct drm_dsc_picture_parameter_set pps;
	struct mipi_dsi_device *dsi = ctx->dsi;
	int ret;

	if (!mode)
		return -EINVAL;
	if (ctx->dsc.pic_width != 1600 || ctx->dsc.pic_height != 2560 ||
	    !ctx->dsc.slice_chunk_size)
		return -EINVAL;

	mutex_lock(&ctx->lock);
	ret = regulator_enable(ctx->vddio);
	if (ret)
		goto unlock;
	ret = regulator_enable(ctx->vci);
	if (ret)
		goto disable_io;

	/* The active-low reset line goes high, low, then high. */
	ret = gpiod_direction_output(ctx->reset, 0);
	if (ret)
		goto disable_vci;
	msleep(10);
	gpiod_set_value_cansleep(ctx->reset, 1);
	msleep(10);
	gpiod_set_value_cansleep(ctx->reset, 0);
	msleep(100);

	ret = wuji_send(dsi, mode->on, mode->on_count, true);
	if (ret)
		goto reset;
	drm_dsc_pps_payload_pack(&pps, &ctx->dsc);
	dsi->mode_flags |= MIPI_DSI_MODE_LPM;
	ret = mipi_dsi_picture_parameter_set(dsi, &pps);
	dsi->mode_flags &= ~MIPI_DSI_MODE_LPM;
	if (ret < 0)
		goto reset;
	/*
	 * The early rate select can be lost while leaving sleep. Apply the
	 * panel's timing switch after display-on and the DSC PPS, before
	 * enabling the backlight and follower.
	 */
	ret = wuji_send(dsi, mode->timing_switch, mode->switch_count, true);
	if (ret)
		goto reset;
	ctx->ready = true;
	ret = 0;
	goto unlock;

reset:
	gpiod_set_value_cansleep(ctx->reset, 1);
disable_vci:
	regulator_disable(ctx->vci);
disable_io:
	regulator_disable(ctx->vddio);
unlock:
	mutex_unlock(&ctx->lock);
	return ret;
}

static int wuji_unprepare(struct drm_panel *panel)
{
	struct wuji *ctx = container_of(panel, struct wuji, panel);
	int ret;

	mutex_lock(&ctx->lock);
	ctx->ready = false;
	ret = wuji_send(ctx->dsi, wuji_off, ARRAY_SIZE(wuji_off), false);
	if (ret)
		dev_warn(panel->dev, "Sleep command failed: %d\n", ret);
	gpiod_set_value_cansleep(ctx->reset, 1);
	regulator_disable(ctx->vci);
	regulator_disable(ctx->vddio);
	mutex_unlock(&ctx->lock);
	return 0;
}

static int wuji_get_modes(struct drm_panel *panel, struct drm_connector *connector)
{
	unsigned int i;

	connector->display_info.width_mm = 113;
	connector->display_info.height_mm = 181;
	connector->display_info.bpc = 10;
	for (i = 0; i < ARRAY_SIZE(wuji_modes); i++) {
		struct drm_display_mode *mode;

		mode = drm_mode_duplicate(connector->dev, &wuji_modes[i].mode);
		if (!mode)
			return i ? i : -ENOMEM;
		drm_mode_set_name(mode);
		drm_mode_probed_add(connector, mode);
	}
	return i;
}

static enum drm_panel_orientation wuji_orientation(struct drm_panel *panel)
{
	return container_of(panel, struct wuji, panel)->orientation;
}

static const struct drm_panel_funcs wuji_funcs = {
	.prepare = wuji_prepare,
	.enable = wuji_enable,
	.disable = wuji_disable,
	.unprepare = wuji_unprepare,
	.get_modes = wuji_get_modes,
	.get_orientation = wuji_orientation,
};

static int wuji_probe(struct mipi_dsi_device *dsi)
{
	struct device *dev = &dsi->dev;
	const struct backlight_properties props = {
		.type = BACKLIGHT_RAW,
		.max_brightness = 4095,
		.brightness = 915,
		.power = BACKLIGHT_POWER_OFF,
	};
	struct wuji_mode_bridge *route;
	struct wuji *ctx;
	int ret;

	ctx = devm_drm_panel_alloc(dev, struct wuji, panel, &wuji_funcs,
				   DRM_MODE_CONNECTOR_DSI);
	if (IS_ERR(ctx))
		return PTR_ERR(ctx);
	ctx->dsi = dsi;
	ctx->mode = &wuji_modes[0];
	mutex_init(&ctx->lock);
	ctx->vddio = devm_regulator_get(dev, "vddio");
	if (IS_ERR(ctx->vddio))
		return dev_err_probe(dev, PTR_ERR(ctx->vddio), "Missing VDDIO\n");
	ctx->vci = devm_regulator_get(dev, "vci");
	if (IS_ERR(ctx->vci))
		return dev_err_probe(dev, PTR_ERR(ctx->vci), "Missing VCI\n");
	ctx->reset = devm_gpiod_get(dev, "reset", GPIOD_ASIS);
	if (IS_ERR(ctx->reset))
		return dev_err_probe(dev, PTR_ERR(ctx->reset), "Missing panel reset\n");
#if LINUX_VERSION_CODE >= KERNEL_VERSION(7, 4, 0)
	ret = drm_of_get_panel_orientation(dev->of_node, &ctx->orientation);
#else
	ret = of_drm_get_panel_orientation(dev->of_node, &ctx->orientation);
#endif
	if (ret == -ENOENT)
		ctx->orientation = DRM_MODE_PANEL_ORIENTATION_NORMAL;
	else if (ret)
		return ret;

	ctx->backlight = devm_backlight_device_register(dev, dev_name(dev), dev, ctx,
							&wuji_backlight_ops, &props);
	if (IS_ERR(ctx->backlight))
		return PTR_ERR(ctx->backlight);
	ctx->panel.prepare_prev_first = true;
	ctx->dsc = (struct drm_dsc_config) {
		.dsc_version_major = 1,
		.dsc_version_minor = 1,
		.slice_height = 256,
		.slice_width = 800,
		.slice_count = 2,
		.bits_per_component = 10,
		.bits_per_pixel = 8 << 4,
		.block_pred_enable = true,
	};
	dsi->lanes = 4;
	dsi->format = MIPI_DSI_FMT_RGB101010;
	dsi->mode_flags = MIPI_DSI_MODE_DSC_ALL_SLICES_IN_PKT;
	dsi->dsc = &ctx->dsc;
	route = devm_drm_bridge_alloc(dev, struct wuji_mode_bridge, bridge,
				      &wuji_mode_bridge_funcs);
	if (IS_ERR(route))
		return PTR_ERR(route);
	route->panel = ctx;

	/*
	 * Keep the standard terminal panel bridge so the connector retains
	 * its panel orientation and the normal backlight/power sequencing.
	 */
	ctx->panel_bridge = devm_drm_panel_bridge_add(dev, &ctx->panel);
	if (IS_ERR(ctx->panel_bridge))
		return PTR_ERR(ctx->panel_bridge);
	ret = devm_drm_panel_add(dev, &ctx->panel);
	if (ret)
		return ret;

	/*
	 * The DSI graph finds the mode bridge via the child node. The
	 * touchscreen still finds the panel via the MIPI DSI device node.
	 * Older DTs have no child and continue using the direct panel route.
	 */
	route->bridge.of_node = of_get_child_by_name(dev->of_node, "mode-bridge");
	if (!route->bridge.of_node)
		return devm_mipi_dsi_attach(dev, dsi);

	route->bridge.type = DRM_MODE_CONNECTOR_DSI;
	route->bridge.pre_enable_prev_first = true;
	ret = devm_drm_bridge_add(dev, &route->bridge);
	if (ret)
		return ret;
	return devm_mipi_dsi_attach(dev, dsi);
}

static const struct of_device_id wuji_of_match[] = {
	{ .compatible = "lenovo,wuji-rm693a0-dvt2" },
	{ }
};
MODULE_DEVICE_TABLE(of, wuji_of_match);

static struct mipi_dsi_driver wuji_driver = {
	.probe = wuji_probe,
	.driver = {
		.name = "panel-lenovo-wuji",
		.of_match_table = wuji_of_match,
	},
};
module_mipi_dsi_driver(wuji_driver);

MODULE_DESCRIPTION("Lenovo Y700 Wuji Tianma RM693A0 DVT2 panel");
MODULE_LICENSE("GPL");
