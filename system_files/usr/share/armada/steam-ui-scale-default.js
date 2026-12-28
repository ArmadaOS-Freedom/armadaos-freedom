// SPDX-License-Identifier: GPL-2.0-or-later
async function setY700SteamScaleDefault(scale) {
    if (window !== window.top || location.origin !== "https://steamloopback.host"
        || globalThis.SteamUIStore?.IsGamepadUIWindowActive?.() !== true) return null;

    const windowAPI = globalThis.SteamClient?.Window;
    const settings = () => globalThis.settingsStore?.settings;
    const state = settings();
    if (state?.bDisplayIsUsingAutoScale === false) return {status: "user-setting"};
    if (state?.bDisplayIsUsingAutoScale !== true || !state.strDisplayName
        || !Number.isFinite(state.flMinDisplayScaleFactor) || !Number.isFinite(state.flMaxDisplayScaleFactor)
        || scale < state.flMinDisplayScaleFactor || scale > state.flMaxDisplayScaleFactor
        || typeof windowAPI?.SetGamepadUIAutoDisplayScale !== "function"
        || typeof windowAPI?.SetGamepadUIManualDisplayScaleFactor !== "function") return null;

    // Use the same two calls as Steam's display settings. Steam owns persistence
    // and the user can subsequently move the slider or turn automatic scaling back on.
    const display = state.strDisplayName;
    await windowAPI.SetGamepadUIAutoDisplayScale(false);
    const current = settings();
    if (current?.strDisplayName !== display) return null;
    await windowAPI.SetGamepadUIManualDisplayScaleFactor(scale);

    // Steam publishes the new values asynchronously through its settings store.
    for (let n = 0; n < 20; n++) {
        const updated = settings();
        if (updated?.strDisplayName !== display) return null;
        if (updated.bDisplayIsUsingAutoScale === false
            && Math.abs(updated.flCurrentDisplayScaleFactor - scale) <= 0.02) {
            return {status: "applied", auto: false, scale: updated.flCurrentDisplayScaleFactor};
        }
        await new Promise(resolve => setTimeout(resolve, 100));
    }
    return null;
}
