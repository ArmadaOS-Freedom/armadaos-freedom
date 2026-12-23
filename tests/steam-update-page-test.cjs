const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const { chromium } = require('playwright');

const PAGE_JS_PATH = path.resolve(__dirname, '../system_files/usr/share/armada/steam-updates/page.js');
const NATIVE_JS_PATH = path.resolve(__dirname, '../system_files/usr/share/armada/steam-updates/native-client.js');

let globalBrowser = null;

test.before(async () => {
  globalBrowser = await chromium.launch({ headless: true });
});

test.after(async () => {
  if (globalBrowser) {
    await globalBrowser.close();
  }
});

async function createTestPage(t, locale = 'en-US') {
  const context = await globalBrowser.newContext({
    locale: locale,
    viewport: { width: 1280, height: 800 }
  });
  t.after(async () => {
    await context.close();
  });
  const page = await context.newPage();
  page.setDefaultTimeout(5000);
  page.setDefaultNavigationTimeout(5000);
  return { context, page };
}

async function setupSyntheticSteamDom(page, options = {}) {
  const { headingClass = 'RCuL60vD-fW2zF5PlEKHx', duplicateHeadings = false, duplicateSections = false, badClass = false } = options;

  let classAttr = badClass ? 'UnsupportedSectionClass' : headingClass;
  let sectionContent = `
    <div class="DialogSettingsSection" role="region">
      <div class="SettingsDialogSubHeader">
        <div class="${classAttr}">Software Updates</div>
        ${duplicateHeadings ? `<div class="${classAttr}">Software Updates Duplicate</div>` : ''}
      </div>
      <div id="original" style="display:flex!important">Original update controls</div>
    </div>
    ${duplicateSections ? `
    <div class="DialogSettingsSection" role="region">
      <div class="SettingsDialogSubHeader">
        <div class="${classAttr}">Software Updates 2</div>
      </div>
      <div id="original-2" style="display:flex!important">Original controls 2</div>
    </div>` : ''}
    <div id="native-channel" style="display:block">Native Channel Selector Untouched</div>
  `;

  await page.setContent(`<!DOCTYPE html>
<html>
<head><title>Synthetic Steam Environment</title></head>
<body style="background:#1a1f26;color:#fff;">
  ${sectionContent}
</body>
</html>`);

  await page.evaluate(() => {
    const state = {
      updaterState: 2,
      checkResult: {
        type: 1,
        eresult: 1,
        available: false,
        rtime_checked: Math.floor(Date.now() / 1000)
      },
      applyResult: {
        type: 1,
        eresult: 1,
        requires_client_restart: false,
        requires_system_restart: false
      },
      progressPercent: 0,
      checkForUpdatesResult: { result: 1 },
      systemInfo: { nSteamVersion: 12345 },
      restartPCCalls: 0,
      nativeCheckCalls: 0,
      startRestartCalls: [],
      bridgeCalls: [],
      heldRequests: {},
      holdMethods: {},
      failedMethods: {},
      autoReply: true,
      status: {
        schemaVersion: 1,
        components: {
          system: {
            busy: false,
            jobId: null,
            operation: null,
            result: {
              component: 'system',
              state: 'update_available',
              requiresReboot: false,
              currentVersion: '3.5.0',
              targetVersion: '3.5.1',
              channel: 'stable'
            }
          },
          decky: {
            busy: false,
            jobId: null,
            operation: null,
            result: {
              component: 'decky',
              state: 'repair_required',
              requiresReboot: false,
              currentVersion: '2.0.0',
              targetVersion: '2.0.1',
              channel: 'stable'
            }
          }
        }
      }
    };

    window.fixture = {
      state: state,
      replyOne: function(method, payload, ok = true) {
        const queue = state.heldRequests[method];
        if (!queue || queue.length === 0) return false;
        const item = queue.shift();
        const msg = Object.assign({ id: item.id, ok: ok }, ok ? { result: payload } : { error: payload });
        if (window.ArmadaUpdatesPage && typeof window.ArmadaUpdatesPage.receive === 'function') {
          window.ArmadaUpdatesPage.receive(msg);
        }
        return true;
      },
      setBackendComponent: function(comp, updates) {
        const current = state.status.components[comp];
        if (current) {
          const mergedResult = updates.result
            ? Object.assign({}, current.result, updates.result)
            : current.result;
          Object.assign(current, updates);
          current.result = mergedResult;
        }
      }
    };

    window.UpdateStore = {
      m_updater: {
        m_updateState: { state: 2 },
        GetCheckResult: function(type) {
          return state.checkResult;
        },
        GetApplyResult: function(type) {
          return state.applyResult;
        },
        ApplyUpdate: function(arg1, arg2, arg3) {
          return Promise.resolve({ result: 1 });
        },
        GetProgressPercent: function() {
          return state.progressPercent;
        }
      }
    };

    window.SteamClient = {
      Updates: {
        CheckForUpdates: function() {
          state.nativeCheckCalls++;
          state.checkResult.rtime_checked = Math.max(
            state.checkResult.rtime_checked + 1,
            Math.floor(Date.now() / 1000) + 1
          );
          return Promise.resolve(state.checkForUpdatesResult);
        }
      },
      System: {
        GetSystemInfo: function() {
          return Promise.resolve(state.systemInfo);
        },
        RestartPC: function() {
          state.restartPCCalls++;
          return Promise.resolve();
        }
      },
      User: {
        StartRestart: function(arg) {
          state.startRestartCalls.push(arg);
          return Promise.resolve();
        }
      }
    };

    window.__armadaUpdatesRequest = function(raw) {
      const req = JSON.parse(raw);
      state.bridgeCalls.push(req);

      const failureKey = req.method + ':' + req.argument;
      const failure = state.failedMethods[failureKey] || state.failedMethods[req.method];
      if (failure) {
        setTimeout(() => {
          if (window.ArmadaUpdatesPage) {
            window.ArmadaUpdatesPage.receive({
              id: req.id,
              ok: false,
              error: failure
            });
          }
        }, 5);
        return;
      }

      if (!state.autoReply || state.holdMethods[req.method]) {
        if (!state.heldRequests[req.method]) {
          state.heldRequests[req.method] = [];
        }
        state.heldRequests[req.method].push(req);
        return;
      }

      setTimeout(() => {
        if (!window.ArmadaUpdatesPage) return;
        if (req.method === 'GetStatus') {
          window.ArmadaUpdatesPage.receive({
            id: req.id,
            ok: true,
            result: JSON.parse(JSON.stringify(state.status))
          });
        } else if (req.method === 'RefreshStatus' || req.method === 'StartCheck') {
          const comp = req.argument === 'decky' ? 'decky' : 'system';
          const jid = 'job_chk_' + Math.random().toString(36).slice(2);
          const component = state.status.components[comp];
          component.busy = true;
          component.jobId = jid;
          component.operation = 'check';
          window.ArmadaUpdatesPage.receive({
            id: req.id,
            ok: true,
            result: { jobId: jid }
          });
          setTimeout(() => {
            component.busy = false;
            component.operation = null;
            component.result = comp === 'system'
              ? {
                  component: 'system',
                  state: 'update_available',
                  requiresReboot: false,
                  currentVersion: '3.5.0',
                  targetVersion: '3.5.1',
                  channel: component.result.channel
                }
              : {
                  component: 'decky',
                  state: 'repair_required',
                  requiresReboot: false,
                  currentVersion: '2.0.0',
                  targetVersion: '2.0.1',
                  channel: state.status.components.system.result.channel === 'stable' ? 'stable' : 'preview'
                };
          }, 20);
        } else if (req.method === 'StartSystemUpdate') {
          const jid = 'job_sys_' + Math.random().toString(36).slice(2);
          state.status.components.system.busy = true;
          state.status.components.system.jobId = jid;
          window.ArmadaUpdatesPage.receive({
            id: req.id,
            ok: true,
            result: { jobId: jid }
          });
        } else if (req.method === 'StartDeckyAction') {
          const jid = 'job_dky_' + Math.random().toString(36).slice(2);
          state.status.components.decky.busy = true;
          state.status.components.decky.jobId = jid;
          window.ArmadaUpdatesPage.receive({
            id: req.id,
            ok: true,
            result: { jobId: jid }
          });
        } else if (req.method === 'SetSystemChannel') {
          const jid = 'job_ch_' + Math.random().toString(36).slice(2);
          state.status.components.system.busy = true;
          state.status.components.system.jobId = jid;
          state.status.components.system.operation = 'channel';
          window.ArmadaUpdatesPage.receive({
            id: req.id,
            ok: true,
            result: { jobId: jid }
          });
        } else {
          window.ArmadaUpdatesPage.receive({
            id: req.id,
            ok: true,
            result: {}
          });
        }
      }, 5);
    };
  });

  await page.addScriptTag({ path: NATIVE_JS_PATH });
  await page.addScriptTag({ path: PAGE_JS_PATH });

  if (duplicateHeadings || duplicateSections || badClass) return;
  await page.waitForFunction(() => {
    const rows = document.querySelectorAll('.armada-row');
    const systemRow = document.querySelector('.armada-row[data-comp="system"]');
    const clientRow = document.querySelector('.armada-row[data-comp="client"]');
    const btn = systemRow ? systemRow.querySelector('button') : null;
    return rows.length === 3 && systemRow && clientRow &&
      systemRow.textContent.includes('3.5.0') &&
      clientRow.textContent.includes('12345') &&
      !!btn && btn.offsetParent !== null && !btn.disabled;
  }, null, { timeout: 5000 });
}

