# Linux 7.4 patches for Xiaoxin Pad Pro GT (TB710FU)

The package catalogue covers unchanged patches from the shared directory.

- `patches/7.4/tb710fu/0004-drm-msm-a6xx-Enable-IFPC-on-Adreno-740.patch`
  source: https://github.com/ROCKNIX/distribution/blob/bcf3b5bc574990b96543484575b06f912153a715/projects/ROCKNIX/devices/SM8550/patches/linux/0004-drm-msm-a6xx-Enable-IFPC-on-Adreno-740.patch
  upstream: unknown
- `patches/7.4/tb710fu/0056_Xm-Plus-XM91080G-panel.patch`
  source: https://github.com/ROCKNIX/distribution/blob/bcf3b5bc574990b96543484575b06f912153a715/projects/ROCKNIX/devices/SM8550/patches/linux/0056_Xm-Plus-XM91080G-panel.patch
  upstream: unknown
  notes: Ported to the managed DRM panel allocator and drm_of_get_panel_orientation().
- `patches/7.4/tb710fu/0028-drm-panel-Add-panel-driver-for-Chipone-ICNA35XX-base.patch`
  source: https://github.com/ROCKNIX/distribution/blob/bcf3b5bc574990b96543484575b06f912153a715/projects/ROCKNIX/devices/SM8750/patches/linux/0028-drm-panel-Add-panel-driver-for-Chipone-ICNA35XX-base.patch
  upstream: https://lore.kernel.org/r/20260607-icna35xx-v4-2-64de514add34@gmail.com
  notes: Replaces the upstream single-mode ICNA3512 driver with ROCKNIX's multi-panel one, which the ICNA35xx patches below build on; ported to the managed DRM panel allocator and drm_of_get_panel_orientation().
- `patches/7.4/tb710fu/0051-gpu-panel-add-Pocket-ACE-panel-driver.patch`
  source: https://github.com/ROCKNIX/distribution/blob/bcf3b5bc574990b96543484575b06f912153a715/projects/ROCKNIX/devices/SM8550/patches/linux/0051-gpu-panel-add-Pocket-ACE-panel-driver.patch
  upstream: unknown
  notes: Ported to the managed DRM panel allocator and drm_of_get_panel_orientation().
- `patches/7.4/tb710fu/0052-gpu-panel-add-Pocket-DMG-panel-driver.patch`
  source: https://github.com/ROCKNIX/distribution/blob/bcf3b5bc574990b96543484575b06f912153a715/projects/ROCKNIX/devices/SM8550/patches/linux/0052-gpu-panel-add-Pocket-DMG-panel-driver.patch
  upstream: unknown
  notes: Ported to the managed DRM panel allocator and drm_of_get_panel_orientation().
- `patches/7.4/tb710fu/0057_DDIC-CH13726A-panel.patch`
  source: https://github.com/ROCKNIX/distribution/blob/bcf3b5bc574990b96543484575b06f912153a715/projects/ROCKNIX/devices/SM8550/patches/linux/0057_DDIC-CH13726A-panel.patch
  upstream: unknown
  notes: Retains additional compatibles and the 120 ms sleep-out delay; ported to the managed DRM panel allocator and drm_of_get_panel_orientation().
- `patches/7.4/tb710fu/0059-drm-panel-add-brightness-levels-helper.patch`
  source: armada
  upstream: not submitted
- `patches/7.4/tb710fu/0060a-drm-panel-icna35xx-add-mangmi-pocket-max.patch`
  source: https://github.com/ROCKNIX/distribution/blob/807c74fc46c124891d8aa9b57a68533d38e9a6b2/projects/ROCKNIX/devices/SM8250/patches/linux/0057_Chipone-ICNA35XX-panel.patch
  upstream: unknown
  notes: Ports the Pocket Max init sequence, four vendor modes and per-panel shutdown delays onto Armada's managed-panel driver while retaining Armada's luminance-linear backlight scale.
