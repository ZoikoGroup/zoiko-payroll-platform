// Item 4: Save changes / Discard live in the policy tab bar, sticky, with the unsaved count; no bottom bar; leave-page warning.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const pol = readFileSync(new URL("../src/modules/payroll/PayrollPolicy/PayrollPolicyPage.jsx", import.meta.url), "utf8");
assert.ok(!pol.includes("<SaveBar") && !pol.includes("function SaveBar") && !pol.includes("sticky bottom-4"), "bottom bar removed");
const bar = pol.slice(pol.indexOf('data-testid="policy-tab-bar"'), pol.indexOf("{/* General */}"));
assert.ok(pol.includes("sticky top-16"), "tab bar is sticky");
assert.ok(bar.includes("{tabs.map(") && bar.includes("<SaveControls"), "Save controls sit in the same bar as the tabs (right of Integrations)");
assert.ok(bar.indexOf("{tabs.map(") < bar.indexOf("<SaveControls"));
assert.ok(pol.includes("unsaved change") && pol.includes('data-testid="policy-unsaved-count"') && pol.includes("Save changes") && pol.includes("Discard"));
assert.ok(pol.includes('addEventListener("beforeunload"') && pol.includes("You have unsaved policy changes") && pol.includes('document.addEventListener("click", onClick, true)'));
assert.ok(!pol.includes("bottom of the page"), "copy no longer points at the bottom");

// Back guard behaviour with a fake window/history
import { installBackGuard } from "../src/modules/payroll/PayrollPolicy/unsavedBackGuard.js";
function fakeWin() {
  const w = { pushes: 0, backs: 0, listeners: [], location: { href: "http://x/payroll/policy" },
    history: { pushState() { w.pushes++; }, back() { w.backs++; } },
    addEventListener(t, f) { if (t === "popstate") w.listeners.push(f); }, removeEventListener(t, f) { w.listeners = w.listeners.filter((x) => x !== f); },
    pop() { w.listeners.slice().forEach((f) => f()); } };
  return w;
}
let w = fakeWin(); let ok = false;
const off = installBackGuard(w, () => ok);
assert.equal(w.pushes, 1, "guard entry pushed");
w.pop(); assert.equal(w.pushes, 2, "cancel re-pushes the current entry"); assert.equal(w.backs, 0, "cancel stays on the page");
w.pop(); assert.equal(w.pushes, 3, "Back keeps warning after a cancel");
ok = true; w.pop(); assert.equal(w.backs, 1, "confirm leaves (one more Back)"); assert.equal(w.listeners.length, 0, "guard removed after leaving");
w = fakeWin(); const off2 = installBackGuard(w, () => false); off2(); w.pop(); assert.equal(w.pushes, 1, "removed guard does nothing"); off();
assert.ok(pol.includes("installBackGuard(window"), "page installs the Back guard only while dirty");
console.log("policy save-controls validation passed");
