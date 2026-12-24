import type { GamepadEvent } from "@decky/ui";

export type PageFocus = { target: string | null };

export function handlePageBack(event: GamepadEvent, back: () => void) {
  if (event.defaultPrevented) return;
  event.preventDefault();
  event.stopPropagation();
  if (!event.detail?.is_repeat) back();
}

const BUTTON = "button:not(:disabled)";
let menuReturn: { target: string } | null = null;

export function appFocusId(appId: string) {
  return `app:${appId}`;
}

export function returnFocusAfterMenu(appId: string) {
  menuReturn = { target: appFocusId(appId) };
}

export function forgetMenuFocus() {
  menuReturn = null;
}

function findButton(root: HTMLElement, target: string) {
  return root.querySelector(`[data-focus-id="${CSS.escape(target)}"]`)
    ?.querySelector<HTMLButtonElement>(BUTTON);
}

function focusButton(button: HTMLButtonElement) {
  if (button === button.ownerDocument.activeElement) return;
  button.focus({ preventScroll: true });
  button.scrollIntoView({ block: "nearest" });
}

// Run on panel focus, not mount: QAM may remount the page behind the menu.
// Wait for Steam's focus handoff before moving actual focus, so it doesn't
// leave its initial control highlighted alongside the originating row.
export function restoreMenuFocus(root: HTMLElement) {
  const pending = menuReturn;
  if (!pending) return;
  const doc = root.ownerDocument;
  const view = doc.defaultView;
  view?.requestAnimationFrame(() => view.setTimeout(() => {
    if (pending !== menuReturn || !root.isConnected || !root.contains(doc.activeElement)) return;
    menuReturn = null;
    const button = findButton(root, pending.target);
    if (button) focusButton(button);
  }));
}

// Enter through the first control and return through the row that opened the
// subpage. If the catalog changed and the row disappeared, use the first one.
export function focusPage(root: HTMLElement, target: string | null) {
  const button = (target && findButton(root, target)) || root.querySelector<HTMLButtonElement>(BUTTON);
  if (button) focusButton(button);
}