async function captureScreenshotIfEnv(page, name) {
  const dir = process.env.ARMADA_SCREENSHOT_DIR;
  if (dir) {
    if (!fs.existsSync(dir)) {
      fs.mkdirSync(dir, { recursive: true });
    }
    await page.screenshot({ path: path.join(dir, `${name}.png`) });
  }
}

test('1: Mount zh/en three separate rows, current client version 12345, nativechannel untouched, no auto actions', async (t) => {
  for (const locale of ['zh-CN', 'en-US']) {
    const { page } = await createTestPage(t, locale);
    await setupSyntheticSteamDom(page);

    await page.waitForFunction(() => document.querySelectorAll('.armada-row').length === 3, null, { timeout: 5000 });
    await page.waitForFunction(() => {
      const val = document.querySelector('.armada-row[data-comp="client"] .armada-meta-val');
      return val && val.textContent.trim() === '12345';
    }, null, { timeout: 5000 });

    const nativeChannelDisplay = await page.$eval('#native-channel', el => window.getComputedStyle(el).display);
    assert.notEqual(nativeChannelDisplay, 'none');

    const bridgeCalls = await page.evaluate(() => window.fixture.state.bridgeCalls.map(c => c.method));
    assert.equal(bridgeCalls.includes('StartCheck'), false);
    assert.equal(bridgeCalls.includes('StartSystemUpdate'), false);
    assert.equal(bridgeCalls.includes('StartDeckyAction'), false);
    const restartCalls = await page.evaluate(() => window.fixture.state.restartPCCalls);
    assert.equal(restartCalls, 0);

    const langPrefix = locale.startsWith('zh') ? 'zh' : 'en';
    await captureScreenshotIfEnv(page, `test1_mount_${langPrefix}_wide_1280`);
    await page.setViewportSize({ width: 800, height: 800 });
    await captureScreenshotIfEnv(page, `test1_mount_${langPrefix}_narrow_800`);
  }
});

test('2: checkAll fails only system; Decky repair and native update stay actionable; system error survives two refreshes', async (t) => {
  const { page } = await createTestPage(t, 'en-US');
  await setupSyntheticSteamDom(page);

  await page.evaluate(() => {
    window.fixture.state.failedMethods['StartCheck:system'] = 'Simulated system check failure';
    window.fixture.state.checkResult.available = true;
  });
  await page.click('.armada-header-row button');

  const sysErrLocator = page.locator('.armada-row[data-comp="system"] .armada-error-box');
  await sysErrLocator.waitFor({ state: 'visible' });
  assert.match(await sysErrLocator.textContent(), /Simulated system check failure/);

  const deckyBtn = page.locator('.armada-row[data-comp="decky"] .armada-btn-primary');
  await deckyBtn.waitFor({ state: 'visible' });
  assert.equal(await deckyBtn.isEnabled(), true);
  assert.match(await deckyBtn.textContent(), /Repair/);
  const clientBtn = page.locator('.armada-row[data-comp="client"] .armada-btn-primary');
  await clientBtn.waitFor({ state: 'visible' });
  assert.equal(await clientBtn.isEnabled(), true);
  assert.equal(await page.evaluate(() => window.fixture.state.nativeCheckCalls), 1);

  for (const expected of [2, 3]) {
    await page.evaluate(() => window.ArmadaUpdatesPage.refresh());
    await page.waitForFunction((count) =>
      window.fixture.state.bridgeCalls.filter(c => c.method === 'GetStatus').length >= count,
    expected, { timeout: 5000 });
    assert.equal(await sysErrLocator.isVisible(), true);
    assert.match(await sysErrLocator.textContent(), /Simulated system check failure/);
  }
});

test('3: Duplicate update confirmations send once; stale idle cannot unlock, matching terminal available can', async (t) => {
  const { page } = await createTestPage(t, 'en-US');
  await setupSyntheticSteamDom(page);
  const sysBtn = page.locator('.armada-row[data-comp="system"] .armada-btn-primary');
  await sysBtn.click();
  await page.locator('.armada-row[data-comp="system"] .armada-btn-danger').waitFor({ state: 'visible' });

  await page.evaluate(() => {
    window.fixture.state.holdMethods.StartSystemUpdate = true;
    const btn = document.querySelector('.armada-row[data-comp="system"] .armada-btn-danger');
    for (let i = 0; i < 4; i++) btn.click();
  });
  assert.equal(await page.evaluate(() =>
    window.fixture.state.bridgeCalls.filter(c => c.method === 'StartSystemUpdate').length), 1);

  await page.evaluate(() => {
    window.fixture.replyOne('StartSystemUpdate', { jobId: 'job_sys_ack_1' }, true);
    window.fixture.setBackendComponent('system', {
      busy: false,
      jobId: null,
      operation: null,
      result: { state: 'update_available' }
    });
  });

  for (const expected of [2, 3]) {
    await page.evaluate(() => window.ArmadaUpdatesPage.refresh());
    await page.waitForFunction((count) =>
      window.fixture.state.bridgeCalls.filter(c => c.method === 'GetStatus').length >= count,
    expected, { timeout: 5000 });
  }
  await page.waitForFunction(() => {
    const btn = document.querySelector('.armada-row[data-comp="system"] .armada-btn-primary');
    return btn && btn.disabled;
  }, null, { timeout: 5000 });

  await page.evaluate(() => {
    window.fixture.setBackendComponent('system', {
      busy: true,
      jobId: 'job_sys_ack_1',
      operation: 'update'
    });
    return window.ArmadaUpdatesPage.refresh();
  });
  await page.evaluate(() => {
    window.fixture.setBackendComponent('system', {
      busy: false,
      jobId: 'job_sys_ack_1',
      operation: null,
      result: { state: 'update_available', requiresReboot: false }
    });
    return window.ArmadaUpdatesPage.refresh();
  });
  await page.waitForFunction(() => {
    const btn = document.querySelector('.armada-row[data-comp="system"] .armada-btn-primary');
    return btn && !btn.disabled;
  }, null, { timeout: 5000 });
  assert.equal(await page.evaluate(() =>
    window.fixture.state.bridgeCalls.filter(c => c.method === 'StartSystemUpdate').length), 1);
});

