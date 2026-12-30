# Linux 7.4 patches for Y700 Gen 4 (TB322FC)

The package catalogue covers unchanged patches from the shared directory.

- `patches/7.4/tb322fc/0068a-drm-msm-dpu-drop-the-SM8750-DSPP-gamma-block.patch`
  source: armada
  upstream: local
- `patches/7.4/tb322fc/0015-touchscreen-edt-ft5x06-allow-to-override-input-name.patch`
  source: https://github.com/ROCKNIX/distribution/blob/bcf3b5bc574990b96543484575b06f912153a715/projects/ROCKNIX/devices/SM8250/patches/linux/0015-touchscreen-edt-ft5x06-allow-to-override-input-name.patch
  upstream: https://lore.kernel.org/r/20260409-ft5x06-label-v1-1-21e8a9ae9a60@gmail.com
- `patches/7.4/tb322fc/0069-input-misc-add-konkr-sysbtn-MCU-system-buttons.patch`
  source: https://github.com/ROCKNIX/distribution/blob/024028b4f3fdd139ae1e575efb25914b8f76595d/projects/ROCKNIX/devices/SM8750/patches/linux/0069-input-misc-add-konkr-sysbtn-MCU-system-buttons.patch
  upstream: unknown
  notes: Updated to ROCKNIX #3089, which adds the MCU-rendered stick lighting effects (sysfs "effect": static/breath/rainbow) and fixes the PM notifier to replay the active lighting mode after resume instead of only the last static colour.
- `patches/7.4/tb322fc/1006-tty-serial-qcom-geni-mask-non-console-irq-on-suspend.patch`
  source: https://github.com/thorch-os/thorch/blob/2614a262d7de3f31bd47a0c92981461146663847/packages/linux-thorch/patches/0010-tty-serial-qcom-geni-mask-non-console-irq-on-suspend.patch
  upstream: unknown
  notes: Re-enables the IRQ when a suspend or resume step fails.
- `patches/7.4/tb322fc/0520-arm64-dts-qcom-sm8550-add-a-pcie-suspend-opp.patch`
  source: armada
  upstream: not submitted
  notes: Companion DT for 0513. `opp-hz` is synthetic and `opp-level` is omitted so the OPP can never be selected for a trained link by either match in `qcom_pcie_icc_opp_update()`. pcie1 is disabled in the SM8550 board DTS files that use this table and gets no suspend OPP.
- `patches/7.4/tb322fc/0038b-arm64-dts-qcom-sm8750-keep-the-A830-chip-id-0x44050000.patch`
  source: armada
  upstream: local
- `patches/7.4/tb322fc/0049c-drm-msm-a8xx-accept-the-A830-chip-id-0x44050000.patch`
  source: armada
  upstream: local
- `patches/7.4/tb322fc/0066-scsi-ufs-ufs-qcom-add-sm8750-compatible.patch`
  source: https://github.com/ROCKNIX/distribution/blob/bcf3b5bc574990b96543484575b06f912153a715/projects/ROCKNIX/devices/SM8750/patches/linux/0066-scsi-ufs-ufs-qcom-add-sm8750-compatible.patch
  upstream: unknown
- `patches/7.4/tb322fc/0532-hwmon-pwm-fan-optionally-run-the-fan-while-charging-in-s2idle.patch`
  source: armada
  upstream: local
- `patches/7.4/tb322fc/0145-dt-bindings-display-elden-nt36536-cphy.patch`
  source: https://github.com/h0cheung/tb322fc-linux-kernel/commit/6f97250ead155fc3b980856323e99a4623dae73d
  upstream: unknown
  notes: Add the 14-byte C-PHY timing override to the DSI PHY binding. Linux 7.4 supplies the panel binding.
- `patches/7.4/tb322fc/0147-power-sequencing-qcom-wcn-add-wcn7861-pmu.patch`
  source: https://github.com/h0cheung/tb322fc-linux-kernel/blob/6f97250ead155fc3b980856323e99a4623dae73d/drivers/power/sequencing/pwrseq-qcom-wcn.c
  upstream: unknown
  notes: Local adaptation of the tb322fc WCN7861 PMU provider. Adds a `qcom,wcn7861-pmu` platform-data entry and a 7861-only AOSS/PDC initialisation that runs before any supply or enable vote; votes seven external supplies by voltage range and load so the variable RPMh rails are not left at their floor. The existing WCN7860 path is untouched. Bounded scope: the reference's Bluetooth reset timing and its OL-CPR / QMI dynamic-map and mutex code are omitted. The msm PCIe endpoint waits on ldo9 until the 7861 PMU binds.
- `patches/7.4/tb322fc/0151-ASoC-codecs-add-aw88461-speaker-amplifier.patch`
  source: https://github.com/h0cheung/tb322fc-linux-kernel/commit/6f97250ead155fc3b980856323e99a4623dae73d
  upstream: unknown
  notes: Imported from the pinned tb322fc tree's `aw88461.c` blob `73f37c253963c0a59bfea499ae64168aaf002521` with its Kconfig/Makefile wiring; the original GPL-2.0-only notice and author attribution are retained. Each board supplies its own speaker tuning firmware; Armada's shared AudioReach and machine drivers are not replaced.
