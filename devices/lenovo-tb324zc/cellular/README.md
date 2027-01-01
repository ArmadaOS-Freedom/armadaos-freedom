# TB324ZC DVT2 cellular

Build the native DVT2 kernel with both `wuji-dvt2` and
`wuji-dvt2-cellular` in `KERNEL_OVERLAYS`. Use the stock DTB and speaker
driver inputs described in the [DVT2 build notes](../../../packages/kernel/overlays/wuji-dvt2/README.md).

The universal image includes these components. Only a `lenovo,wuji` device
with the modem node starts the board services:

- The audited matching stock MPSS, modem DTB, IPA firmware, OEM and
  carrier configuration. Preserve their relative paths under
  `/usr/lib/firmware/qcom/kaanapali/Lenovo/wuji/`. The image installs
  [the pinned bundle](../firmware/README.md) at that exact path.
- QRTR tools, RMTFS, tqftpserv, a QRTR-capable libqmi, and matching
  NetworkManager and NetworkManager WWAN packages. `modemmanager/build.sh`
  rebuilds ModemManager and ModemManager-glib together from Fedora 44's
  pinned SRPM with the primary SIM and netlink completion patches.
- Stage this directory's `system_files/` into the device image.
  Enable `armada-wuji-cellular.service` and mask the stock
  `rmtfs.service`, `rmtfs-dir.service`, `tqftpserv.service` and
  `tqftpserv-populate-readwrite.service`. Omit IPA from the initramfs
  so the device service can load it after modem discovery.

The helper reads the four stock partitions without opening them for writing.
RMTFS serves their temporary copies read-only from `/run`. The modem firmware
bundle does not contain that device-specific data.
