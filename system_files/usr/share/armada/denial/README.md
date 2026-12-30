# Denial Mobile on Lenovo Y700 Wuji

The standard image bundles Denial Mobile. On the Lenovo TB324ZC with the native DVT2 panel, open Freedom Control → Settings → Desktop mode, choose Denial Mobile, then use Steam's Switch to Desktop. The selection does not change the startup mode. Return to Game Mode ends the desktop session. Both Plasma choices remain available.

Switching from the active, unlocked local Game Mode session opens Denial without a second password prompt. This handoff works once and expires after 90 seconds. Starting directly in Denial via automatic login still locks the desktop.

On Wuji, the display turns off after three minutes of inactivity by default. Turning off the display leaves the session unlocked, so anyone can wake it and use it. Lock the session before leaving the tablet unattended or enable automatic locking in Denial's power settings. Saved user preferences and an administrator's Denial settings file take precedence over these defaults.

Use **Restart Denial** to restart the compositor inside the current login. The launcher checks the lock state again and keeps the desktop unlocked only if the same local Denial session is still active and unlocked. If a full logout is needed, return to Game Mode and use Steam's **Switch to Desktop**.

At boot, the board and panel checks expose only the Armada session in the local Wayland session directory. Other boards keep their original choices. The separate Wuji launcher uses the pinned compositor for the internal panel; the generic upstream executable is unchanged. A local build can opt out with `ARMADA_DENIAL_MOBILE=0 just build armada local-no-denial`. It cannot be used as the standard four-model installation package.

Denial Mobile uses the existing Freedom DRM, Mesa, touch, audio and network services. Its initial profile is 165 Hz at 1.75× scale. It composites the full frame to keep lock-screen controls visible. The Wuji compositor sends that frame to the DPU for primary-plane rotation on the built-in panel. A held touch on the awake screen counts as activity until release. Screen auto-rotation depends on the sensor support available on the device.

When the system has no message locale and Steam uses Chinese, Denial starts in Simplified Chinese. Denial's own language preference can override this default. Its Fcitx5 profile offers Pinyin and the US keyboard without changing Steam or Plasma preferences. Denial does not use the external input method in password or PIN fields.

Denial's mobile-data toggle does not replace the Armada Mobile plugin's APN, SIM and network failover settings.

The pinned `denial` and `denial-flutter-engine` packages are distributed separately by their upstream. See [the corresponding Denial source](https://github.com/denialwm/denial/tree/v0.7.14), [Flutter engine build information](https://github.com/denialwm/denial/tree/v0.7.14/prebuilt/flutter-engine/linux-arm64-release), and the notices installed under `/usr/share/licenses/`. The Denial name identifies the upstream desktop and does not imply an official Denial device port.
