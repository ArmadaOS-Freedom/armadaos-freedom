// SPDX-License-Identifier: GPL-2.0-or-later
(function install(hardwareAvailable) {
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
  const brightenPerSecond = 0.28;
  const dimPerSecond = 0.185;
  let fadeTimer;
  let fadeLevel;
  let fadeTarget;
  let lastTick;

  function available() {
    return hardwareAvailable && settings.is_display_brightness_available === true;
  }

  function enabled() {
    return active && available() && settings.display_adaptive_brightness_enabled === true;
  }

  function stopFade() {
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
    system.Display.SetBrightness(fadeLevel);
    if (fadeLevel !== fadeTarget) {
      fadeTimer = setTimeout(advanceFade, fadeIntervalMs);
    }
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
      fadeTarget = Math.max(0, Math.min(1, value));
      if (fadeTimer !== undefined) return;

      fadeLevel = store.DisplayBrightness.Value;
      if (fadeLevel === fadeTarget) return;
      lastTick = performance.now();
      fadeTimer = setTimeout(advanceFade, fadeIntervalMs);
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