- `patches/7.4/tb710fu/0062-gpu-drm-panel-add-wt0630-panel.patch`
  source: https://github.com/ROCKNIX/distribution/blob/bcf3b5bc574990b96543484575b06f912153a715/projects/ROCKNIX/devices/SM8550/patches/linux/0062-gpu-drm-panel-add-wt0630-panel.patch
  upstream: https://lore.kernel.org/r/20260625-topic-sm8650-ayaneo-pocket-s2-r63419-v8-2-8570e692143e@linaro.org
  notes: Ported to the managed DRM panel allocator and drm_of_get_panel_orientation().
- `patches/7.4/tb710fu/0063-gpu-drm-panel-add-wt0600-1k-panel.patch`
  source: https://github.com/ROCKNIX/distribution/blob/bcf3b5bc574990b96543484575b06f912153a715/projects/ROCKNIX/devices/SM8550/patches/linux/0063-gpu-drm-panel-add-wt0600-1k-panel.patch
  upstream: unknown
  notes: Standalone single-DSI driver for the 1080x1920 60Hz WT0600 panel (Pocket S 1K) from ROCKNIX PR #3007, ported to the managed DRM panel allocator and drm_of_get_panel_orientation().
- `patches/7.4/tb710fu/0104-drm-panel-Add-Retroid-Pocket-6-panel.patch`
  source: https://github.com/ROCKNIX/distribution/blob/bcf3b5bc574990b96543484575b06f912153a715/projects/ROCKNIX/devices/SM8550/patches/linux/0104-drm-panel-Add-Retroid-Pocket-6-panel.patch
  upstream: unknown
  notes: Ported to the managed DRM panel allocator and drm_of_get_panel_orientation().
- `patches/7.4/tb710fu/0105-drm-panel-Add-Retroid-Pocket-Nova-panel.patch`
  source: https://github.com/ROCKNIX/distribution/blob/bcf3b5bc574990b96543484575b06f912153a715/projects/ROCKNIX/devices/SM8550/patches/linux/0105-drm-panel-Add-Retroid-Pocket-Nova-panel.patch
  upstream: unknown
  notes: Use the managed DRM panel allocator and the Linux 7.4 panel orientation helper.
- `patches/7.4/tb710fu/0060-backlight-sy7758-make-the-enable-GPIO-optional.patch`
  source: armada
  upstream: local
- `patches/7.4/tb710fu/0054-regulator-add-sgm3804-i2c-regulator-for-panel-power-.patch`
  source: armada
  upstream: local
  notes: Armada adds compatibility for existing flat fixed-5-V nodes; child-regulator nodes use the upstream behavior unchanged.
- `patches/7.4/tb710fu/0066-regulator-add-qcom-pm8150l-lcdb.patch`
  source: https://github.com/ROCKNIX/distribution/blob/807c74fc46c124891d8aa9b57a68533d38e9a6b2/projects/ROCKNIX/devices/SM8250/patches/linux/0066-regulator-add-qcom-pm8150l-lcdb.patch
  upstream: unknown
- `patches/7.4/tb710fu/0063-gpu-drm-panel-add-pocket-fit-panel.patch`
  source: https://github.com/ROCKNIX/distribution/blob/5cff2f7918ca6bd56d8a884f0837309529a058bc/projects/ROCKNIX/devices/SM8750/patches/linux/0055-gpu-drm-panel-add-pocket-fit-panel.patch
  upstream: unknown
  notes: Uses the four-mode SM8750 variant, ported to the managed DRM panel allocator and drm_of_get_panel_orientation().
- `patches/7.4/tb710fu/0063_Mangmi-Pocket-Max-HL7139-charge-pump.patch`
  source: https://github.com/ROCKNIX/distribution/blob/807c74fc46c124891d8aa9b57a68533d38e9a6b2/projects/ROCKNIX/devices/SM8250/patches/linux/0063_Mangmi-Pocket-Max-HL7139-charge-pump.patch
  upstream: unknown
