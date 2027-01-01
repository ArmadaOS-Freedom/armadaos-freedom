/* SPDX-License-Identifier: GPL-2.0-or-later */
(() => {
    // Current Valve Gamepad UI gives this route wrapper an 800 ms entry
    // transition (600 ms plus 200 ms delay), even with Reduce Motion on.
    // Do not change the exit transition or a different route, menu or game.
    const origin = 'https://steamloopback.host';
    if (self.origin !== origin || location.pathname !== '/index.html' ||
        opener?.location?.origin !== origin || typeof SteamClient !== 'object' || !document.head) return false;
    const id = 'armada-wuji-steam-settings-quick-fade';
    if (document.getElementById(id)) return true;
    const style = document.createElement('style');
    style.id = id;
    style.textContent = `
      .BasicUI #Main .MGaAv8PlvR1-fOSrJ7-Hk._2vPeXDfwKg2Vzg29KBnOIV.Cpk9b1-bcgEsXWaqIL6Oe:has([role="tab"][aria-controls$="/settings/audio_Content"]):has([role="tab"][aria-controls$="/settings/display_Content"]) {
        transition-delay: 0s !important;
        transition-duration: 64ms !important;
      }
    `;
    document.head.append(style);
    return true;
})()
