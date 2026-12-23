import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { Buffer } from "node:buffer";
import { test } from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/armada-apps/lib/focus.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext } });
const { appFocusId, focusPage, handlePageBack, restoreMenuFocus, returnFocusAfterMenu, forgetMenuFocus } =
  await import(`data:text/javascript;base64,${Buffer.from(outputText).toString("base64")}`);

globalThis.CSS = { escape: (text) => text.replace(/:/g, "\\:") };

function panel() {
  const frames = [], timers = [], moves = [], rows = new Map();
  const doc = { activeElement: null, defaultView: {
    requestAnimationFrame: (callback) => frames.push(callback),
    setTimeout: (callback) => timers.push(callback),
  } };
  function add(id) {
    const button = {
      ownerDocument: doc,
      focus: (options) => {
        assert.deepEqual(options, { preventScroll: true });
        doc.activeElement = button;
        moves.push(["focus", id]);
      },
      scrollIntoView: (options) => {
        assert.deepEqual(options, { block: "nearest" });
        moves.push(["scroll", id]);
      },
    };
    rows.set(`[data-focus-id="${CSS.escape(id)}"]`, button);
    return button;
  }
  const first = add("applications");
  const root = {
    ownerDocument: doc,
    isConnected: true,
    contains: (node) => [...rows.values()].includes(node),
    querySelector: (selector) => selector === "button:not(:disabled)" ? first :
      rows.has(selector) ? { querySelector: (inner) => {
        assert.equal(inner, "button:not(:disabled)");
        return rows.get(selector);
      } } : null,
  };
  function flush() {
    while (frames.length || timers.length) (frames.shift() ?? timers.shift())();
  }
  return { add, first, root, doc, moves, frames, timers, flush };
}

test("B is consumed on subpages and a repeat or previously handled event does not navigate", () => {
  let backs = 0;
  const back = () => backs++;
  for (const [isRepeat, handled, expected] of [[false, false, 1], [true, false, 1], [false, true, 1]]) {
    const event = new CustomEvent("cancel", { cancelable: true, detail: { is_repeat: isRepeat } });
    if (handled) event.preventDefault();
    handlePageBack(event, back);
    assert.equal(backs, expected);
    assert.equal(event.defaultPrevented, true);
    assert.equal(event.cancelBubble, !handled);
  }
});

test("enter the first control and return to the exact category or Updates row", () => {
  const { add, doc, first, root } = panel();
  const category = add("compattools");
  const updates = add(":updates");
  focusPage(root, null);
  assert.equal(doc.activeElement, first);
  focusPage(root, "compattools");
  assert.equal(doc.activeElement, category);
  focusPage(root, ":updates");
  assert.equal(doc.activeElement, updates);
  focusPage(root, "removed-category");
  assert.equal(doc.activeElement, first);
});

test("menu return survives a panel remount and waits for Steam's focus handoff", () => {
  const original = panel();
  original.add(appFocusId("proton"));
  returnFocusAfterMenu("proton");
  original.root.isConnected = false;

  const { add, doc, first, root, moves, frames, timers, flush } = panel();
  const app = add(appFocusId("proton"));
  doc.activeElement = first;
  restoreMenuFocus(root);
  assert.equal(doc.activeElement, first);
  assert.equal(frames.length, 1);
  assert.equal(timers.length, 0);
  frames.shift()();
  assert.equal(doc.activeElement, first);
  assert.equal(timers.length, 1);
  timers.shift()();
  assert.equal(doc.activeElement, app);
  restoreMenuFocus(root);
  flush();
  assert.deepEqual(moves, [["focus", "app:proton"], ["scroll", "app:proton"]]);
});

test("don't move focus again if Steam already selected the row, it disappeared, or the panel lost focus", () => {
  const { add, doc, first, root, moves, flush } = panel();
  doc.activeElement = add(appFocusId("proton"));
  returnFocusAfterMenu("proton");
  restoreMenuFocus(root);
  flush();
  doc.activeElement = first;
  returnFocusAfterMenu("removed-app");
  restoreMenuFocus(root);
  flush();
  returnFocusAfterMenu("proton");
  restoreMenuFocus(root);
  doc.activeElement = {};
  flush();
  returnFocusAfterMenu("proton");
  doc.activeElement = first;
  restoreMenuFocus(root);
  forgetMenuFocus();
  flush();
  assert.deepEqual(moves, []);
});