- `patches/7.4/tb710fu/0301-drm-panel-add-ayaneo-ar18-panel.patch`
  source: https://github.com/ROCKNIX/distribution/blob/aa418ad72e3e661b3834f46168bdf183276df2ac/projects/ROCKNIX/devices/SM8550/patches/linux/0064-gpu-drm-panel-add-ar16-4inch-panel.patch
  upstream: not submitted
  notes: Rewritten for the AYANEO Pocket MICRO 2 ST7123 panel on the mipi_dsi_multi_context API; timings and init sequence from the vendor device tree.
- `patches/7.4/tb710fu/0712-drm-panel-add-novatek-nt36532.patch`
  source: https://github.com/MeteoricmeteorLL/tb710fu-linux/blob/16e800d4f6e5cf4a8517900a9e11eec0ebc91bd3/kernel/sources/drivers/gpu/drm/panel/panel-nt36532-wqhd-dual-dsi-dsc.c
  upstream: unknown
  notes: Build the dedicated TB710FU dual-DSI driver alongside the native NT36532 driver. It matches `lenovo,nt36532-wqhd`, uses managed attachment on both links and reports a 274 × 171 mm panel.
- `patches/7.4/tb710fu/0716-drm-msm-a6xx-a750-without-ifpc.patch`
  source: armada
  upstream: local
  notes: The original disabled IFPC for every A750; a machine-matched catalog entry keeps it for the other SM8650 boards.
- `patches/7.4/tb710fu/0732-wifi-ath12k-wcn7850-workarounds.patch`
  source: https://github.com/MeteoricmeteorLL/tb710fu-linux/blob/16e800d4f6e5cf4a8517900a9e11eec0ebc91bd3/kernel/patches/TB710FU-full-tree.diff
  upstream: unknown
  notes: Only what is active on the running unit, gated on lenovo,tb710fu (cached in ath12k_base at allocation, not looked up per packet): CE polling while HTC/WMI wait before the device is registered, firmware log off, STA power save off, hardware-crypto encrypt type. The group-frame IV flags of the original are left out: with the current firmware group frames arrive with their IV (mDNS, DHCP and ARP tested), and mac80211 keeps checking their PN. The periodic CE/DP poller, the A-MPDU refusal, the dedup and reorder switches and the debug counters of the original are left out. board_name is a read-only module parameter, now only a debug override: the image's WCN7850 board-2.bin carries the TB710FU entry and the name the driver builds by itself (the chip reports board_id 0xff) matches it. When set, it also names the first regdb lookup, which falls back to the bus name.
- `patches/7.4/tb710fu/0742-ASoC-qcom-q6apm-lpass-dais-add-TDM-DAI-operations.patch`
  source: https://git.kernel.org/torvalds/c/4d0840175893
  upstream: local (adapted from 4d0840175893 by Prasad Kumpatla)
  notes: Extend native TDM slot setup with the interface index derived from the DAI id and clear restored state when programming slots.
- `patches/7.4/tb710fu/0743-ASoC-qcom-audioreach-configure-TDM-sink-endpoint.patch`
  source: armada
  upstream: local
  notes: MODULE_ID_TDM_SINK with PARAM_ID_TDM_INTF_CFG, matching what the vendor AudioReach userspace sends on TB710FU (traced on the unit); replaces the original port's full 7.3 sound/soc/qcom backport. Needs a topology whose speaker endpoint is MODULE_ID_TDM_SINK (0x0700100E); a topology with I2S_SINK never reaches this code.
- `patches/7.4/tb710fu/0745-ASoC-dt-bindings-qcom-sm8250-add-tb710fu-card.patch`
  source: armada
  upstream: local
  notes: Add the TB710FU card compatible to the Linux 7.4 sound card binding.
- `patches/7.4/tb710fu/0746-ASoC-qcom-sc8280xp-add-tb710fu-card.patch`
  source: armada
  upstream: local
  notes: TDM BE fixup (4ch/S32) and DSP_B/IB_NF CPU format for `lenovo,tb710fu-sndcard` only. The TDM endpoint has no bit-clock inversion setting, so IB_NF is sent as plain DSP_B; the values match what the vendor userspace programs.