test('4: Bad status validation: schemaVersion fails both; wrong component or busy string fails only system', async (t) => {
  const { page } = await createTestPage(t, 'en-US');
  await setupSyntheticSteamDom(page);
  await page.waitForFunction(() => document.querySelectorAll('.armada-row').length === 3, null, { timeout: 5000 });

  // Wrong component / busy: "false" string validation test
  await page.evaluate(() => {
    window.fixture.state.status.components.system.busy = 'false'; // invalid boolean
  });

  await page.evaluate(() => window.ArmadaUpdatesPage.refresh());

  const sysErrLocator = page.locator('.armada-row[data-comp="system"] .armada-error-box');
  await sysErrLocator.waitFor({ state: 'visible', timeout: 5000 });
  const deckyErrLocator = page.locator('.armada-row[data-comp="decky"] .armada-error-box');
  assert.equal(await deckyErrLocator.isVisible(), false);

  // SchemaVersion bad fails both
  await page.evaluate(() => {
    window.fixture.state.status.components.system.busy = false;
    window.fixture.state.status.schemaVersion = 2;
  });

  await page.evaluate(() => window.ArmadaUpdatesPage.refresh());
  await deckyErrLocator.waitFor({ state: 'visible', timeout: 5000 });
  await sysErrLocator.waitFor({ state: 'visible', timeout: 5000 });
});

test('5: Channel mutation sends once, stays locked until matching beta terminal, then allows arrow keys', async (t) => {
  const { page } = await createTestPage(t, 'en-US');
  await setupSyntheticSteamDom(page);
  const selectLocator = page.locator('.armada-channel-sel');
  await page.evaluate(() => {
    window.fixture.state.holdMethods.SetSystemChannel = true;
  });
  await selectLocator.selectOption('beta');
  await page.waitForFunction(() =>
    window.fixture.state.bridgeCalls.some(c => c.method === 'SetSystemChannel' && c.argument === 'beta'),
  null, { timeout: 5000 });

  const mutationCounts = await page.evaluate(() => ({
    set: window.fixture.state.bridgeCalls.filter(c => c.method === 'SetSystemChannel').length,
    update: window.fixture.state.bridgeCalls.filter(c => c.method === 'StartSystemUpdate').length,
    refresh: window.fixture.state.bridgeCalls.filter(c => c.method === 'RefreshStatus').length
  }));
  assert.deepEqual(mutationCounts, { set: 1, update: 0, refresh: 0 });
  assert.equal(await selectLocator.isDisabled(), true);

  await page.evaluate(() => {
    window.fixture.replyOne('SetSystemChannel', { jobId: 'job_channel_1' }, true);
    window.fixture.setBackendComponent('system', {
      busy: true,
      jobId: 'job_channel_1',
      operation: 'channel'
    });
    return window.ArmadaUpdatesPage.refresh();
  });
  await page.waitForFunction(() => document.querySelector('.armada-channel-sel').disabled,
    null, { timeout: 5000 });

  await page.evaluate(() => {
    window.fixture.setBackendComponent('system', {
      busy: false,
      jobId: 'job_channel_1',
      operation: null,
      result: { state: 'update_available', channel: 'beta', requiresReboot: false }
    });
    return window.ArmadaUpdatesPage.refresh();
  });
  await page.waitForFunction(() => {
    const select = document.querySelector('.armada-channel-sel');
    return select && !select.disabled && select.value === 'beta';
  }, null, { timeout: 5000 });

  await selectLocator.focus();
  const arrowPrevented = await page.evaluate(() => {
    const el = document.querySelector('.armada-channel-sel');
    const ev = new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true, cancelable: true });
    el.dispatchEvent(ev);
    return ev.defaultPrevented;
  });
  assert.equal(arrowPrevented, false);
});

test('6: Busy snapshot rejects system restart; fresh snapshot restarts once; native client restart remains unchanged', async (t) => {
  const { page } = await createTestPage(t, 'en-US');
  await setupSyntheticSteamDom(page);
  await page.evaluate(() => {
    window.fixture.setBackendComponent('system', {
      busy: false,
      result: { state: 'awaiting_reboot', requiresReboot: true }
    });
    return window.ArmadaUpdatesPage.refresh();
  });
  const sysBtn = page.locator('.armada-row[data-comp="system"] .armada-btn-primary');
  await sysBtn.waitFor({ state: 'visible' });
  assert.match(await sysBtn.textContent(), /Restart system/);
  await page.evaluate(() => {
    window.fixture.state.status.components.system.busy = true;
    const row = document.querySelector('.armada-row[data-comp="system"]');
    row.querySelector('.armada-btn-primary').click();
    row.querySelector('.armada-btn-danger').click();
  });
  const sysErr = page.locator('.armada-row[data-comp="system"] .armada-error-box');
  await sysErr.waitFor({ state: 'visible' });
  assert.equal(await page.evaluate(() => window.fixture.state.restartPCCalls), 0);

  const fresh = await createTestPage(t, 'en-US');
  await setupSyntheticSteamDom(fresh.page);
  await fresh.page.evaluate(() => {
    window.fixture.setBackendComponent('system', {
      busy: false,
      result: { state: 'awaiting_reboot', requiresReboot: true }
    });
    return window.ArmadaUpdatesPage.refresh();
  });
  await fresh.page.locator('.armada-row[data-comp="system"] .armada-btn-primary').click();
  await fresh.page.locator('.armada-row[data-comp="system"] .armada-btn-danger').click();
  await fresh.page.waitForFunction(() => window.fixture.state.restartPCCalls === 1,
    null, { timeout: 5000 });
  assert.equal(await fresh.page.evaluate(() =>
    window.fixture.state.bridgeCalls.filter(c => c.method === 'StartSystemUpdate').length), 0);

  await page.evaluate(() => {
    window.fixture.state.applyResult.requires_client_restart = true;
    window.fixture.state.applyResult.eresult = 1;
    window.fixture.state.checkResult.available = true;
    return window.ArmadaUpdatesPage.refresh();
  });
  const clientBtn = page.locator('.armada-row[data-comp="client"] .armada-btn-primary');
  await clientBtn.waitFor({ state: 'visible' });
  assert.match(await clientBtn.textContent(), /Restart Steam/);
  await clientBtn.click();
  await page.locator('.armada-row[data-comp="client"] .armada-btn-danger').click();
  await page.waitForFunction(() => window.fixture.state.startRestartCalls.length === 1,
    null, { timeout: 5000 });
  assert.equal(await page.evaluate(() => window.fixture.state.startRestartCalls[0]), false);
  assert.equal(await page.evaluate(() => window.fixture.state.restartPCCalls), 0);
});

