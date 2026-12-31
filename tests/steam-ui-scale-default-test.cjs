// SPDX-License-Identifier: GPL-2.0-or-later
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const vm = require('node:vm');

const code = readFileSync(join(__dirname, '../system_files/usr/share/armada/steam-ui-scale-default.js'), 'utf8');
const internal = { is_internal: true, is_primary: true, is_enabled: true };
const external = { ...internal, is_internal: false };

function steam(auto, value, storage = new Map()) {
  const writes = [], scales = [];
  const settings = {
    strDisplayName: 'Gamescope', bDisplayIsUsingAutoScale: auto,
    flCurrentDisplayScaleFactor: value, flAutoDisplayScaleFactor: 2.68,
    flMinDisplayScaleFactor: 0.75, flMaxDisplayScaleFactor: 3.59,
  };
  let displays = [internal], onSettings, onDisplay, registrations = 0;
  const page = {
    location: { origin: 'https://steamloopback.host' },
    devicePixelRatio: value,
    g_PopupManager: { m_unCurrentAccountID: 7 },
    settingsStore: { settings },
    SteamUIStore: { IsGamepadUIWindowActive: () => true },
    SystemDisplayManagerStore: { GetState: async () => ({ displays }) },
    SteamClient: {
      MachineStorage: {
        GetString: async key => storage.get(key) ?? null,
        SetString: async (key, value) => { storage.set(key, value); },
        DeleteKey: async key => { storage.delete(key); },
      },
      _internal: { SetForceDeviceScaleFactor(v) { scales.push(v); page.devicePixelRatio = v; } },
      Window: {
        SetGamepadUIAutoDisplayScale() { assert.fail('must never change the toggle'); },
        SetGamepadUIManualDisplayScaleFactor(v) { writes.push(v); page.devicePixelRatio = v; },
      },
      Settings: { RegisterForSettingsChanges(fn) { onSettings = fn; registrations++; return { unregister() {} }; } },
      System: { DisplayManager: { RegisterForStateChanges(fn) { onDisplay = fn; return { unregister() {} }; } } },
    },
  };
  page.window = page.top = page;
  const install = () => vm.runInNewContext('(' + code + ')(1.5)', page);
  function change(auto, value, shown = value) {
    // The native callback carries the new values before settingsStore catches up.
    const next = { ...settings, bDisplayIsUsingAutoScale: auto, flCurrentDisplayScaleFactor: value };
    page.devicePixelRatio = shown;
    onSettings(next);
    Object.assign(settings, next);
  }
  async function connect(...outputs) { displays = outputs; await onDisplay(); }
  return { page, settings, writes, scales, install, change, connect, count: () => registrations };
}

