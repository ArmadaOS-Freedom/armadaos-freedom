# Patches

Patches applied on top of BASE.env. Each entry's `source` is an upstream URL pinned
to a commit, or `armada` if it's original; a URL source with no `notes` is verbatim.
`notes` mean the file was modified.

- `patches/0001-steamcompmgr-fallback-appid-focus.patch`
  source: armada
- `patches/0002-drm-synthesize-edid-for-edidless-internal-panels.patch`
  source: armada
- `patches/0003-drm-support-known-display-profiles-for-edidless-panels.patch`
  source: armada
- `patches/0004-drm-compose-gamma22-hdr-without-hardware-color-management.patch`
  source: armada
- `patches/0005-wsi-filter-hdr-formats-by-underlying-support.patch`
  source: armada
- `patches/0006-color-scale-sdr-white-on-gamma22-hdr-output.patch`
  source: armada
- `patches/0007-expose-client-sampleable-formats.patch`
  source: armada
- `patches/0009-main-add-opt-in-force-vulkan-realtime.patch`
  source: armada
- `patches/0010-color-fall-back-to-app-hdr-metadata-for-tonemapping.patch`
  source: armada
- `patches/0011-wlserver-implement-drm-lease-v1.patch`
  source: armada
- `patches/0012-wsi-layer-pass-through-display-surface-swapchains.patch`
  source: armada
- `patches/0013-feat-drm-run-a-compositor-from-the-leased-output.patch`
  source: armada
- `patches/0014-wlserver-always-swallow-ignored-touch-device.patch`
  source: armada
- `patches/0015-drm-blank-leased-connector-on-release.patch`
  source: armada
- `patches/0016-drm-let-a-socket-lease-holder-yield-to-protocol-clients.patch`
  source: armada
- `patches/0017-drm-sdr-color-management-through-dpu-output-luts.patch`
  source: armada
- `patches/0018-steamcompmgr-arm64-virtual-white.patch`
  source: armada
- `patches/0019-color-p3-red-is-wide-gamut.patch`
  source: armada
- `patches/0020-libliftoff-fix-multiple-primary-plane-stacking.patch`
  source: armada
- `patches/0021-drm-per-plane-color-management-through-msm-plane-color-pipelines.patch`
  source: armada
- `patches/0022-mangoapp-keep-a-lease-client-off-the-shared-queue.patch`
  source: armada
- `patches/0023-drm-power-down-an-idle-lease-companion-output.patch`
  source: armada
- `patches/0024-steamcompmgr-report-wayland-windows-to-steam.patch`
  source: armada
- `patches/0025-wlserver-pass-touch-through-to-native-wayland-windows.patch`
  source: armada
- `patches/0026-upscale-use-sgsr-for-sdr-fsr-requests.patch`
  source: armada

- `patches/0028-drm-collect-refresh-rates-without-edid.patch`
  source: armadaos-freedom (TB323FU adaptation)
  Empty EDID still reaches the existing device profile lookup; rates-only profiles use the kernel's modes. Unknown profiles retain real-mode fallback.

- `patches/0033-wlserver-only-take-an-edge-swipe-that-starts-at-the-edge.patch`
  source: https://github.com/armada-os/armada/blob/310c011470319aa40d264a10db855a7056842db5/packages/gamescope/patches/0028-wlserver-only-take-an-edge-swipe-that-starts-at-the-edge.patch
  PR: https://github.com/armada-os/armada/pull/665
  Original 0028 renumbered to 0033 only; body unchanged. Scope: an edge swipe must start at the edge.

- `patches/0032-steamcompmgr-use-the-exact-rate-for-refresh-only-requests.patch`
  source: https://github.com/armada-os/armada/blob/4b8294632bd5e66ef057cc69b8f5c19fa6a2e0a8/packages/gamescope/patches/0032-steamcompmgr-use-the-exact-rate-for-refresh-only-requests.patch

- `patches/0034-edid-clamp-synthetic-pixel-clock-above-the-dtd-limit.patch`
  source: https://github.com/enij90/armada-tb321fu/commit/8d4b5530ab8afbc41d35e6577fa91e77ee872c3a
  notes: Rebased to the PR665 + Y705 tree; the two production hunks are only relocated, and the Y700 mode-list test expectation is adapted. EDID DTD metadata clamps pixel clocks above 655.35 MHz while preserving geometry; the actual scanout modes remain the kernel modes. This does NOT fix physical 165 Hz, change panel clocks, or fix the 90 Hz physical corruption. No new tests or physical fixes are claimed.
  The patch header's "not executed" statement dates from artifact generation. The unchanged patch was subsequently built in the ARM64 RPM; 17 related tests / 113 assertions passed. This sync verifies it against that RPM's source package and reuses the recorded build results. See the TB323FU status record for device acceptance and remaining issues.

- `patches/0035-wlserver-associate-spi-touchscreens-with-internal-display.patch`
  source: armada
  The connector heuristic only mapped i2c to the internal connector and usb to the external one. An SPI digitizer (TB322FC: input -> spi -> spi_master -> platform) matched neither, so touch stayed unassociated and skipped the connector's orientation transform. spi is now handled like i2c. No angle is hardcoded; calibration, DPI, kernel, UI, Steam arguments and the USB path are unchanged. Not built or device-tested here.

- `patches/0037-fifo-display-identity-hud.patch`
  source: https://github.com/mydanyi/armada-danyi-build/blob/ec6055d92099c616ff76cad8d34cd60514d9b036/packages/gamescope/patches/0029-personal-fifo-display-identity-hud.patch
  notes: Binds displayed DRM frames to the base/app identity and publishes the HUD wire layout used by the receiver. Gamescope 3.17 supplies the FIFO queue and selection logic.