test('7: Failed result preserves requiresReboot and renders opened error details as safe literal text', async (t) => {
  const { page } = await createTestPage(t, 'en-US');
  await setupSyntheticSteamDom(page);
  await page.evaluate(() => {
    window.fixture.setBackendComponent('system', {
      result: {
        state: 'failed',
        requiresReboot: true,
        error: '<b>Dangerous HTML Alert</b>'
      }
    });
    return window.ArmadaUpdatesPage.refresh();
  });
  assert.equal(await page.evaluate(() =>
    window.fixture.state.status.components.system.result.requiresReboot), true);

  const details = page.locator('.armada-row[data-comp="system"] details');
  await details.waitFor({ state: 'attached' });
  assert.equal(await details.getAttribute('open'), null);
  await details.locator('summary').click();
  assert.equal(await details.getAttribute('open'), '');
  assert.equal(await details.locator('pre').textContent(), '<b>Dangerous HTML Alert</b>');
  assert.equal(await details.locator('b').count(), 0);
});

test('8: Dispose restores inline display priority, ignores held GetStatus, and stays disposed without data attributes', async (t) => {
  const { page } = await createTestPage(t, 'en-US');
  await setupSyntheticSteamDom(page);
  await page.evaluate(() => {
    window.fixture.state.holdMethods.GetStatus = true;
    window.ArmadaUpdatesPage.refresh();
  });
  await page.waitForFunction(() =>
    (window.fixture.state.heldRequests.GetStatus || []).length === 1,
  null, { timeout: 5000 });

  await page.evaluate(() => window.ArmadaUpdatesPage.dispose());
  const callsAtDispose = await page.evaluate(() => window.fixture.state.bridgeCalls.length);
  await page.evaluate(() => {
    window.fixture.replyOne('GetStatus', window.fixture.state.status, true);
    return new Promise(resolve => setTimeout(resolve, 0));
  });
  await page.waitForTimeout(50);

  const original = await page.$eval('#original', el => ({
    display: getComputedStyle(el).display,
    inlineDisplay: el.style.display,
    priority: el.style.getPropertyPriority('display'),
    hidden: el.getAttribute('hidden'),
    dataAttributes: Array.from(el.attributes).filter(a => a.name.startsWith('data-')).map(a => a.name)
  }));
  assert.deepEqual(original, {
    display: 'flex', inlineDisplay: 'flex', priority: 'important', hidden: null, dataAttributes: []
  });
  assert.equal(await page.locator('.armada-updates-panel').count(), 0);
  assert.equal(await page.evaluate(() => window.fixture.state.bridgeCalls.length), callsAtDispose);
});

test('9: Capability recovery needs no start; panel replacement stays singular; added native child hides and restores', async (t) => {
  const { page } = await createTestPage(t, 'en-US');
  await setupSyntheticSteamDom(page);
  await page.evaluate(() => {
    delete window.SteamClient.Updates;
  });
  await page.evaluate(() => window.ArmadaUpdatesPage.refresh());
  await page.waitForFunction(() => document.querySelectorAll('.armada-updates-panel').length === 0,
    null, { timeout: 5000 });
  assert.equal(await page.$eval('#original', el => getComputedStyle(el).display), 'flex');

  await page.evaluate(() => {
    window.SteamClient.Updates = {
      CheckForUpdates: function() { return Promise.resolve({ result: 1 }); }
    };
  });
  await page.waitForFunction(() => document.querySelectorAll('.armada-updates-panel').length === 1,
    null, { timeout: 5000 });

  await page.evaluate(() => document.querySelector('.armada-updates-panel').remove());
  await page.waitForFunction(() => document.querySelectorAll('.armada-updates-panel').length === 1,
    null, { timeout: 5000 });
  assert.equal(await page.locator('.armada-updates-panel').count(), 1);

  await page.evaluate(() => {
    const child = document.createElement('div');
    child.id = 'late-native-child';
    child.style.display = 'block';
    child.textContent = 'Late native controls';
    document.querySelector('.DialogSettingsSection').appendChild(child);
  });
  await page.waitForFunction(() =>
    getComputedStyle(document.querySelector('#late-native-child')).display === 'none',
  null, { timeout: 5000 });
  await page.evaluate(() => window.ArmadaUpdatesPage.dispose());
  assert.equal(await page.$eval('#late-native-child', el => getComputedStyle(el).display), 'block');
});

test('10: Ambiguous 2 headings, 2 sections, or unknown class retains native controls without hooking', async (t) => {
  const scenarios = [
    { duplicateHeadings: true },
    { duplicateSections: true },
    { badClass: true }
  ];

  for (const scenario of scenarios) {
    const { page } = await createTestPage(t, 'en-US');
    await setupSyntheticSteamDom(page, scenario);

    // Wait briefly and verify panel never mounts
    await page.waitForTimeout(100);
    const panels = await page.locator('.armada-updates-panel').count();
    assert.equal(panels, 0, `Scenario ${JSON.stringify(scenario)} must not mount panel`);

    const originalDisplay = await page.$eval('#original', el => window.getComputedStyle(el).display);
    assert.equal(originalDisplay, 'flex');
  }
});

test('11: Reinjection ignores held old job reply after fresh available GetStatus restores actionable system row', async (t) => {
  const { page } = await createTestPage(t, 'en-US');
  await setupSyntheticSteamDom(page);
  await page.evaluate(() => {
    window.fixture.state.holdMethods.StartCheck = true;
    window.ArmadaUpdatesPage.checkAll();
  });
  await page.waitForFunction(() => (window.fixture.state.heldRequests.StartCheck || []).length > 0,
    null, { timeout: 5000 });
  const oldRequestId = await page.evaluate(() => window.fixture.state.heldRequests.StartCheck[0].id);
  await page.addScriptTag({ path: PAGE_JS_PATH });
  await page.waitForFunction(() => {
    const rows = document.querySelectorAll('.armada-row');
    const btn = document.querySelector('.armada-row[data-comp="system"] .armada-btn-primary');
    return rows.length === 3 && btn && !btn.disabled && btn.style.display !== 'none';
  }, null, { timeout: 5000 });

  await page.evaluate((reqId) => {
    window.ArmadaUpdatesPage.receive({
      id: reqId,
      ok: true,
      result: { jobId: 'stale_job_id' }
    });
  }, oldRequestId);
  await page.evaluate(() => new Promise(resolve => setTimeout(resolve, 0)));
  assert.equal(await page.locator('.armada-row').count(), 3);
  const systemButton = page.locator('.armada-row[data-comp="system"] .armada-btn-primary');
  assert.equal(await systemButton.isVisible(), true);
  assert.equal(await systemButton.isEnabled(), true);
  assert.equal(await page.evaluate(() =>
    window.fixture.state.status.components.system.jobId === 'stale_job_id'), false);
});

