# Lenovo Y700 Wuji DVT2 (TB324ZC)

Build the native RM693A0 panel and GT9976N SPI module with the unified
kernel. The panel module needs a merged stock DVT2 DTB. The
extractor checks the board wiring, timing and DCS tables against the
validated profile. Keep the input DTB and generated header in private
build storage.

```sh
KERNEL_OVERLAYS=wuji-dvt2 WUJI_STOCK_DTB=/path/to/merged-stock.dtb \
    WUJI_AW88480_SOURCE=/path/to/AW882XX_Driver_Qcom_Android_V2.0.13.zip \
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

For the AW88480 amplifier module, use Awinic's
[AW882XX V2.0.13 source archive](https://doc.awinic.com/soft/20260922092610408/AW882XX_Driver_Qcom_Android_V2.0.13.zip).
The build checks the archive digest and applies the Wuji driver patch.

To enable the speakers in the system image, recover the firmware files
listed in [the manifest](../../../../build_files/wuji-audio-firmware.manifest)
from the matching stock system. Create an uncompressed tar with those
files at its root. Pass it as the `wuji_audio_firmware` build secret and set
the `WUJI_AUDIO_FIRMWARE_SHA256` build argument to the tar's SHA-256.
The image build checks each file before installing the bundle.

For a TB324ZC-only image with the optional modem support, see the
[TB324ZC cellular build notes](../../../../devices/lenovo-tb324zc/cellular/README.md).
