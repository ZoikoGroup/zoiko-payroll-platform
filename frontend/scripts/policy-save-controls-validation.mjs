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
console.log("policy save-controls validation passed");