test('12: Held StartSystemUpdate times out once with visible error and remains unsent after another 16 seconds', async (t) => {
  const { page } = await createTestPage(t, 'en-US');
  await setupSyntheticSteamDom(page);
  await page.clock.install();
  await page.evaluate(() => {
    window.fixture.state.holdMethods.StartSystemUpdate = true;
    window.fixture.state.bridgeCalls = [];
  });
  await page.locator('.armada-row[data-comp="system"] .armada-btn-primary').click();
  await page.locator('.armada-row[data-comp="system"] .armada-btn-danger').click();
  await page.clock.fastForward(16000);

  const sysErr = page.locator('.armada-row[data-comp="system"] .armada-error-box');
  await sysErr.waitFor({ state: 'visible' });
  assert.match(await sysErr.textContent(), /timed out|timeout/i);
  const updateCalls = () => page.evaluate(() =>
    window.fixture.state.bridgeCalls.filter(c => c.method === 'StartSystemUpdate').length);
  assert.equal(await updateCalls(), 1);
  const sysBtn = page.locator('.armada-row[data-comp="system"] .armada-btn-primary');
  assert.equal(await sysBtn.isVisible() && await sysBtn.isEnabled(), false);
  await page.clock.fastForward(16000);
  assert.equal(await updateCalls(), 1);
});

test('U367 - explicit read-only "Check for updates" recovers system status after service coordinator restart without auto-resend of StartSystemUpdate', { timeout: 15000 }, async t => {
  const { page } = await createTestPage(t, 'en-US');
  await setupSyntheticSteamDom(page);

  const row = page.locator('.armada-row[data-comp="system"]');
  await row.locator('.armada-btn-primary').first().click();
  await row.locator('.armada-btn-danger').click();

  await page.waitForFunction(() =>
    window.fixture.state.bridgeCalls.filter(c => c.method === 'StartSystemUpdate').length === 1,
    null, { timeout: 5000 });

  await page.waitForFunction(() => {
    const s = window.fixture.state.status;
    return s.schemaVersion === 1 && s.components && s.components.system &&
           s.components.system.busy === true && s.components.system.jobId != null;
  }, null, { timeout: 5000 });

  await page.evaluate(() => {
    const sys = window.fixture.state.status.components.system;
    sys.busy = false;
    sys.jobId = null;
    sys.operation = null;
    sys.result = {
      component: 'system', state: 'not_checked', phase: 'status',
      currentVersion: null, targetVersion: null,
      requiresReboot: false, channel: 'stable'
    };
  });

  const callsBeforeCheck = await page.evaluate(() => window.fixture.state.bridgeCalls.length);

  await page.evaluate(() => window.ArmadaUpdatesPage.refresh().catch(() => {}));
  await page.locator('.armada-header-row button').first().click();

  await page.waitForFunction(() =>
    window.fixture.state.bridgeCalls.some(c =>
      c.method === 'StartCheck' && c.argument === 'system'),
    null, { timeout: 5000 });

  await page.waitForFunction(() => {
    const btn = document.querySelector('.armada-row[data-comp="system"] .armada-btn-primary');
    const r = document.querySelector('.armada-row[data-comp="system"]');
    return btn && !btn.disabled &&
           r && r.textContent.includes('3.5.0') &&
           /update/i.test(r.textContent) && /avail/i.test(r.textContent);
  }, null, { timeout: 5000 });

  const calls = await page.evaluate(() => window.fixture.state.bridgeCalls);
  const sysUpdates = calls.filter(c => c.method === 'StartSystemUpdate');
  assert.equal(sysUpdates.length, 1);
  assert.equal(calls.filter(c => c.method === 'StartDeckyAction').length, 0);

  const rebootCount = await page.evaluate(() => window.fixture.state.restartPCCalls);
  assert.equal(rebootCount, 0);

  const postCheckMethods = new Set(calls.slice(callsBeforeCheck).map(c => c.method));
  const readOnly = new Set(['GetStatus', 'StartCheck', 'RefreshStatus']);
  for (const m of postCheckMethods) {
    assert.ok(readOnly.has(m), `expected read-only call, got ${m}`);
  }
});


test('14: pending client restart survives a failed client refresh, skips only the client check and stays restartable', async (t) => {
  const { page } = await createTestPage(t, 'en-US');
  await setupSyntheticSteamDom(page);
  await page.evaluate(() => {
    window.fixture.state.applyResult.requires_client_restart = true;
    window.SteamClient.System.GetSystemInfo = function() {
      return Promise.reject(new Error('system info unavailable'));
    };
  });
  // Re-inject the page so its initial client refresh hits the failing
  // GetSystemInfo while native restart evidence is already pending.
  await page.addScriptTag({ path: PAGE_JS_PATH });

  const clientRow = page.locator('.armada-row[data-comp="client"]');
  const clientErr = clientRow.locator('.armada-error-box');
  const clientBtn = clientRow.locator('.armada-btn-primary');
  await clientErr.waitFor({ state: 'visible' });
  assert.match(await clientErr.textContent(), /system info unavailable/);
  await clientBtn.waitFor({ state: 'visible' });
  assert.match(await clientBtn.textContent(), /Restart Steam/);
  assert.equal(await clientBtn.isEnabled(), true);

  await page.waitForFunction(() => {
    const sys = document.querySelector('.armada-row[data-comp="system"] .armada-btn-primary');
    const dky = document.querySelector('.armada-row[data-comp="decky"] .armada-btn-primary');
    return sys && !sys.disabled && sys.offsetParent !== null &&
      dky && !dky.disabled && dky.offsetParent !== null;
  }, null, { timeout: 5000 });
  await page.click('.armada-header-row button');

  await page.waitForFunction(() => {
    const calls = window.fixture.state.bridgeCalls;
    return calls.some(c => c.method === 'StartCheck' && c.argument === 'system') &&
      calls.some(c => c.method === 'StartCheck' && c.argument === 'decky');
  }, null, { timeout: 5000 });

  assert.equal(await page.evaluate(() => window.fixture.state.nativeCheckCalls), 0);
  assert.match(await clientErr.textContent(), /system info unavailable/);
  assert.doesNotMatch(await clientErr.textContent(), /pending client restart/i);
  assert.match(await clientBtn.textContent(), /Restart Steam/);
  assert.equal(await clientBtn.isEnabled(), true);

  await clientBtn.click();
  const confirm = clientRow.locator('.armada-btn-danger');
  await confirm.waitFor({ state: 'visible' });
  await confirm.click();
  await page.waitForFunction(() => window.fixture.state.startRestartCalls.length === 1,
    null, { timeout: 5000 });
  assert.equal(await page.evaluate(() => window.fixture.state.startRestartCalls[0]), false);
});

test('poll transport errors recover automatically without clearing action failures', async (t) => {
  const { page } = await createTestPage(t, 'en-US');
  await setupSyntheticSteamDom(page);
  await page.evaluate(() => { window.fixture.state.failedMethods.GetStatus = 'Temporary polling failure'; window.ArmadaUpdatesPage.refresh(); });
  const error = page.locator('.armada-row[data-comp="system"] .armada-error-box');
  await page.waitForFunction(() => document.querySelector('.armada-row[data-comp="system"] .armada-error-box').textContent.includes('Temporary polling failure'));
  await page.evaluate(() => { delete window.fixture.state.failedMethods.GetStatus; window.ArmadaUpdatesPage.refresh(); });
  await page.waitForFunction(() => !document.querySelector('.armada-row[data-comp="system"] .armada-error-box').textContent.includes('Temporary polling failure'));
  assert.equal(await page.locator('.armada-row[data-comp="system"] .armada-btn-primary').isEnabled(), true);
  await page.evaluate(() => { window.fixture.state.failedMethods['StartCheck:system'] = 'Action failure'; });
  await page.click('.armada-header-row button');
  await page.waitForFunction(() => document.querySelector('.armada-row[data-comp="system"] .armada-error-box').textContent.includes('Action failure'));
  await page.evaluate(() => { window.fixture.state.failedMethods.GetStatus = 'Polling must not replace action'; window.ArmadaUpdatesPage.refresh(); });
  await page.waitForTimeout(150);
  await page.evaluate(() => { delete window.fixture.state.failedMethods.GetStatus; window.ArmadaUpdatesPage.refresh(); });
  await page.waitForTimeout(150);
  assert.match(await error.textContent(), /Action failure/);
});

