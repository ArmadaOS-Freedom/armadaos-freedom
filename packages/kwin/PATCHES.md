# Patches

Patches applied on top of BASE.env. Each entry's `source` is an upstream URL pinned
to a commit, or `armada` if it's original; a URL source with no `notes` is verbatim.
`notes` mean the file was modified.

- `patches/0001-input-panel-allow-configuring-output-by-env.patch`
  source: armada
- `patches/0002-x11-windowed-select-touch-events.patch`
  source: armada
- `patches/0003-tb323fu-temporary-video-refresh.patch`
  source: armada
- `patches/0004-tb323fu-hold-rotation-until-sensor-reading.patch`
  source: https://github.com/bobsixsixsix-boop/Y700-Next/blob/c7c2b16381164e81e3abfc7f0860e949818f48f4/linux/display/rotsync/y700-keeprot.c
  notes: Keep the active transform inside KWin on a single TB323FU output while the sensor reading is undefined.
- `patches/0005-allow-explicit-window-quick-tiling.patch`
  source: armada