- `patches/0038-steamcompmgr-steamui-refresh-ceiling.patch`
  source: armada
  notes: Optional maximum 60 Hz / 60 FPS refresh ceiling for the Steam main UI on a supported internal display. Lower refresh rates already in effect are kept, and idle rendering stays event-driven with no forced redraws. Game FPS limits are preserved, and the current game's refresh policy is restored when game focus returns.

- `patches/0039-wlserver-allow-in-game-touch-gestures.patch`
  source: armada
  notes: The in-game swipe setting defaults on and remains subordinate to the master setting. Every click mode except Disabled supports edge swipes; the Steam UI remains independent of the in-game setting. Menu keys are delivered directly to Steam's X11 focus window so XTest/libei cannot route them to the game. Menu delivery waits for all touch contacts to finish and a short release grace, preserving native game touch across menu transitions. Regressions: `python3 tests/test_in_game_swipes.py` and `python3 tests/test_steam_menu_dispatch.py` (requires Xvfb and X11/XTest development libraries).

- `patches/0042-steamcompmgr-skip-redundant-steam-placeholder.patch`
  source: armadaos-freedom
  notes: Avoids reserving or drawing a transparent Steam placeholder when a visible external overlay already exists. Real Steam menus and the no-overlay fallback are preserved. This removes a redundant plane that can force GPU composition on rotated outputs. Regression: `python3 tests/test_steam_overlay_placeholder.py` in the patched source tree.

- `patches/0043-drm-mirror-internal-screen-sleep-to-the-lease-companion.patch`
  source: armada
  notes: Steam sleeps the internal panel through `gamescope_control`, which only reaches the broker, so a lease companion's panel stayed lit during low-power downloads and suspend. The broker now forwards its internal screen sleep state over the lease socket, including to a companion that connects while it is already asleep. Locally fixed on top of upstream: reconnect replay uses a mutex-protected cached state; failed Sleep/Wake sends shut down the socket so the companion can reconnect; a separate atomic companion override sleeps both internal and external leased connectors without overwriting their independent screen settings. Original upstream 0029 renumbered to 0043 with these fixes.

- `patches/0040-wlserver-follow-virtual-touch-orientation.patch`
  source: armada
  notes: A touch device tagged by the TB323FU udev rule carries a fixed desktop calibration, so its coordinates reach Gamescope already mapped for the unrotated desktop. Tagged touches on the virtual panel now undo that calibration once per event before the connector's output rotation is applied. Detection by real SPI/I2C/USB bus is unchanged, and the calibration matrix itself is still applied by libinput. Regression: `GAMESCOPE_SOURCE_DIR=/path/to/patched/gamescope python3 tests/gamescope-touch-orientation-test.py`.

- `patches/0044-steamcompmgr-freedom-touch-overlay.patch`
  source: armadaos-freedom
  notes: Gives the window carrying `ARMADA_VIRTUAL_TRACKPADS_OVERLAY` its own compositor plane: `isArmadaOverlay` is tracked like an overlay window (own atom, focus slot, opacity and zpos handling, reserved layer, no appID, no decoration) and painted from `paint_all` before the input focus window. Steam notification/external overlay handling, physical touch and other patches are unaffected.

- `patches/0045-steamcompmgr-freedom-touch-placeholder.patch`
  source: armadaos-freedom
  notes: Extends the transparent Steam placeholder suppression to a visible Freedom Touch overlay; real Steam menus, the no-overlay fallback and normal layer reservations are kept.

- `patches/0047-wlserver-associate-normal-virtual-touch-with-internal-panel.patch`
  source: armada
  notes: Extends 0040 to a virtual touch device on a natively landscape panel. A device tagged `GAMESCOPE_TOUCH_CALIBRATION=normal` (the TB710FU pen-as-touch bridge, `99-armada-tb710fu-pen-touch.rules`) is associated with the internal panel like the real SPI touchscreen, without any calibration undo, so a Game Mode orientation override rotates the pen together with the picture. Real buses, untagged devices and the `right` tag are unchanged. Regression: `GAMESCOPE_SOURCE_DIR=/path/to/patched/gamescope python3 tests/gamescope-touch-orientation-test.py`.

- `patches/0048-wlserver-add-rotate-display-command.patch`
  source: armada
  notes: Adds the `rotate_display` console command (`gamescopectl rotate_display normal|left|right|upsidedown`), which rotates the internal display at runtime through the existing `gamescope_control.rotate_display` handler (orientation, mode/EDID update and touch mapping unchanged). Lets `armada-gamemode-autorotate` follow the accelerometer with the shipped gamescopectl.

- `patches/0049-wayland-move-cursor-for-host-pointer-motion.patch`
  source: https://github.com/armada-os/armada/blob/40673a1e/packages/gamescope/patches/0035-wayland-move-cursor-for-host-pointer-motion.patch

- `patches/0050-wayland-forward-touchpad-scrolling.patch`
  source: https://github.com/armada-os/armada/blob/40673a1e/packages/gamescope/patches/0036-wayland-forward-touchpad-scrolling.patch

- `patches/0051-wlserver-restore-steam-ui-touch-passthrough.patch`
  source: armadaos-freedom
  notes: Sessions launched with native touch deliver new contacts directly to Steam Big Picture when it regains input focus with the game's left-click mode still active. Games keep their selected click mode. Regression coverage is in `tests/test_in_game_swipes.py` in the patched Gamescope source tree.
