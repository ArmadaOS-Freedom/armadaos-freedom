# TB324ZC DVT2 cellular

Build the native DVT2 kernel with both `wuji-dvt2` and
`wuji-dvt2-cellular` in `KERNEL_OVERLAYS`. Use the stock DTB and speaker
driver inputs described in the [DVT2 build notes](../../../packages/kernel/overlays/wuji-dvt2/README.md).

Use these inputs for the TB324ZC-only system image:

- The audited matching stock MPSS, modem DTB, IPA firmware, OEM and
  carrier configuration. Preserve their relative paths under
  `/usr/lib/firmware/qcom/kaanapali/Lenovo/wuji/`. Supply firmware as
  local build inputs.
- QRTR tools, RMTFS, tqftpserv, a QRTR-capable libqmi, and matching
  NetworkManager and NetworkManager WWAN packages. Build ModemManager and
  ModemManager-glib together with the patches in `modemmanager/`.
- Stage this directory's `system_files/` into the device image.
  Enable `armada-wuji-cellular.service` and mask the stock
  `rmtfs.service`, `rmtfs-dir.service`, `tqftpserv.service` and
  `tqftpserv-populate-readwrite.service`. Omit IPA from the initramfs
  so the device service can load it after modem discovery.

RMTFS takes a per-boot copy of the device's modem filesystem into
`/run` and opens it read-only. Use the existing TB324ZC signed image
and ARMADA_BOOT workflow for the finished image.
