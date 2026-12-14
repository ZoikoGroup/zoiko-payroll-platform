// Item 5: date/time picker icons must be visible in dark mode - the dark theme sets color-scheme: dark on the root and on every picker type.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const css = readFileSync(new URL("../src/index.css", import.meta.url), "utf8");
const dark = css.slice(css.lastIndexOf(":root { color-scheme: light; }"));
assert.ok(dark.includes(":root { color-scheme: light; }"), "light theme keeps light controls");
for (const sel of ['.dark,', '.dark input[type="date"]', '.dark input[type="time"]', '.dark input[type="datetime-local"]', '.dark input[type="month"]', '.dark input[type="week"]']) {
  assert.ok(dark.includes(sel), `dark rule covers ${sel}`);
}
assert.ok(/color-scheme:\s*dark;/.test(dark), "dark rule sets color-scheme: dark");
console.log("dark picker validation passed");
