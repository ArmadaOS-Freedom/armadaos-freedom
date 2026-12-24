// SPDX-License-Identifier: GPL-2.0-or-later
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { setImmediate } = require('node:timers/promises');
const vm = require('node:vm');

const source = readFileSync(join(__dirname,
  '../system_files/usr/share/armada/steam-adaptive-brightness.js'), 'utf8');

async function test() {
  const capabilities = {
    is_adaptive_brightness_available: false,
    is_display_brightness_available: true,
    display_adaptive_brightness_enabled: false,
  };
  const observableKey = Symbol('observable');
  let interceptor, observer;
  capabilities[observableKey] = {
    intercept_(fn) { interceptor = fn; return () => { interceptor = undefined; }; },
    observe_(fn) { observer = fn; return () => { observer = undefined; }; },
  };
  const settings = new Proxy(capabilities, {
    set(target, name, value) {
      let change = { name, newValue: value };
      if (interceptor) change = interceptor(change);
      if (target[name] !== change.newValue) {
        target[name] = change.newValue;
        observer?.(change);
      }
      return true;
    },
  });

  const states = [];
  const backlight = [];
  const displayBrightness = { Value: 0.3 };
  const timers = new Map();
  let now = 0;
  let nextTimer = 0;
  const context = vm.createContext({
    location: { hostname: 'steamloopback.host' },
    queueMicrotask,
    performance: { now: () => now },
    setTimeout(callback, delay) {
      timers.set(++nextTimer, { callback, due: now + delay });
      return nextTimer;
    },
    clearTimeout(id) { timers.delete(id); },
    armadaAdaptiveBrightnessChanged(state) { states.push(state); },
    SteamClient: { System: { Display: { SetBrightness(value) {
      displayBrightness.Value = value;
      backlight.push(value);
    } } } },
    SystemStoragStore: {
      msgSettings: settings,
      DisplayBrightness: displayBrightness,
      OnSettingsChanged(bytes) {
        assert.equal(bytes[0], 6 << 3);
        settings.is_adaptive_brightness_available = Boolean(bytes[1]);
      },
    },
  });

  function tick(elapsed = 40) {
    now += elapsed;
    for (const [id, { callback, due }] of [...timers]) {
      if (due <= now) {
        timers.delete(id);
        callback();
      }
    }
  }
  assert.equal(vm.runInContext(`(${source})(true)`, context), true);
  assert.equal(settings.is_adaptive_brightness_available, true);
  assert.deepEqual(states, ['off']);

  // Steam sends its native availability again when it saves the preference.
  settings.is_adaptive_brightness_available = false;
  settings.display_adaptive_brightness_enabled = true;
  await setImmediate();
  assert.equal(settings.is_adaptive_brightness_available, true);
  assert.deepEqual(states, ['off', 'on']);
  context.ArmadaAdaptiveBrightness.setBrightness(0.6);
  assert.deepEqual(backlight, []);
  tick();
  assert.ok(displayBrightness.Value > 0.3 && displayBrightness.Value < 0.312);
  const beforeDelay = displayBrightness.Value;
  tick(5000);
  assert.ok(displayBrightness.Value - beforeDelay < 0.02);

  // A new sensor target reverses the fade from its current level.
  const beforeDim = displayBrightness.Value;
  context.ArmadaAdaptiveBrightness.setBrightness(0.2);
  assert.equal(timers.size, 1);
  tick();
  assert.ok(displayBrightness.Value < beforeDim && displayBrightness.Value > beforeDim - 0.008);

  settings.display_adaptive_brightness_enabled = false;
  await setImmediate();
  assert.deepEqual(states, ['off', 'on', 'off']);
  assert.equal(timers.size, 0);
  const stoppedAt = displayBrightness.Value;
  context.ArmadaAdaptiveBrightness.setBrightness(0.9);
  tick();
  assert.equal(displayBrightness.Value, stoppedAt);

  // Re-enabling starts from the user's current manual brightness and settles.
  displayBrightness.Value = 0.5;
  settings.display_adaptive_brightness_enabled = true;
  await setImmediate();
  context.ArmadaAdaptiveBrightness.setBrightness(0.55);
  tick();
  assert.ok(displayBrightness.Value > 0.5 && displayBrightness.Value < 0.52);
  for (let i = 0; i < 5; i++) tick();
  assert.equal(displayBrightness.Value, 0.55);
  assert.equal(timers.size, 0);

  context.ArmadaAdaptiveBrightness.setAvailable(false);
  assert.equal(settings.is_adaptive_brightness_available, false);
  context.ArmadaAdaptiveBrightness.dispose();
  assert.equal(context.ArmadaAdaptiveBrightness, undefined);
  assert.equal(settings.is_adaptive_brightness_available, false);

  // Elden confirms sustained changes before moving in perceptual space.
  settings.display_adaptive_brightness_enabled = true;
  displayBrightness.Value = 0.4;
  assert.equal(vm.runInContext(`(${source})(true, true)`, context), true);
  const ramp = context.ArmadaAdaptiveBrightness;
  ramp.setBrightness(0.216);
  tick(2900);
  ramp.setBrightness(0.409);
  tick(500);
  assert.equal(displayBrightness.Value, 0.4);
  assert.equal(timers.size, 0);
  ramp.setBrightness(0.55);
  tick(1200);
  ramp.setBrightness(0.6);
  tick(799);
  assert.equal(displayBrightness.Value, 0.4);
  tick(1);
  tick();
  assert.ok(displayBrightness.Value > 0.4 && displayBrightness.Value < 0.42);
  function settle(target) {
    const start = now;
    const direction = Math.sign(target - displayBrightness.Value);
    while (timers.size && now - start < 20000) {
      const before = displayBrightness.Value;
      tick();
      assert.ok((displayBrightness.Value - before) * direction >= 0);
    }
    assert.equal(displayBrightness.Value, target);
    assert.equal(timers.size, 0);
    return now - start;
  }
  const up = settle(0.6) + 40;
  ramp.setBrightness(0.4);
  tick(2999);
  assert.equal(displayBrightness.Value, 0.6);
  tick(1);
  const down = settle(0.4);
  assert.ok(up > 700 && up < 1200);
  assert.ok(down > 6 * up && down < 7 * up);
  ramp.setBrightness(0.8);
  tick(1900);
  ramp.setBrightness(0.25);
  tick(1500);
  assert.equal(displayBrightness.Value, 0.4);
  ramp.setAvailable(false);
  assert.equal(timers.size, 0);
  ramp.setAvailable(true);
  ramp.setBrightness(0.7);
  settings.display_adaptive_brightness_enabled = false;
  await setImmediate();
  assert.equal(timers.size, 0);
  ramp.dispose();
}

test().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
