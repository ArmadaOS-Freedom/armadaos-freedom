// SPDX-License-Identifier: GPL-2.0-or-later
async function installY700Scale(scale) {
    const client = globalThis.SteamClient;
    const manager = globalThis.SystemDisplayManagerStore;
    const settings = () => globalThis.settingsStore?.settings;
    const inGameMode = () => globalThis.SteamUIStore?.IsGamepadUIWindowActive?.() === true;
    if (window !== window.top || location.origin !== "https://steamloopback.host" || !inGameMode()
        || !settings()?.strDisplayName || typeof manager?.GetState !== "function"
        || typeof client?._internal?.SetForceDeviceScaleFactor !== "function"
        || typeof client.Settings?.RegisterForSettingsChanges !== "function"
        || typeof client.System?.DisplayManager?.RegisterForStateChanges !== "function"
        || typeof client.Window?.SetGamepadUIManualDisplayScaleFactor !== "function") return false;

    async function panelActive() {
        let displays;
        try { displays = (await manager.GetState())?.displays; } catch { return null; }
        if (!displays?.length) return null;
        const panel = displays[0];
        return displays.length === 1 && panel.is_internal === true
            && panel.is_enabled === true && panel.is_primary === true;
    }

    let internal = await panelActive();
    if (internal === null) return false; // Let the startup helper retry after KMS settles.
    if (window.__armadaY700Scale) return true;

    let forced = false;
    let previous;
    // Steam can exit before CEF flushes localStorage. Keep this per machine and account.
    async function syncManual(state) {
        const storage = client.MachineStorage;
        if (!storage) return;
        try {
            if (!state.automatic) await storage.DeleteKey(state.key);
            else if (state.manual !== undefined) await storage.SetString(state.key, String(state.manual));
            else state.manual = Number(await storage.GetString(state.key));
        } catch {} // The live session still remembers the slider.
    }

    function update(s) {
        const current = s?.flCurrentDisplayScaleFactor;
        const automatic = s?.bDisplayIsUsingAutoScale;
        const valid = value => Number.isFinite(value)
            && value >= s.flMinDisplayScaleFactor && value <= s.flMaxDisplayScaleFactor;
        if (typeof automatic !== "boolean" || !s.strDisplayName || !valid(current)) return;

        // CEF reports the effective scale rounded to hundredths.
        const showing = value => Math.round(window.devicePixelRatio * 100) === Math.round(value * 100);
        if (!internal || !inGameMode() || !valid(scale)) {
            if (forced && showing(scale)) client._internal.SetForceDeviceScaleFactor(current);
            forced = false;
            previous = undefined;
            return;
        }

        const account = globalThis.g_PopupManager?.m_unCurrentAccountID;
        const key = "armada.y700.manualScale:" + account + ":" + s.strDisplayName;
        const last = previous?.key === key ? previous : undefined;
        if (automatic) {
            if (!last?.automatic) {
                // Keep the same object while loading. A new gesture gets its own state.
                previous = { key, automatic, manual: last?.manual };
                if (account) void syncManual(previous);
            }
            if (!showing(scale)) {
                client._internal.SetForceDeviceScaleFactor(scale);
                forced = true;
            }
            return;
        }

        forced = false;
        // A newer slider change may already be visible before its callback arrives.
        const restore = last?.automatic && current === s.flAutoDisplayScaleFactor && showing(current)
            && valid(last.manual) && current !== last.manual;
        previous = { key, automatic, manual: restore ? last.manual : current };
        if (last?.automatic && account) void syncManual(previous);
        if (restore) client.Window.SetGamepadUIManualDisplayScaleFactor(last.manual);
    }

    let revision = 0;
    async function displayChanged() {
        const id = ++revision;
        const active = await panelActive();
        if (id !== revision) return;
        internal = active === true;
        update(settings());
    }

    const listener = client.Settings.RegisterForSettingsChanges(update);
    try {
        const display = client.System.DisplayManager.RegisterForStateChanges(displayChanged);
        window.__armadaY700Scale = { listener, display };
    } catch (error) {
        listener.unregister();
        throw error;
    }
    update(settings());
    return true;
}