- `patches/7.4/tb322fc/0227-Bluetooth-qca-add-WCN7861-peripheral-setup.patch`
  source: https://github.com/h0cheung/tb322fc-linux-kernel/commit/dc7d14dc64c8d4f86220b30cd126b17d805c8474
  upstream: unknown
  notes: Retains GEEKiDoS's authorship. Ports the TB322FC WCN7861 peripheral firmware, NVM and TME-L initialization and its tag-27 IBS layout to the unified Bluetooth path while preserving the WCN7850/WCN7860 and configured-address paths. The header also references `ac6ae99d08b70ffad9c6733967e0ca8f52e1751d` in the same repository.
- `patches/7.4/tb322fc/0241-media-camss-add-sm8750-csid980-capture.patch`
  source: https://github.com/h0cheung/tb322fc-linux-kernel/commit/bf96c3d4048973298ede78487177c6f1b4f6bc0f
  upstream: not submitted (legacy CAMSS ABI)
  notes: SM8750 CSID980/VFE/PHY resources and RAW capture; retains original PHY delays and same-index routing without the extra SG-contiguity restriction. Gen5 addresses and independent PHY ABI are not reused.
- `patches/7.4/tb322fc/0242-media-i2c-add-y700-camera-sensors-and-vcm.patch`
  source: https://github.com/h0cheung/tb322fc-linux-kernel/commit/dc7d14dc64c8d4f86220b30cd126b17d805c8474
  upstream: not submitted (downstream port)
  notes: S5KJNS, GC08A8 and GT9764 drivers and bindings with Gen4 supply names and raw gain units. Register table provenance and outstanding image-processing scope are in [camera/SOURCES.md](../../../../../devices/lenovo-tb322fc/camera/SOURCES.md).
- `patches/7.4/tb322fc/0244-dt-bindings-sm8750-camera-interconnect-contract.patch`
  source: https://github.com/h0cheung/tb322fc-linux-kernel/commit/dc7d14dc64c8d4f86220b30cd126b17d805c8474 plus local ICC contract
  upstream: local (legacy CAMSS ABI)
  notes: The two consumed CAMSS throughput paths and separate SM8750 CAMCC provider floor. Patch 0250 preserves optional ICC properties on other boards.
- `patches/7.4/tb322fc/0263-remoteproc-qcom-manage-sm8750-soccp.patch`
  source: armada
  upstream: https://github.com/armada-os/armada/pull/723
  notes: Register SM8750 SoCCP through PAS ID 51 and retain its boot interconnect vote until the hardware reports D3 during suspend preparation.
- `patches/7.4/tb322fc/0264-arm64-dts-qcom-describe-sm8750-soccp.patch`
  source: armada
  upstream: https://github.com/armada-os/armada/pull/723
  notes: Describe the SoCCP, its SMP2P edge and D-state register. The board DTS enables the nodes for Elden and the staging service supplies the firmware from the tablet's stock modem partition.
- `patches/7.4/tb322fc/0265-pci-qcom-release-elden-suspend-floor-in-soccp-d3.patch`
  source: https://github.com/armada-os/armada/pull/723
  upstream: local
  notes: Drops Elden's PCIe DDR/LLCC suspend vote after link teardown and confirmed SoCCP D3. Retains the suspend operating point when either condition is unavailable.
- `patches/7.4/tb322fc/0266-clk-qcom-elden-power-off-pcie-gdscs.patch`
  source: https://github.com/armada-os/armada/pull/723
  upstream: local
  notes: Allows the Elden PCIe controller and PHY domains to power off during suspend so they do not require the suspend vote to exit retention. Other SM8750 boards retain their current domain states.
- `patches/7.4/tb322fc/eld-pci-qcom-retry-soccp-d3.patch`
  source: https://github.com/ArmadaOS-Freedom/armadaos-freedom/pull/379
  upstream: local
  notes: Log each mapped SoCCP suspend decision after programming the PCIe OPP. Set pcie_qcom.soccp_d3_retry=1 for a 10 ms s2idle retry budget on a valid non-D3 sample after link teardown. Preserve the floor on timeout or read error.
- `patches/7.4/tb322fc/eld-remoteproc-soccp-handshake.patch`
  source: https://github.com/OnePlusOSS/android_kernel_oneplus_sm8750/blob/6028f47faddaa27700f8dd3a1d83906ea8f27170/drivers/remoteproc/qcom_q6v5_pas.c#L1138-L1279
  upstream: local
  notes: Add manual, paired SoCCP wake and sleep requests with TCSR and SPARE checks and optional s2idle phase logging on Elden. See [debug procedure](../../../soccp-debug.md). No request is sent automatically.
