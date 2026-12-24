// SPDX-License-Identifier: GPL-2.0-or-later
(function install(hardwareAvailable, elden = false) {
  const host = globalThis;
  const system = host.SteamClient?.System;
  if (host.location.hostname !== 'steamloopback.host' ||
      typeof host.armadaAdaptiveBrightnessChanged !== 'function' ||
      typeof system?.Display?.SetBrightness !== 'function') {
    return false;
  }

  function findStore() {
    if (host.SystemStoragStore) return host.SystemStoragStore;
    // The singleton is otherwise created only once the user visits Settings.
    // Find its module without depending on a build-specific webpack ID.
    const chunks = host.webpackChunksteamui;
    if (!Array.isArray(chunks)) return undefined;
    let load;
    chunks.push([[Symbol('Armada adaptive brightness')], {}, require => { load = require; }]);
    chunks.pop();
    if (!load?.m) return undefined;
    const module = Object.keys(load.m)
      .find(id => String(load.m[id]).includes('window.SystemStoragStore='));
    if (module === undefined) return undefined;
    const storeClass = Object.values(load(module)).find(value =>
      typeof value?.Get === 'function' &&
      typeof value?.prototype?.SetDisplayAdaptiveBrightnessEnabled === 'function');
    return storeClass?.Get();
  }

  const store = findStore();
  if (typeof store?.OnSettingsChanged !== 'function' || !store.msgSettings ||
      !Number.isFinite(store.DisplayBrightness?.Value)) return false;

  host.ArmadaAdaptiveBrightness?.dispose();
  const settings = store.msgSettings;
  const availability = 'is_adaptive_brightness_available';
  const observable = Object.getOwnPropertySymbols(settings)
    .map(key => settings[key])
    .find(value => typeof value?.intercept_ === 'function' &&
      typeof value?.observe_ === 'function');
  if (!observable || typeof settings.is_display_brightness_available !== 'boolean' ||
      typeof settings.display_adaptive_brightness_enabled !== 'boolean') return false;

  let active = true;
  let lastState;
  let nativeAvailability = settings[availability];
  let publishing = false;
  const fadeIntervalMs = 40;
  const brightenPerSecond = elden ? 1 / 5 : 0.28;
  const dimPerSecond = elden ? 1 / 33 : 0.185;
  // TB322FC slider samples. Interpolate in Android's HLG
  // brightness space, since Steam already applies a nonlinear slider map.
  const sliders = [0, .12, .2, .25, .3, .35, .4, .45, .5, .55, .6, .7, .8, .9, .95, 1];
  const gamma = elden && [0, 92, 159, 223, 313, 440, 617, 867, 1217, 1386, 1578,
    2047, 2655, 3443, 3755, 4095].map(hlg);
  function hlg(raw) {
    const x = 12 * raw / 4095;
    return x <= 1 ? Math.sqrt(x) / 2 : 0.17883277 * Math.log(x - 0.28466892) + 0.55991073;
  }
  let fadeTimer;
  let fadeLevel;
  let fadeTarget;
  let lastTick;
  let confirmTimer;
  let pendingTarget;
  let confirmedTarget;

  function available() {
    return hardwareAvailable && settings.is_display_brightness_available === true;
  }

  function interpolate(x, from, to) {
    if (x <= from[0]) return to[0];
    for (let i = 1; i < from.length; i++) {
      if (x <= from[i]) {
        const t = (x - from[i - 1]) / (from[i] - from[i - 1]);
        return to[i - 1] + t * (to[i] - to[i - 1]);
      }
    }
    return to[to.length - 1];
  }
  const toGamma = value => elden ? interpolate(value, sliders, gamma) : value;
  const toSlider = value => elden ? interpolate(value, gamma, sliders) : value;

  function enabled() {
    return active && available() && settings.display_adaptive_brightness_enabled === true;
  }

  function stopFade() {
    clearTimeout(confirmTimer);
    confirmTimer = undefined;
    confirmedTarget = undefined;
    clearTimeout(fadeTimer);
    fadeTimer = undefined;
  }

  function advanceFade() {
    fadeTimer = undefined;
    if (!enabled()) return;

    const now = performance.now();
    // Bound the step even when a timer was delayed, for example by suspend.
    const elapsed = Math.min(now - lastTick, fadeIntervalMs * 1.5) / 1000;
    lastTick = now;
    const delta = fadeTarget - fadeLevel;
    const limit = (delta > 0 ? brightenPerSecond : dimPerSecond) * elapsed;
    fadeLevel = Math.abs(delta) <= limit ? fadeTarget : fadeLevel + Math.sign(delta) * limit;
    system.Display.SetBrightness(fadeLevel === fadeTarget ? confirmedTarget : toSlider(fadeLevel));
    if (fadeLevel !== fadeTarget) {
      fadeTimer = setTimeout(advanceFade, fadeIntervalMs);
    }
  }

  function beginFade(value) {
    confirmedTarget = value;
    fadeTarget = toGamma(value);
    if (fadeTimer !== undefined) return;
    fadeLevel = toGamma(store.DisplayBrightness.Value);
    if (fadeLevel === fadeTarget) return;
    lastTick = performance.now();
    fadeTimer = setTimeout(advanceFade, fadeIntervalMs);
  }

  function confirmChange(value) {
    const base = confirmedTarget ?? store.DisplayBrightness.Value;
    const direction = Math.sign(value - base);
    if (confirmTimer !== undefined && Math.abs(value - base) >= 0.02 &&
        Math.sign(pendingTarget - base) === direction) {
      pendingTarget = value;
      return;
    }
    clearTimeout(confirmTimer);
    confirmTimer = undefined;
    if (Math.abs(value - base) < 0.02) return;
    pendingTarget = value;
    confirmTimer = setTimeout(() => {
      confirmTimer = undefined;
      if (enabled()) beginFade(pendingTarget);
    }, direction > 0 ? 2000 : 3000);
  }

  function publishAvailability(value) {
    // Steam's settings message defines is_adaptive_brightness_available
    // as protobuf field 6 (boolean). Use Steam's own action to update the UI.
    publishing = true;
    try {
      store.OnSettingsChanged(Uint8Array.of(6 << 3, Number(value)));
    } finally {
      publishing = false;
    }
  }

  function update() {
    if (!active) return;
    if (settings[availability] !== available()) {
      publishAvailability(available());
    }
    const state = enabled() ? 'on' : 'off';
    if (state === 'off') stopFade();
    if (lastState !== state) {
      host.armadaAdaptiveBrightnessChanged(state);
      lastState = state;
    }
  }

  // Steam republishes native availability when it saves a preference. Let
  // MobX keep the same observable property and intercept writes to that field.
  const stopIntercept = observable.intercept_(change => {
    if (change.name !== availability) return change;
    if (!publishing) nativeAvailability = change.newValue;
    return { ...change, newValue: available() };
  });
  const stopObserve = observable.observe_(change => {
    if (change.name === 'display_adaptive_brightness_enabled' ||
        change.name === 'is_display_brightness_available') {
      queueMicrotask(update);
    }
  });
  host.ArmadaAdaptiveBrightness = {
    setAvailable(value) {
      hardwareAvailable = value;
      update();
    },
    setBrightness(value) {
      if (!enabled() || !Number.isFinite(value)) return;
      const target = Math.max(0, Math.min(1, value));
      if (elden) confirmChange(target);
      else beginFade(target);
    },
    dispose() {
      active = false;
      stopFade();
      stopObserve();
      stopIntercept();
      publishAvailability(nativeAvailability === true);
      delete host.ArmadaAdaptiveBrightness;
    },
  };
  update();
  return true;
})