async function test() {
  const a = steam(true, 2.68);
  await a.install();
  await a.install();
  assert.equal(a.count(), 1);
  assert.deepEqual(a.scales, [1.5]);
  assert.equal(a.settings.bDisplayIsUsingAutoScale, true);
  a.change(false, 2.68);
  a.change(false, 1.75);
  assert.deepEqual(a.writes, []);
  assert.equal(a.page.devicePixelRatio, 1.75);
  a.change(true, 2.68);
  assert.equal(a.page.devicePixelRatio, 1.5);
  a.change(false, 2.68);
  assert.deepEqual(a.writes, [1.75]);
  a.change(false, 1.75);
  a.change(false, 2.10);
  a.change(true, 2.68);
  a.change(false, 1.37);
  assert.deepEqual(a.writes, [1.75], 'an explicit change wins over a saved value');

  const storage = new Map();
  const old = steam(false, 1.90754, storage);
  await old.install();
  assert.deepEqual([old.writes, old.scales], [[], []]);
  old.change(true, 2.68);
  // A renderer can be stopped before it flushes browser storage.
  assert.deepEqual([...storage.values()], ['1.90754']);
  const rebooted = steam(true, 2.68, storage);
  await rebooted.install();
  await new Promise(setImmediate);
  rebooted.change(false, 2.68);
  assert.deepEqual(rebooted.writes, [1.90754]);

  assert.equal(storage.size, 0);
  let resolveLoad;
  const pending = steam(true, 2.68);
  pending.page.SteamClient.MachineStorage.GetString = () =>
    new Promise(resolve => { resolveLoad = resolve; });
  await pending.install();
  pending.change(false, 1.32);
  pending.change(true, 2.68);
  resolveLoad("2.09");
  await new Promise(setImmediate);
  pending.change(false, 2.68);
  assert.deepEqual(pending.writes, [1.32], 'late storage reads must not replace the new slider');

  const dock = steam(true, 2.68);
  await dock.install();
  await dock.connect(internal, external);
  assert.equal(dock.page.devicePixelRatio, 2.68);
  await dock.connect(external);
  dock.change(false, 1.2);
  dock.change(true, 2.68);
  assert.equal(dock.page.devicePixelRatio, 2.68);
  await dock.connect(internal);
  assert.equal(dock.page.devicePixelRatio, 1.5);
  assert.deepEqual(dock.writes, []);

  // Wuji at 1920x1200. Steam rounds the renderer scale but keeps float preferences.
  const native = 2.6792359352111816;
  const chosen = 1.9075415134429932;
  const wuji = steam(false, chosen);
  wuji.settings.flAutoDisplayScaleFactor = native;
  await wuji.install();
  wuji.change(true, native, 2.680000066757202);
  assert.equal(wuji.page.devicePixelRatio, 1.5);
  wuji.change(false, native, 2.680000066757202);
  assert.deepEqual(wuji.writes, [chosen]);

  const boot = steam(true, 2.68);
  const state = boot.page.SystemDisplayManagerStore.GetState;
  boot.page.SystemDisplayManagerStore.GetState = async () => { throw Error('display not ready'); };
  assert.equal(await boot.install(), false);
  assert.equal(boot.count(), 0);
  boot.page.SystemDisplayManagerStore.GetState = state;
  assert.equal(await boot.install(), true);
  assert.deepEqual(boot.scales, [1.5]);

  const manual = steam(false, 2.1);
  await manual.install();
  assert.deepEqual(manual.writes, []);
  manual.change(true, 3.03);
  manual.change(false, 2.68);
  assert.deepEqual(manual.writes, [2.1]);
  manual.change(false, 1.28);
  manual.change(true, 2.68);
  manual.change(false, 2.68);
  assert.deepEqual(manual.writes, [2.1, 1.28]);

  // A slider movement can reach the renderer before the toggle callback.
  const lag = steam(false, 1.91);
  await lag.install();
  lag.change(true, 2.68);
  lag.change(false, 2.68, 1.37);
  lag.change(false, 1.37);
  assert.deepEqual(lag.writes, []);

  const shared = new Map();
  const first = steam(false, 2.11, shared);
  await first.install();
  first.change(true, 2.68);
  const second = steam(true, 2.68, shared);
  second.page.g_PopupManager.m_unCurrentAccountID = 8;
  await second.install();
  second.change(false, 2.68);
  assert.deepEqual(second.writes, []);
  const screen = steam(true, 2.68, shared);
  screen.settings.strDisplayName = 'Other';
  await screen.install();
  screen.change(false, 2.68);
  assert.deepEqual(screen.writes, []);

  const disabled = steam(false, 1.8);
  disabled.page.SteamClient.MachineStorage.SetString = async () => { throw Error('no storage'); };
  await disabled.install();
  disabled.change(true, 2.68);
  disabled.change(false, 2.68);
  assert.deepEqual(disabled.writes, [1.8]);
  const limits = steam(true, 2.68, shared);
  limits.settings.flMaxDisplayScaleFactor = 2;
  limits.settings.flAutoDisplayScaleFactor = 1.9;
  limits.settings.flCurrentDisplayScaleFactor = 1.9;
  await limits.install();
  await new Promise(setImmediate);
  limits.change(false, 1.9);
  assert.deepEqual(limits.writes, []);

  const hotplug = steam(true, 2.68);
  await hotplug.install();
  let finishOld;
  hotplug.page.SystemDisplayManagerStore.GetState = () => new Promise(resolve => { finishOld = resolve; });
  const stale = hotplug.connect(internal);
  hotplug.page.SystemDisplayManagerStore.GetState = async () => ({ displays: [external] });
  await hotplug.connect(external);
  finishOld({ displays: [internal] });
  await stale;
  assert.equal(hotplug.page.devicePixelRatio, 2.68);

  for (const alter of [
    p => { p.location.origin = 'https://example.org'; },
    p => { p.top = {}; },
    p => { p.SteamUIStore.IsGamepadUIWindowActive = () => false; },
    p => { delete p.SteamClient._internal; },
    p => { p.settingsStore.settings.flMinDisplayScaleFactor = 2; },
    p => { p.SystemDisplayManagerStore.GetState = async () => ({ displays: [external] }); },
  ]) {
    const other = steam(true, 2.68);
    alter(other.page);
    await other.install();
    assert.deepEqual([other.writes, other.scales], [[], []]);
  }
}
test().catch(error => { console.error(error); process.exitCode = 1; });
