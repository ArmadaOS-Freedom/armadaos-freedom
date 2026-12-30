# Linux 7.4 patches for Y700 Gen 5 (TB323FU)

The package catalogue covers unchanged patches from the shared directory.

- `patches/7.4/tb323fu/0071-HACK-fix-usb-boot-hang.patch`
  source: https://github.com/ROCKNIX/distribution/blob/bcf3b5bc574990b96543484575b06f912153a715/projects/ROCKNIX/devices/SM8550/patches/linux/0071-HACK-fix-usb-boot-hang.patch
  upstream: unknown
  notes: ROCKNIX carries this workaround in its SM8550 and SM8650 kernels. Armada preserves the normal xHCI readiness handshake on every other SoC.
- `patches/7.4/tb323fu/1034-media-iris-add-kaanapali-platform-data.patch`
  source: https://github.com/joonhoekim/tb323fu-linux/blob/831de8623889f43d772f9d284ae53bfd24541074/kernel/patches/0086-media-iris-Add-platform-data-for-kaanapali.patch
  upstream: unknown
  notes: Add Kaanapali VPU 4.0 platform data using the Linux 7.4 Gen2 firmware descriptor.
- `patches/7.4/tb323fu/1038-media-iris-avoid-waiting-for-irq-under-core-lock.patch`
  source: https://github.com/joonhoekim/tb323fu-linux/blob/831de8623889f43d772f9d284ae53bfd24541074/kernel/patches/0112-media-iris-don-t-wait-for-the-threaded-IRQ-handler-under-co.patch
  upstream: unknown
  notes: Adapted for the Freedom kernel and TB323FU integration.
- `patches/7.4/tb323fu/1039-media-iris-vpu4x-size-opb-line-buffer-for-ten-bit-output.patch`
  source: https://github.com/joonhoekim/tb323fu-linux/blob/831de8623889f43d772f9d284ae53bfd24541074/kernel/patches/0111-media-iris-vpu4x-size-the-decoder-OPB-line-buffer-fo.patch
  upstream: unknown
  notes: Adapted for the Freedom kernel and TB323FU integration.
- `patches/7.4/tb323fu/1041-media-iris-serialize-core-initialization-and-recovery.patch`
  source: https://github.com/bobsixsixsix-boop/Y700-Next/blob/c7c2b16381164e81e3abfc7f0860e949818f48f4/linux/kernel-y28/base-patches/1064-media-iris-cleanup-on-core-init-timeout.patch
  upstream: unknown
  notes: Adapted for the Freedom kernel and TB323FU integration.
- `patches/7.4/tb323fu/1042-media-iris-baldur-av1-clock-allowance.patch`
  source: https://github.com/bobsixsixsix-boop/Y700-Next/blob/c7c2b16381164e81e3abfc7f0860e949818f48f4/linux/kernel-y31/patches/1072-media-iris-y700-decoder-clock-policy.patch
  upstream: unknown
  notes: Adapted for the Freedom kernel and TB323FU integration.
- `patches/7.4/tb323fu/0167b-Input-drm-add-baldur-double-tap-screen-wake.patch`
  source: https://github.com/bobsixsixsix-boop/Y700-Next/tree/c7c2b16381164e81e3abfc7f0860e949818f48f4/linux
  upstream: unknown
  notes: Adapted for the Freedom kernel and TB323FU integration.
- `patches/7.4/tb323fu/0175-drm-msm-baldur-dsc12-video.patch`
  source: armada
  upstream: local
  notes: Baldur-only DSC 1.2 video-mode delta layered on 0142. Selects the 4:4:4 RC table and the existing first-line bpg offset for video-mode 10-bpc, adds the downstream DCE initial-line helper (active soft-slice count and bits_per_pixel >> 4), enables FULL_ICH_PREC for Baldur, and advertises it on every Kaanapali DSC block. Derived from the GPL-2.0-only joonhoekim/tb323fu-linux tree at 11a25bf89b65fff48112a91a0b25bc247e7736d8 (legacy 0007/0008/0023); Elden paths remain byte-identical.
- `patches/7.4/tb323fu/0176-arm64-baldur-cpu-idle-topology.patch`
  source: https://github.com/joonhoekim/tb323fu-linux/commit/11a25bf89b65fff48112a91a0b25bc247e7736d8
  upstream: unknown
  notes: Baldur CPU idle and topology rebase of the pinned tree's legacy 0031, 0106, 0117 and 0118 onto the native SCMI performance domains; every other machine is unchanged.
- `patches/7.4/tb323fu/0176a-cpuidle-psci-baldur-opt-in-runtime-system-idle.patch`
  source: https://github.com/bobsixsixsix-boop/legion-y700-gen5/blob/39ac88f88dd395faebe05d7f27caf4d3b9d99f3b/linux/kernel-y14/patches/1043-cpuidle-psci-domain-allow_system_off.patch
  upstream: unknown
  notes: Boot-only alternative to 1043 for isolated TB323FU trials. Preserve the existing runtime guard by default and require the cluster gate to be closed at probe before allowing system-domain runtime idle.
- `patches/7.4/tb323fu/0180-drm-msm-baldur-fifo-pll-teardown.patch`
  source: https://github.com/joonhoekim/tb323fu-linux/commit/11a25bf89b65fff48112a91a0b25bc247e7736d8
  upstream: unknown
  notes: Baldur-specific PPB FIFO sizing and VCO state guards from the pinned tree (0007, 0008 and 0097). The native encoder already shuts down the bonded slave first.
