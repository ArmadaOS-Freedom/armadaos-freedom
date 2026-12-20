# Lenovo Y700 Wuji DVT2 (TB324ZC)

Build the native 60 Hz RM693A0 panel and GT9976N SPI module with the
unified kernel. The panel module needs a merged stock DVT2 DTB. The
extractor checks the board wiring, timing and DCS tables against the
validated profile. Keep the input DTB and generated header in private
build storage.

```sh
KERNEL_OVERLAYS=wuji-dvt2 WUJI_STOCK_DTB=/path/to/merged-stock.dtb \
    bash packages/kernel/scripts/build-kernel.sh
```

Use `devices/lenovo-tb324zc/boot/dvt2-edl-config.py` with
`build_files/edl-devices.json` to generate the DVT2 build configuration.
Include the matching Wuji ZAP firmware from the local device backup in the
system image and initramfs. Build the TB324ZC package with the existing
signed ARMADA_BOOT workflow and the generated configuration.

For touch, run `devices/lenovo-tb324zc/touch/build-decoder.sh` with the
matching stock Bionic runtime archive, the Android NDK r27c toolchain
`bin` directory and an output path. Pass the result to the system image
build as the optional `wuji_touch_decoder` build secret. Install the
validated runtime archive at
`/var/lib/armada/wuji-touch/stock-runtime.tar.gz`, owned by root with mode
0600. The bridge starts on a normal DVT2 graphical boot when both inputs
are present. It uses the archive from the tested Android .262 B profile
and keeps the decoder in a separate mount, PID and network namespace.