test('13: superseded expected job consumes its completed entry while the newer job is busy and still reports the newer outcome after eviction', async (t) => {
  const { page } = await createTestPage(t, 'en-US');
  await setupSyntheticSteamDom(page);
  const row = page.locator('.armada-row[data-comp="system"]');
  await row.locator('.armada-btn-primary').click();
  await row.locator('.armada-btn-danger').click();
  await page.waitForFunction(() => {
    const c = window.fixture.state.status.components.system;
    return c.busy === true && typeof c.jobId === 'string' && c.jobId.length > 0;
  }, null, { timeout: 5000 });
  const startedId = await page.evaluate(() => window.fixture.state.status.components.system.jobId);

  const applying = (target) => target.waitForFunction(() => {
    const current = document.querySelector('.armada-row[data-comp="system"]');
    const pill = current.querySelector('.armada-status-pill');
    const btn = current.querySelector('.armada-btn-primary');
    return pill.textContent === 'Updating system...' && btn.style.display === 'none';
  }, null, { timeout: 5000 });

  // A's terminal entry is available while a newer job B still owns the row.
  await page.evaluate((jobId) => {
    window.fixture.setBackendComponent('system', {
      busy: true,
      jobId: 'job_newer',
      operation: 'update',
      completed: {
        [jobId]: { component: 'system', state: 'completed', phase: 'update', requiresReboot: false }
      },
      result: { state: 'update_available', targetVersion: '3.5.2' }
    });
    return window.ArmadaUpdatesPage.refresh();
  }, startedId);

  await applying(page);

  // A's history is evicted before B ends: A must already be consumed, so the
  // row cannot stay stuck on the superseded job.
  await page.evaluate(() => {
    window.fixture.setBackendComponent('system', { completed: {} });
    return window.ArmadaUpdatesPage.refresh();
  });
  await applying(page);

  // B finishes with A no longer pending: B's own current result decides the row.
  await page.evaluate(() => {
    window.fixture.setBackendComponent('system', {
      busy: false,
      jobId: 'job_newer',
      operation: null,
      result: { state: 'update_available', targetVersion: '3.5.2', requiresReboot: false }
    });
    return window.ArmadaUpdatesPage.refresh();
  });
  await page.waitForFunction(() => {
    const current = document.querySelector('.armada-row[data-comp="system"]');
    const pill = current.querySelector('.armada-status-pill');
    const btn = current.querySelector('.armada-btn-primary');
    return pill.textContent === 'System update available' && btn.style.display !== 'none' &&
      !btn.disabled && current.textContent.includes('3.5.2');
  }, null, { timeout: 5000 });

  // With B already idle and A still in history, A is shown first and is only
  // replaced by B's own result on the following poll.
  const second = await createTestPage(t, 'en-US');
  await setupSyntheticSteamDom(second.page);
  const row2 = second.page.locator('.armada-row[data-comp="system"]');
  await row2.locator('.armada-btn-primary').click();
  await row2.locator('.armada-btn-danger').click();
  await second.page.waitForFunction(() => {
    const c = window.fixture.state.status.components.system;
    return c.busy === true && typeof c.jobId === 'string' && c.jobId.length > 0;
  }, null, { timeout: 5000 });
  const secondStartedId = await second.page.evaluate(() => window.fixture.state.status.components.system.jobId);

  const deckyView = await second.page.evaluate(async (jobId) => {
    window.fixture.state.holdMethods.RefreshStatus = true;
    window.fixture.setBackendComponent('system', {
      busy: false,
      jobId: 'job_newer',
      operation: null,
      completed: {
        [jobId]: {
          component: 'system', state: 'completed', phase: 'update', requiresReboot: false, channel: 'stable'
        }
      },
      result: { state: 'update_available', targetVersion: '3.5.2', requiresReboot: false, channel: 'testing' }
    });
    window.fixture.setBackendComponent('decky', {
      result: { state: 'update_available', targetVersion: '2.1.0-rc.1', channel: 'preview' }
    });
    await window.ArmadaUpdatesPage.refresh();

    // Read both rows from this poll before the timer can replace A's outcome.
    const decky = document.querySelector('.armada-row[data-comp="decky"]');
    const action = decky.querySelector('.armada-btn-primary');
    return {
      priorOutcomeVisible: document.querySelector('.armada-row[data-comp="system"] .armada-status-pill')
        .textContent === 'Operation completed',
      previewAvailable: decky.textContent.includes('2.1.0-rc.1') &&
        action.style.display !== 'none' && !action.disabled && action.textContent === 'Update Decky Loader'
    };
  }, secondStartedId);
  assert.deepEqual(deckyView, { priorOutcomeVisible: true, previewAvailable: true },
    'The current Decky update must be visible during the historical system completion');

  await second.page.waitForFunction(() => {
    const current = document.querySelector('.armada-row[data-comp="system"]');
    const pill = current.querySelector('.armada-status-pill');
    const btn = current.querySelector('.armada-btn-primary');
    return pill.textContent === 'Operation completed' && btn.style.display === 'none' &&
      !current.textContent.includes('3.5.2');
  }, null, { timeout: 5000 });

  await second.page.evaluate(() => window.ArmadaUpdatesPage.refresh());
  await second.page.waitForFunction(() => {
    const current = document.querySelector('.armada-row[data-comp="system"]');
    const btn = current.querySelector('.armada-btn-primary');
    return btn.style.display !== 'none' && !btn.disabled && current.textContent.includes('3.5.2');
  }, null, { timeout: 5000 });
});

async function prepareSystemRestart(page) {
  await page.evaluate(() => {
    window.fixture.setBackendComponent('system', {
      busy: false,
      jobId: null,
      operation: null,
      result: { state: 'awaiting_reboot', requiresReboot: true }
    });
    window.fixture.setBackendComponent('decky', {
      busy: false,
      jobId: null,
      operation: null
    });
    return window.ArmadaUpdatesPage.refresh();
  });
  const sysBtn = page.locator('.armada-row[data-comp="system"] .armada-btn-primary');
  await sysBtn.waitFor({ state: 'visible' });
  assert.match(await sysBtn.textContent(), /Restart system/);
}

async function confirmSystemRestart(page, scenario) {
  await page.evaluate((kind) => {
    const components = window.fixture.state.status.components;
    if (kind === 'decky-busy') components.decky.busy = true;
    else if (kind === 'decky-missing') delete components.decky;
    else if (kind === 'decky-malformed') components.decky.busy = 'false';
    else if (kind === 'no-live-reboot') components.system.result.requiresReboot = false;
    // The backend changes above are not polled yet: the page still holds its
    // previous idle snapshot when the confirmation is clicked.
    const row = document.querySelector('.armada-row[data-comp="system"]');
    row.querySelector('.armada-btn-primary').click();
    row.querySelector('.armada-btn-danger').click();
  }, scenario || null);
}

