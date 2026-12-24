# Steam adaptive brightness on TB322FC

The Steam slider is nonlinear. At 50% it produced 1217 out of 4095
backlight steps on the test tablet. Passing an Android backlight fraction
directly to Steam would make the display too dim.

## Calibration

The reference was the TB322FC Android 16 build
`TB322FC_CN_OPEN_USER_Q00041.1_W_ZUXOS_1.5.10.259_ST_260611`.

1. Pair `config_autoBrightnessLevels` (prepend 0 lux) with
   `config_autoBrightnessDisplayValuesNits` in
   `/product/overlay/LgsiFrameworksOverlay.apk`.
2. Invert the linear `screenBrightnessMap` in the four identical
   `/vendor/etc/displayconfig/display_id_*.xml` files and scale to 4095.
   Use this as a reference. The active Android display ID, runtime overlay
   priority and actual luminance have not been independently measured.
3. With idle dimming inactive, sample Steam's slider and read the panel
   brightness from sysfs. Interpolate the inverse of those readings to
   get baseline slider targets. The last baseline point is 90% (3443/4095).
4. Interpolate linearly in lux, then multiply the baseline slider target
   by 1.05 for TB322FC. Apply another 5% to that result from 100 to
   3000 lux. This extra gain rises linearly from zero at 30 lux and
   falls back to zero at 5000 lux. The range stays 22.68% to 94.5%. At the
   upper end this can exceed the Android XML's 0.85 backlight transition.
   The helper only adjusts the Steam slider and does not request HBM.
   The service needs no Android files at runtime.

## Transition timing

On Elden, apply the 2 percentage point deadband to the last confirmed
target. Require 2 seconds above it or 3 seconds below it, using the
brightening and darkening delays from the Lenovo overlay. Keep the latest
sample during that interval. Returning to the deadband cancels the change.
Changing direction starts a fresh interval. Losing the sensor or switching
off adaptive brightness cancels both the timer and any ongoing fade.

The measured Steam slider samples are converted to HLG using normalized
backlight values. Interpolate in that space, then invert the mapping for
each Steam write. The 5 s rise and 33 s fall are full-range references
from the ZUI RampAnimator, applied here as constant perceptual speeds.
A change of 0.1 in HLG therefore takes about 0.5 s up or 3.3 s down after
confirmation. This approximates the vendor behavior without reproducing
all of its mode switches. Other boards keep the previous slider fade.

## Baseline measurements before the 5% adjustment

The final column was read back at each slider setting on TB322FC. It
measures the software backlight command, not emitted nits. The first two
columns are reference inputs, not a sweep with a calibrated light source.

| Ambient lux | Android target (nits) | Steam (%) | Backlight / 4095 |
| ---: | ---: | ---: | ---: |
| 0–5 | 8 | 21.6 | 177 |
| 15 | 30 | 34.2 | 416 |
| 30 | 70 | 41.0 | 661 |
| 100 | 100 | 43.7 | 794 |
| 180 | 120 | 45.4 | 891 |
| 400 | 150 | 47.3 | 1013 |
| 550 | 180 | 48.8 | 1122 |
| 1000 | 210 | 50.1 | 1220 |
| 1500 | 270 | 54.7 | 1375 |
| 2000 | 340 | 58.7 | 1526 |
| 2500 | 420 | 62.2 | 1671 |
| 3000 | 480 | 64.5 | 1774 |
| 4000 | 650 | 70.5 | 2074 |
| 5000 | 690 | 80.5 | 2690 |
| 8000 | 715 | 85.5 | 3063 |
| 10000+ | 750 | 90.0 | 3443 |