- `patches/7.4/tb323fu/0186-soc-qcom-baldur-gpr-apm.patch`
  source: armada
  upstream: local
  notes: Retain the APM service source port, route SPF queries to the selected destination domain and add 1024-byte ADSP receive buffers on Kaanapali. The GPR probe ordering and SPF state retries are handled by 0533 and 0534.
- `patches/7.4/tb323fu/0192-usb-baldur-runtime-pm.patch`
  source: https://github.com/joonhoekim/tb323fu-linux/commit/11a25bf89b65fff48112a91a0b25bc247e7736d8
  upstream: unknown
  notes: Keep Kaanapali USB domains in retention, propagate lost xHCI state, freeze UCSI notifications during suspend and arm eUSB2 wake on Baldur. Linux 7.4 already handles PMIC GLINK alt-mode events on the freezable workqueue and retries busy NCM transmissions.
- `patches/7.4/tb323fu/0194-wifi-ath12k-baldur-rx-panic.patch`
  source: https://github.com/joonhoekim/tb323fu-linux/commit/11a25bf89b65fff48112a91a0b25bc247e7736d8
  upstream: unknown
  notes: Merges the pinned tree's legacy 0058 and 0113 onto the unified ath12k datapath. The wifi7 PCI bus wake-up callback returns `-EBUSY` before `mhi_device_get_sync()` while `panic_in_progress()`, only for `lenovo,baldur`; other machines keep the unconditional wake. From 0113, the top-up of a deficit larger than one eighth of the ring and posting reaped buffers back without a complete MSDU are common correctness fixes and are deliberately not gated. The new deferrable one-second watchdog is set up on every board because `ath12k_dp_rx_free()` stops it unconditionally, but only `lenovo,baldur` arms it; `ath12k_dp_rx_refill_wd_stop()` uses `timer_shutdown_sync()` and is also called from `ath12k_dp_cleanup()` before the descriptors are freed.
- `patches/7.4/tb323fu/0196-firmware-devfreq-kaanapali-memlat.patch`
  source: https://github.com/joonhoekim/tb323fu-linux/commit/11a25bf89b65fff48112a91a0b25bc247e7736d8
  upstream: unknown
  notes: Rebases the eight-patch series onto Linux 7.4: SCMI QCOM generic extension documentation, binding, vendor implementation and client header; the devfreq `target_freq` attribute flag, `track_remote` flag, remote observer governor and SCMI QCOM memlat driver; and the Kaanapali CPUCP mailbox, SRAM window and `scmi-1` vendor `protocol@80`. Original authorship is Pragnesh Papaniya, Sibi Sankar, Amir Vajid, Ramakrishna Gottimukkula and Jia Yang per those files; their tags are preserved and no sign-off is added. The live Gen5 kernel already runs LLCC, DDR and DDR_QOS DVFS through this governor and its config plus DT already carry the nodes, so this restores existing function rather than introducing a new policy. The driver binds only vendor protocol 0x80 and the Kaanapali compatible; PDP0 SCMI and the CPU cpufreq path are untouched.
- `patches/7.4/tb323fu/0197-drm-msm-dp-restore-kaanapali-DP0-and-idle-guard.patch`
  source: devices/lenovo-tb323fu/kernel/tb323fu-linux-11a25bf8 (legacy 0051)
  upstream: unknown
  notes: Register Joonhoe Kim's Kaanapali DP0 descriptor at 0x09ad2000. Linux 7.4 already guards PUSH_IDLE when the link is off.
- `patches/7.4/tb323fu/0214-pci-qcom-baldur-disable-slot-hotplug-capabilities.patch`
  source: devices/lenovo-tb323fu/kernel/tb323fu-linux-11a25bf8 (legacy 0049)
  upstream: unknown
  notes: Clears the slot hotplug capability bits the Baldur root complex does not implement, so the PCIe core does not advertise hotplug on that controller. Baldur only; no link-training or power sequencing changes.
- `patches/7.4/tb323fu/0215-phy-qcom-qmp-combo-add-kaanapali-usb3-dp.patch`
  source: devices/lenovo-tb323fu/kernel/tb323fu-linux-11a25bf8 (legacy 0096)
  upstream: unknown
  notes: Adds the Kaanapali USB3/DP combo PHY description and its compatible so the QMP combo driver binds on that SoC. Kaanapali-gated; the SM8750 and SM8650 tables are left as they are.
- `patches/7.4/tb323fu/0217-phy-qcom-qmp-combo-keep-kaanapali-dp-lanes.patch`
  source: devices/lenovo-tb323fu/kernel/tb323fu-linux-11a25bf8 (legacy 0100)
  upstream: unknown
  notes: Keeps the DP lane configuration programmed on the Kaanapali combo PHY instead of dropping it during reconfiguration. Kaanapali-gated; no lane count or link-rate change.
- `patches/7.4/tb323fu/0221-drm-msm-dp-baldur-retrain-after-quick-replug.patch`
  source: devices/lenovo-tb323fu/kernel/tb323fu-linux-11a25bf8 (legacy 0057)
  upstream: unknown
  notes: Retrains the DP link after a quick replug on Baldur, where the previous link state can still look valid. Baldur only; no change to link-training parameters or timeouts for other boards.
- `patches/7.4/tb323fu/0225-drm-msm-sm8850-output-lut.patch`
  source: armada
  upstream: local
  notes: Local Kaanapali DSPP output LUT support. Moves the DSPP blocks to the Kaanapali LUT definitions, streams IGC v5.1 samples in the vendor's R, G, B order, adds the reg-DMA v4 layout with per-controller error and trigger registers, and checks every window access against the mapped length. Not submitted upstream.
