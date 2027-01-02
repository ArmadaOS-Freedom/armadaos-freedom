# Linux 7.4 patches for Common drivers

The package catalogue covers unchanged patches from the shared directory.

- `patches/7.4/common/0048-drm-msm-dsi-reparent-byte-pixel-src-to-xo-on-disable.patch`
  source: https://github.com/ROCKNIX/distribution/blob/bcf3b5bc574990b96543484575b06f912153a715/projects/ROCKNIX/devices/SM8750/patches/linux/0048-drm-msm-dsi-reparent-byte-pixel-src-to-xo-on-disable.patch
  upstream: unknown
- `patches/7.4/common/0068-drm-msm-dpu-lutdma-dspp-igc-gamut.patch`
  source: armada
  upstream: local
- `patches/7.4/common/0070-arm64-dts-qcom-dpu-lutdma-reg.patch`
  source: armada
  upstream: local
- `patches/7.4/common/0505-arm64-emulate-unaligned-atomics.patch`
  source: https://github.com/bylaws/linux/commit/7ae989a43ae7e3cb8007ac21c28dacc24c9d8320
  upstream: unknown
  notes: Rebased onto Armada's compat-input patch; the strict split-lock semaphore is a mutex that fails page faults fast, split operations probe both halves for write first and undo the first half when the second cannot be stored, and the backpatch cache maintenance is fault-safe as in https://github.com/kettlelinux/kettlelinux/blob/099c314fad9ac25e7c0f71157b76d918201e107a/kernel/patches/40-kettle/1389-arm64-unaligned-atomics-fault-safe-cache-maintenance-for-backpatching.patch.
- `patches/7.4/common/0036_ASoC--qcom--sc8280xp-Add-support-for-Primary-I2S.patch`
  source: https://github.com/ROCKNIX/distribution/blob/bcf3b5bc574990b96543484575b06f912153a715/projects/ROCKNIX/devices/SM8550/patches/linux/0036_ASoC--qcom--sc8280xp-Add-support-for-Primary-I2S.patch
  upstream: https://lore.kernel.org/r/20251008-topic-sm8x50-next-hdk-i2s-v2-3-6b7d38d4ad5e@linaro.org