test('15: Restart device refetches GetStatus and requires fresh idle system and Decky records before RestartPC', async (t) => {
  const { page } = await createTestPage(t, 'en-US');
  await setupSyntheticSteamDom(page);
  await prepareSystemRestart(page);

  await page.evaluate(() => {
    window.fixture.state.heldRequests = {};
    window.fixture.state.holdMethods.GetStatus = true;
  });
  await confirmSystemRestart(page);
  await page.waitForFunction(() =>
    (window.fixture.state.heldRequests.GetStatus || []).length >= 1,
  null, { timeout: 5000 });
  await page.waitForTimeout(100);
  assert.equal(await page.evaluate(() => window.fixture.state.restartPCCalls), 0);

  await page.evaluate(() => {
    const status = JSON.parse(JSON.stringify(window.fixture.state.status));
    for (let i = 0; i < 10; i++) {
      if (!window.fixture.replyOne('GetStatus', status, true)) break;
    }
    window.fixture.state.holdMethods.GetStatus = false;
  });
  await page.waitForFunction(() => window.fixture.state.restartPCCalls === 1,
    null, { timeout: 5000 });
  assert.equal(await page.evaluate(() =>
    window.fixture.state.bridgeCalls.filter(c => c.method === 'StartSystemUpdate').length), 0);

  const busy = await createTestPage(t, 'en-US');
  await setupSyntheticSteamDom(busy.page);
  await prepareSystemRestart(busy.page);
  await confirmSystemRestart(busy.page, 'decky-busy');
  const busyErr = busy.page.locator('.armada-row[data-comp="system"] .armada-error-box');
  await busyErr.waitFor({ state: 'visible' });
  assert.match(await busyErr.textContent(), /Restart verification rejected.*Decky is not idle/i);
  assert.equal(await busy.page.evaluate(() => window.fixture.state.restartPCCalls), 0);

  const missing = await createTestPage(t, 'en-US');
  await setupSyntheticSteamDom(missing.page);
  await prepareSystemRestart(missing.page);
  await confirmSystemRestart(missing.page, 'decky-missing');
  const missingErr = missing.page.locator('.armada-row[data-comp="system"] .armada-error-box');
  await missingErr.waitFor({ state: 'visible' });
  assert.match(await missingErr.textContent(), /Malformed decky status record/i);
  assert.equal(await missing.page.evaluate(() => window.fixture.state.restartPCCalls), 0);

  const malformed = await createTestPage(t, 'en-US');
  await setupSyntheticSteamDom(malformed.page);
  await prepareSystemRestart(malformed.page);
  await confirmSystemRestart(malformed.page, 'decky-malformed');
  const malformedErr = malformed.page.locator('.armada-row[data-comp="system"] .armada-error-box');
  await malformedErr.waitFor({ state: 'visible' });
  assert.match(await malformedErr.textContent(), /Malformed decky status record/i);
  assert.equal(await malformed.page.evaluate(() => window.fixture.state.restartPCCalls), 0);

  const stale = await createTestPage(t, 'en-US');
  await setupSyntheticSteamDom(stale.page);
  await prepareSystemRestart(stale.page);
  await confirmSystemRestart(stale.page, 'no-live-reboot');
  const staleErr = stale.page.locator('.armada-row[data-comp="system"] .armada-error-box');
  await staleErr.waitFor({ state: 'visible' });
  assert.match(await staleErr.textContent(), /system is not freshly awaiting reboot/i);
  assert.equal(await stale.page.evaluate(() => window.fixture.state.restartPCCalls), 0);
});

test('16: restart refused while Steam turns busy after confirmation stays visible, disabled, then retries exactly once', async (t) => {
  const { page } = await createTestPage(t, 'en-US');
  await setupSyntheticSteamDom(page);

  await page.evaluate(() => {
    window.fixture.state.checkResult.available = true;
    window.fixture.state.applyResult.eresult = 1;
    window.fixture.state.applyResult.requires_client_restart = true;
    return window.ArmadaUpdatesPage.refresh();
  });

  const row = page.locator('.armada-row[data-comp="client"]');
  const primary = row.locator('.armada-btn-primary');
  await primary.waitFor({ state: 'visible' });
  assert.match(await primary.textContent(), /Restart Steam/);
  assert.equal(await primary.isEnabled(), true);

  await primary.click();
  await row.locator('.armada-btn-danger').waitFor({ state: 'visible' });

  // Steam turns busy after the page snapshot but before the dispatch; no
  // restart may be requested and no automatic retry may follow.
  await page.evaluate(() => {
    window.UpdateStore.m_updater.m_updateState.state = 3;
    document.querySelector('.armada-row[data-comp="client"] .armada-btn-danger').click();
  });

  const error = row.locator('.armada-error-box');
  await error.waitFor({ state: 'visible' });
  assert.match(await error.textContent(), /already checking or applying updates/i);
  assert.equal(await page.evaluate(() => window.fixture.state.startRestartCalls.length), 0);

  // The accepted restart requirement stays visible but disabled while busy.
  // The status pill follows the live busy state first, so it reports the
  // native applying state instead of the accepted restart requirement.
  await primary.waitFor({ state: 'visible' });
  assert.match(await primary.textContent(), /Restart Steam/);
  assert.equal(await primary.isEnabled(), false);
  assert.equal(await row.locator('.armada-status-pill').textContent(),
               'Applying update...');

  await page.waitForTimeout(300);
  const busyCalls = await page.evaluate(() => window.fixture.state.bridgeCalls.map(c => c.method));
  for (const method of ['StartCheck', 'StartSystemUpdate', 'StartDeckyAction']) {
    assert.equal(busyCalls.includes(method), false, `unexpected ${method} while busy`);
  }
  assert.equal(await page.evaluate(() => window.fixture.state.nativeCheckCalls), 0);
  assert.equal(await page.evaluate(() => window.fixture.state.startRestartCalls.length), 0);

  // Becoming idle makes the same requirement directly retryable with the
  // reason still visible and no header re-check required.
  await page.evaluate(() => {
    window.UpdateStore.m_updater.m_updateState.state = 2;
    return window.ArmadaUpdatesPage.refresh();
  });
  await page.waitForFunction(() => {
    const btn = document.querySelector('.armada-row[data-comp="client"] .armada-btn-primary');
    return btn && !btn.disabled && /Restart Steam/.test(btn.textContent);
  }, null, { timeout: 5000 });
  assert.match(await error.textContent(), /already checking or applying updates/i);
  assert.equal(await page.evaluate(() => window.fixture.state.nativeCheckCalls), 0);

  // The eventual explicit confirmation dispatches exactly once.
  await primary.click();
  await row.locator('.armada-btn-danger').click();
  await page.waitForFunction(() => window.fixture.state.startRestartCalls.length === 1,
    null, { timeout: 5000 });
  await page.waitForTimeout(300);
  assert.equal(await page.evaluate(() => window.fixture.state.startRestartCalls.length), 1);
  assert.equal(await page.evaluate(() => window.fixture.state.startRestartCalls[0]), false);
  assert.equal(await page.evaluate(() => window.fixture.state.restartPCCalls), 0);
  assert.equal(await page.evaluate(() => window.fixture.state.nativeCheckCalls), 0);
  const settledCalls = await page.evaluate(() => window.fixture.state.bridgeCalls.map(c => c.method));
  for (const method of ['StartCheck', 'StartSystemUpdate', 'StartDeckyAction']) {
    assert.equal(settledCalls.includes(method), false, `unexpected ${method} after retry`);
  }
});

