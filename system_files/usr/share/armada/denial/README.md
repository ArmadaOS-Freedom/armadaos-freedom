# Denial Mobile on Lenovo Y700 Wuji

The experimental `ARMADA_DENIAL_MOBILE=1 just build armada wuji-denial-preview` installs Denial Mobile for the Lenovo TB324ZC DVT2 native panel. Before building, place the verified companion package at `denial-inputs/armada-denial-wuji-0.7.10-1.aarch64.rpm` and use a Freedom Control revision that reads the desktop options from Freedom. Steam Game Mode, Plasma Desktop and Plasma Mobile remain installed. The choice of desktop does not change the choice of startup mode.

Denial Mobile uses the existing Freedom DRM, Mesa, touch, audio and network services. Its initial profile is 120 Hz at 1.75× scale. It composites the full frame to keep lock-screen controls visible. The Wuji compositor sends that frame to the DPU for primary-plane rotation on the built-in panel. A held touch on the awake screen counts as activity until release. Screen auto-rotation depends on the sensor support available on the device.

When the system has no message locale and Steam uses Chinese, Denial starts in Simplified Chinese. Denial's own language preference can override this default. Its Fcitx5 profile offers Pinyin and the US keyboard without changing Steam or Plasma preferences. Denial does not use the external input method in password or PIN fields.

Denial's mobile-data toggle does not replace the Armada Mobile plugin's APN, SIM and network failover settings.

The pinned `denial` and `denial-flutter-engine` packages are distributed separately by their upstream. See [the corresponding Denial source](https://github.com/denialwm/denial/tree/v0.7.10), [Flutter engine build information](https://github.com/denialwm/denial/tree/v0.7.10/prebuilt/flutter-engine/linux-arm64-release), and the notices installed under `/usr/share/licenses/`. The Denial name identifies the upstream desktop and does not imply an official Denial device port.
