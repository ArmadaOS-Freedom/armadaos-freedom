# Lenovo Y700 Wuji DVT2 (TB324ZC)

The shared kernel package builds the RM693A0 panel, GT9976N SPI touch,
AW88480 amplifiers and modem support together. `rm693a0-dvt2.dtb` is a
panel-only extract from the stock DVT2 tree, not a bootable device tree.
The extractor checks wiring, timings and DCS sequences for 60, 120, 144
and 165 Hz. The generated header stays in the module build directory.
To reproduce the kernel build directly from the repository root:

```sh
KERNEL_OVERLAYS='wuji-dvt2 wuji-dvt2-cellular' \
    WUJI_STOCK_DTB="$PWD/packages/kernel/overlays/wuji-dvt2/rm693a0-dvt2.dtb" \
    WUJI_AW88480_SOURCE=/path/to/AW882XX_Driver_Qcom_Android_V2.0.13.zip \
    bash packages/kernel/scripts/build-kernel.sh
```

`build_files/edl-devices.json` selects the kernel-built DVT2 device tree for
TB324ZC. The image, initramfs, update manifest and signed ARMADA_BOOT seed
use that same profile. The normal boot follows the graphical default. The
universal package supports installation, but not offline upgrade, on Wuji.

The DVT2 touch node `lenovo,tb324zc-gt9976n` uses the native Wuji SPI driver.
It decodes the verified GT9976N THP4 mutual grid and registers a 10-slot input
screen. The panel's DRM enable/disable transitions and system PM callbacks stop
sampling and release all contacts when the display goes off. On resume, an
already detected touch must lift before new touches are accepted. The driver
neither writes controller registers/firmware nor requires Android libraries.
Pen, pen wake and tap-to-wake are not implemented by this driver.

The THP framing and polarity come from the Android .262 B AFE/TSA analysis
and TB324ZC captures. The TX-major arrangement and line noise are documented
in the same-device [public Wuji port](https://github.com/ixame/wuji/blob/a265cd91e8c7e2fa91e17a23e35970b850ce392b/package/TouchProbe.cpp#L525-L618).
[The Android kernel reconstruction](https://github.com/Lenovo-SM8850/android_kernel_lenovo_sm8850-modules/blob/6b6be245e5517584981f272decf1c7fbb4bcd7cb/lenovo/touch/gt9976n_thp/gt9976n_thp_core.c#L676-L742)
confirms panel sequencing; no Android module or tracking code is imported.

To compare calibration and contact counts against an existing device capture:

```sh
src=packages/kernel/overlays/wuji-dvt2/modules
cc -O2 -I "$src" tests/wuji-thp-replay.c "$src/wuji-gt9976n-thp.c" -o /tmp/wuji-thp-replay
/tmp/wuji-thp-replay /path/to/capture.raw
```

Older signed DTBs using `lenovo,tb324zc-gt9976n-thp` still use the old
bridge when the optional `wuji_touch_decoder` and owner-supplied matching
stock runtime archive are present. Do not install them for the native DTB.

For the AW88480 amplifier module, use Awinic's
[AW882XX V2.0.13 source archive](https://doc.awinic.com/soft/20260922092610408/AW882XX_Driver_Qcom_Android_V2.0.13.zip).
The build checks the archive digest and applies the Wuji driver patch.

The [stock firmware bundles](../../../../devices/lenovo-tb324zc/firmware/README.md)
are verified before installation. Normal CI needs no private firmware input.
For modem startup and service ordering see the
[TB324ZC cellular build notes](../../../../devices/lenovo-tb324zc/cellular/README.md).