- `patches/7.4/common/0571-arm64-dts-qcom-disable-the-crypto-engine.patch`
  source: armada
  upstream: local
  notes: Derived from [Kettle Linux](https://github.com/kettlelinux/kettlelinux/commit/3e53af75e7396c1985ac38413f47e1919d57e5a2). Armada disables the unbound QCE node in the SoC device trees. Kaanapali is covered by the board patch below.
- `patches/7.4/common/0573-nvmem-qcom-spmi-sdam-register-the-whole-register-range.patch`
  source: armada
  upstream: local
- `patches/7.4/common/0504-mailbox-qcom-ipcc-mask-summary-irq-for-suspend-to-ram.patch`
  source: https://github.com/ROCKNIX/distribution/commit/f955f5b6137554253e4d52bbe72f9b4936fb253d
  upstream: not submitted
  notes: Reworked from ROCKNIX's blanket IRQF_NO_SUSPEND removal: the summary
  irq is masked (unlazy) only for suspend-to-RAM on the SM8550/SM8750
  compatibles, so suspend-to-idle keeps the doorbell live and charging can
  start while asleep.
- `patches/7.4/common/1187-wifi-ath12k-MAC-buffer-ring-back-to-2048-entries.patch`
  source: https://github.com/kettlelinux/kettlelinux/blob/d7bb46ef63c4b79bbd51049e74c6ca9b3c90f6fd/kernel/patches/40-kettle/1466-wifi-ath12k-MAC-buffer-ring-back-to-2048-entries.patch
  upstream: unknown
  notes: Context refreshed.
- `patches/7.4/common/0010-ASoC-qcom-add-KONKR-Pocket-FIT-WSA2-card.patch`
  source: armada
  upstream: local
  notes: Pocket FIT uses the same WSA2-only speaker wiring as Pocket S2. Armada adds a board-specific compatible backed by the accepted Pocket S2 channel mapping.
- `patches/7.4/common/0100-revert-force-16bit-audio.patch`
  source: https://github.com/ROCKNIX/distribution/blob/bcf3b5bc574990b96543484575b06f912153a715/projects/ROCKNIX/devices/SM8250/patches/linux/0100-revert-force-16bit-audio.patch
  upstream: unknown
- `patches/7.4/common/0039-wifi-ath12k-add-initial-hardware-definition-for-WCN7.patch`
  source: https://github.com/ROCKNIX/distribution/blob/bcf3b5bc574990b96543484575b06f912153a715/projects/ROCKNIX/devices/SM8750/patches/linux/0039-wifi-ath12k-add-initial-hardware-definition-for-WCN7.patch
  upstream: unknown
  notes: Sets the QMI chunk size limit to WCN7850's; other behaviour is unchanged.
- `patches/7.4/common/0040-wifi-ath12k-send-QDSS-config-when-CNSS_QDSS_CFG_MISS.patch`
  source: https://github.com/ROCKNIX/distribution/blob/bcf3b5bc574990b96543484575b06f912153a715/projects/ROCKNIX/devices/SM8750/patches/linux/0040-wifi-ath12k-send-QDSS-config-when-CNSS_QDSS_CFG_MISS.patch
  upstream: unknown
- `patches/7.4/common/0045-Bluetooth-qca-add-WCN7860-support.patch`
  source: https://github.com/ROCKNIX/distribution/blob/bcf3b5bc574990b96543484575b06f912153a715/projects/ROCKNIX/devices/SM8750/patches/linux/0045-Bluetooth-qca-add-WCN7860-support.patch
  upstream: unknown
  notes: Armada rebased ROCKNIX's WCN7860 additions onto Linux 7.1 after upstream restructured the QCA Bluetooth switch cases and renamed the power-off helper.
- `patches/7.4/common/0517-usb-typec-mux-dont-swallow-EPROBE_DEFER.patch`
  source: https://github.com/ROCKNIX/distribution/blob/bcf3b5bc574990b96543484575b06f912153a715/projects/ROCKNIX/devices/SM8750/patches/linux/0517-usb-typec-mux-dont-swallow-EPROBE_DEFER.patch
  upstream: unknown
  notes: Retains only the mux array initialization; upstream has the rest.
- `patches/7.4/common/0060-ASoC-qcom-sc8280xp-enable-MI2S-bit-clock-on-BE-startup.patch`
  source: https://github.com/ROCKNIX/distribution/blob/bcf3b5bc574990b96543484575b06f912153a715/projects/ROCKNIX/devices/SM8750/patches/linux/0060-ASoC-qcom-sc8280xp-enable-MI2S-bit-clock-on-BE-startup.patch
  upstream: unknown
  notes: Armada combined ROCKNIX's SM8750 clock-reference fix with Armada's Primary-MI2S clock handling while rebasing the shared driver onto Linux 7.1.
- `patches/7.4/common/0073-ASoC-wcd939x-add-HPH-PCM-HiFi-mode.patch`
  source: https://github.com/ROCKNIX/distribution/blob/bcf3b5bc574990b96543484575b06f912153a715/projects/ROCKNIX/devices/SM8750/patches/linux/0073-ASoC-wcd939x-add-HPH-PCM-HiFi-mode.patch
  upstream: unknown
  notes: Armada keeps the HPH PCM remap off the TX device, whose channel ids overlap the HPH ones, reads the channel mask after the remap, and writes the crosstalk coefficients before the compander-off return.
- `patches/7.4/common/0530-ASoC-qdsp6-release-AudioReach-graphs-across-system-suspend.patch`
  source: armada
  upstream: local
  notes: Reopens the capture stream at prepare as in https://github.com/kettlelinux/kettlelinux/blob/099c314fad9ac25e7c0f71157b76d918201e107a/kernel/patches/40-kettle/1387-ASoC-qdsp6-q6apm-dai-reopen-a-capture-stream-after-its-port.patch.
- `patches/7.4/common/0531-ASoC-core-wait-for-the-deferred-resume-before-unbinding-the-card.patch`
  source: armada
  upstream: local
  notes: Fixes the use-after-free reachable through `0530` when the ADSP restarts during resume (issue #17); the ASoC core change itself is not specific to any board.
- `patches/7.4/common/0533-soc-qcom-apr-publish-the-GPR-callback-before-client-probe.patch`
  source: https://lore.kernel.org/r/20261022144130.2443667-3-mohit.sharma@oss.qualcomm.com
  upstream: https://lore.kernel.org/r/20261022144130.2443667-3-mohit.sharma@oss.qualcomm.com
- `patches/7.4/common/0534-ASoC-qdsp6-q6apm-ask-for-the-spf-state-again-until-the-dsp-answers.patch`
  source: https://github.com/retroforge-linux/os-build/blob/de3e9b084a785b49e679855a0ca4900eb387b8b4/kernel/patches/0868-asoc-qdsp6-q6apm-ask-for-the-spf-state-again-until-the-dsp-answers.patch
  upstream: unknown
- `patches/7.4/common/0535-misc-fastrpc-fix-use-after-free-of-fastrpc_user-in-dma-buf-ops.patch`
  source: https://lore.kernel.org/r/20261213144138.99522-2-shengchao.guo@oss.qualcomm.com
  upstream: https://lore.kernel.org/r/20261213144138.99522-2-shengchao.guo@oss.qualcomm.com
- `patches/7.4/common/0141-drm-panel-add-nt36536-and-dsc-packet-support.patch`
  source: https://github.com/h0cheung/tb322fc-linux-kernel/commit/6f97250ead155fc3b980856323e99a4623dae73d
  upstream: unknown
  notes: Adapt the native NT36536 driver for Elden: DSI0 command master, panel orientation, 165 Hz preferred mode, additional low refresh rates, early backlight setup and power-off on failure. Check the all-slices packet count before use.
- `patches/7.4/common/0142-drm-msm-elden-dsc12-10bpc.patch`
  source: https://github.com/h0cheung/tb322fc-linux-kernel/commit/6f97250ead155fc3b980856323e99a4623dae73d
  upstream: unknown
  notes: Elden DSC 1.2 and 10-bpc setup. Derive the compressed width from the padded byte count on Elden; retain native round-up for other panels.
- `patches/7.4/common/0144-drm-msm-elden-bonded-command-dma.patch`
  source: https://github.com/h0cheung/tb322fc-linux-kernel/commit/6f97250ead155fc3b980856323e99a4623dae73d
  upstream: unknown
  notes: Elden bonded DSI command and DMA synchronization and error handling, retaining the existing non-Elden path.
- `patches/7.4/common/0148-clk-elden-display-power-handoff.patch`
  source: https://github.com/h0cheung/tb322fc-linux-kernel/commit/6f97250ead155fc3b980856323e99a4623dae73d
  upstream: unknown
  notes: Adapted from the pinned tb322fc tree; restores Elden display clock and power dependencies by reparenting orphaned clocks with the parent migration references held. The patch header names only the pinned commit; no separate upstream submission was found.
- `patches/7.4/common/0150-power-supply-qcom-battmgr-sm8750-usb-current.patch`
  source: https://github.com/h0cheung/tb322fc-linux-kernel/commit/6f97250ead155fc3b980856323e99a4623dae73d
  upstream: unknown
  notes: Adapted from the same tb322fc `qcom_battmgr.c` blob; adds the `INPUT_CURRENT_LIMIT` protocol setter and response handling only for the SM8750 USB supply. Requests pass the current unchanged; no autonomous current increase or replay policy is added.
- `patches/7.4/common/0187-ASoC-baldur-audio-paths.patch`
  source: armada
  upstream: local
  notes: Opt into S32_LE on MI2S back ends and restore LPASS TX microphone tuning on power-up. Native WCD939x channel masks and the 0073 HiFi PCM remap cover the shared port.
- `patches/7.4/common/0226-drm-msm-whole-gpu-busy-time.patch`
  source: armada
  upstream: local
  notes: Local telemetry support. Adds the read-only `gpu_busy_time_ns` attribute, which accumulates whole-GPU busy time from the driver's busy counter. Accounting starts on the first read, reads do not wake a suspended GPU, and devfreq governor accounting is left untouched. Not submitted upstream.
- `patches/7.4/common/0230-drm-msm-dpu-elden-candidate-performance.patch`
  source: armada
  upstream: local
  notes: Computes Elden bandwidth from pending plane geometry and mode, with post-rotation scan width and fractional downscale arithmetic. Candidate CRTC votes are checked without reusing stale committed fetch fields. The bandwidth limit and interconnect voting policy are unchanged; paired with 0232 below.
- `patches/7.4/common/0232-drm-msm-dpu-elden-final-atomic-bandwidth.patch`
  source: armada
  upstream: local
  notes: Moves Elden's aggregate bandwidth check after every CRTC/plane helper has prepared its candidate resources. Locks untouched CRTC states through the transaction acquire context and propagates -EDEADLK for normal retries. Real C host checks cover multi-CRTC callback order, stale-state rejection, pending disables, the exact bandwidth boundary and lock retry.
- `patches/7.4/common/0750-ASoC-qcom-harden-audioreach-teardown.patch`
  source: armada
  upstream: local
  notes: Stop the capture frontend during hw_free, serialize shared graph references, and match STOP and UNMAP replies by opcode and transaction token. Propagate capture FE hw_free errors through DPCM and retain BE resources until cleanup succeeds. Keep the component-wide hw_params mark operation-scoped; delayed recovery retries all FE components for the current substream. Shared AudioReach code; persistent DSP failure still limits callback lifetime guarantees after final teardown.
- `patches/7.4/common/0259-drm-msm-baldur-enable-a840-clx.patch`
  source: https://github.com/bobsixsixsix-boop/Y700-Next/tree/c7c2b16381164e81e3abfc7f0860e949818f48f4/linux/kernel-y38/patches
  upstream: unknown
  notes: Require the native A840 CLX and IFF/PCLX tables on TB323FU. Confirm the first frequency vote and retry a timeout once with a cold GMU start. Other GPUs keep the native catalogue policy.
- `patches/7.4/common/0564-soundwire-qcom-force-runtime-suspend-across-system-sleep.patch`
  source: https://github.com/armada-os/armada/blob/744e7d371d7cdf95b7bce5fab5bf2410ca75eb63/packages/kernel/patches/7.4/common/0564-soundwire-qcom-force-runtime-suspend-across-system-sleep.patch
  upstream: local
- `patches/7.4/common/0090-soundwire-qcom-wait-for-the-link-to-stop-before-gating-the-clock.patch`
  source: https://github.com/armada-os/armada/blob/744e7d371d7cdf95b7bce5fab5bf2410ca75eb63/packages/kernel/patches/7.4/common/0090-soundwire-qcom-wait-for-the-link-to-stop-before-gating-the-clock.patch
  upstream: local
  notes: After the ClockStopNow broadcast, keeps the clock on until the controller reports the link stopped (up to about 50 ms), as the vendor driver does, and warns if it does not; skipped when no device acknowledged the clock stop and on v1.5.1 and older controllers, which do not report it. Mainline gated the clock while the link was often still running, so the devices lost sync on resume, dropped to device number 0 and were enumerated again, now and then failing or hanging and leaving the headphones silent. On the KONKR Pocket FIT's WCD9395 RX bus this took drops from 19 of 40 resumes to none, with no bus clashes or parity errors.
- `patches/7.4/common/0091-soundwire-qcom-restart-the-enumeration-when-it-fails.patch`
  source: https://github.com/armada-os/armada/blob/744e7d371d7cdf95b7bce5fab5bf2410ca75eb63/packages/kernel/patches/7.4/common/0091-soundwire-qcom-restart-the-enumeration-when-it-fails.patch
  upstream: local
  notes: Handles the controller's AUTO_ENUM_FAILED interrupt, which mainline logs as "SWR unknown interrupt value: 2048", by restarting the hardware enumeration as the vendor driver does (v2.0 and later controllers only, where the bit has that meaning; at most five restarts per runtime resume). A safety net for devices that still lose sync; before 0090 it brought the KONKR Pocket FIT's WCD9395 RX device back after resumes where it would otherwise have stayed unattached.
- `patches/7.4/common/0531a-ASoC-serialize-resume-with-unbind.patch`
  source: ArmadaOS Freedom
  upstream: local
- `patches/7.4/common/0753-ASoC-qdsp6-retry-interrupted-graph-restores.patch`
  source: ArmadaOS Freedom
  upstream: local