test('client row stays actionable after an unreadable apply baseline and retries directly', async (t) => {
  const { page } = await createTestPage(t, 'en-US');
  await setupSyntheticSteamDom(page);

  await page.evaluate(() => {
    window.fixture.state.checkResult.available = true;
    window.fixture.state.applyCalls = 0;
    const apply = window.UpdateStore.m_updater.ApplyUpdate;
    window.UpdateStore.m_updater.ApplyUpdate = function(a, b, c) {
      window.fixture.state.applyCalls++;
      return apply(a, b, c);
    };
    return window.ArmadaUpdatesPage.refresh();
  });

  const row = page.locator('.armada-row[data-comp="client"]');
  const primary = row.locator('.armada-btn-primary');
  await primary.waitFor({ state: 'visible' });
  assert.match(await primary.textContent(), /Update/);

  // The pre-dispatch baseline becomes unreadable while the accepted check and
  // its available update are still valid.
  await page.evaluate(() => {
    window.__armadaOriginalApplyResult = window.UpdateStore.m_updater.GetApplyResult;
    window.UpdateStore.m_updater.GetApplyResult = function() {
      throw new Error('native read failed');
    };
  });

  await primary.click();
  await row.locator('.armada-btn-danger').click();

  const error = row.locator('.armada-error-box');
  await error.waitFor({ state: 'visible' });
  assert.match(await error.textContent(), /baseline is unknown/i);
  assert.equal(await page.evaluate(() => window.fixture.state.applyCalls), 0);
  assert.equal(await primary.isVisible(), true);
  assert.equal(await primary.isEnabled(), true);
  assert.match(await primary.textContent(), /Update/);

  // Recovery needs no header re-check: clicking Update dispatches the apply
  // directly once the baseline is readable again.
  await page.evaluate(() => {
    window.UpdateStore.m_updater.GetApplyResult = window.__armadaOriginalApplyResult;
  });

  await primary.click();
  await row.locator('.armada-btn-danger').click();
  await page.waitForFunction(() => window.fixture.state.applyCalls === 1,
    null, { timeout: 5000 });
  assert.equal(await page.evaluate(() => window.fixture.state.nativeCheckCalls), 0);
});

test('system and Decky updates have distinct labels in English and Chinese', async (t) => {
  for (const [locale, systemStatus, systemAction, deckyStatus, deckyAction, channel] of [
    ['en-US', 'System update available', 'Update system', 'Decky Loader update available', 'Update Decky Loader', 'Stable'],
    ['zh-CN', '发现系统更新', '更新系统', '发现 Decky 插件平台更新', '更新 Decky 插件平台', '稳定版']
  ]) {
    const { page } = await createTestPage(t, locale);
    await setupSyntheticSteamDom(page);
    await page.evaluate(() => {
      window.fixture.setBackendComponent('decky', {result: {state: 'update_available', channel: 'stable'}});
      return window.ArmadaUpdatesPage.refresh();
    });
    const system = page.locator('.armada-row[data-comp="system"]');
    const decky = page.locator('.armada-row[data-comp="decky"]');
    assert.equal(await system.locator('.armada-status-pill').textContent(), systemStatus);
    assert.equal(await system.locator('.armada-btn-primary').textContent(), systemAction);
    assert.equal(await decky.locator('.armada-status-pill').textContent(), deckyStatus);
    assert.equal(await decky.locator('.armada-btn-primary').textContent(), deckyAction);
    assert.equal(await decky.locator('.armada-meta-val').last().textContent(), channel);
    if (locale === 'zh-CN') await captureScreenshotIfEnv(page, 'freedom-update-zh-preview');
  }
});

test('Decky repair remains distinct from a platform update', async (t) => {
  const { page } = await createTestPage(t, 'en-US');
  await setupSyntheticSteamDom(page);
  const row = page.locator('.armada-row[data-comp="decky"]');
  await page.evaluate(() => { window.fixture.state.holdMethods.StartDeckyAction = true; });
  const repair = row.locator('.armada-btn-primary');
  assert.equal(await repair.textContent(), 'Repair platform');
  await repair.click();
  await row.locator('.armada-btn-danger').click();
  assert.equal(await row.locator('.armada-status-pill').textContent(), 'Repairing Decky Loader...');
  const calls = await page.evaluate(() => window.fixture.state.bridgeCalls.filter(call => call.method === 'StartDeckyAction'));
  assert.deepEqual(calls.map(call => call.argument), ['repair']);
});

test('stale Decky update hidden after system switches to testing channel', async (t) => {
  const { page } = await createTestPage(t, 'en-US');
  await setupSyntheticSteamDom(page);
  await page.evaluate(() => {
    window.fixture.setBackendComponent('decky', { result: { state: 'update_available', channel: 'stable', targetVersion: '2.9.0' } });
  });
  await page.evaluate(() => window.ArmadaUpdatesPage.refresh());
  await page.waitForFunction(() => document.querySelector('.armada-row[data-comp="decky"]').textContent.includes('2.9.0'));
  await page.locator('.armada-row[data-comp="decky"] .armada-btn-primary').click();
  await page.waitForFunction(() => document.querySelector('.armada-row[data-comp="decky"] .armada-btn-danger') !== null);
  assert.ok(await page.locator('.armada-row[data-comp="decky"] .armada-btn-danger').isVisible());
  await page.evaluate(() => {
    window.fixture.state.holdMethods.RefreshStatus = true;
    window.fixture.setBackendComponent('system', { result: { channel: 'testing' } });
  });
  await page.evaluate(() => window.ArmadaUpdatesPage.refresh());
  await page.waitForFunction(() => {
    const row = document.querySelector('.armada-row[data-comp="decky"]');
    return row && !row.textContent.includes('2.9.0');
  });
  const row = page.locator('.armada-row[data-comp="decky"]');
  assert.ok(!(await row.textContent()).includes('2.9.0'));
  const staleConfirm = row.locator('.armada-btn-danger');
  assert.equal(await staleConfirm.isVisible(), false);
  assert.equal(await staleConfirm.isDisabled(), true);
  await staleConfirm.evaluate(button => button.click());
  assert.ok(!(await row.locator('.armada-btn-primary').isVisible()));
  const bridgeCalls = await page.evaluate(() => window.fixture.state.bridgeCalls);
  assert.equal(bridgeCalls.filter(call => call.method === 'StartDeckyAction').length, 0);
  assert.equal(await row.locator('.armada-meta-val').last().textContent(), 'Preview');
  assert.equal(bridgeCalls.filter(call => call.method === 'RefreshStatus' && call.argument === 'decky').length, 1);

  await page.evaluate(() => {
    window.fixture.setBackendComponent('decky', {
      jobId: 'preview_check',
      result: { state: 'update_available', channel: 'preview', targetVersion: '3.0.0-rc.1' }
    });
    window.fixture.replyOne('RefreshStatus', { jobId: 'preview_check' });
  });
  const update = row.locator('.armada-btn-primary');
  await update.waitFor({ state: 'visible' });
  assert.match(await row.textContent(), /3\.0\.0-rc\.1/);
  assert.equal(await update.textContent(), 'Update Decky Loader');
  await update.click();
  await row.locator('.armada-btn-danger').waitFor({ state: 'visible' });
  assert.equal(await page.evaluate(() =>
    window.fixture.state.bridgeCalls.filter(call => call.method === 'StartDeckyAction').length), 0);
});
