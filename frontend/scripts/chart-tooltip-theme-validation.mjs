// QA 2026-12-15: the Payslips dashboard charts used recharts' default <Tooltip />: a hard-coded white box with black
// text in dark mode. Every recharts <Tooltip> in the app must render a themed `content` (the shared ChartTooltip or a
// local component built on the surface/border/foreground tokens); a bare <Tooltip /> or a formatter-only one is refused.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = resolve(dirname(fileURLToPath(import.meta.url)), "..", "src");
const files = [];
(function walk(dir) {
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) walk(full);
    else if (/\.(jsx|js)$/.test(name)) files.push(full);
  }
})(SRC);

const failures = [];
let checked = 0;
for (const file of files) {
  const text = readFileSync(file, "utf-8");
  if (!/from "recharts"/.test(text)) continue;
  for (const m of text.matchAll(/<Tooltip\b([^>]*(?:\{[^}]*\}[^>]*)*)\/?>/g)) {
    checked += 1;
    if (!/\bcontent=/.test(m[1])) failures.push(`${file.slice(SRC.length + 1)}: <Tooltip${m[1]}> has no themed content`);
    // recharts also paints a hover "cursor" behind the hovered bar: its default is a solid light grey block, which is the
    // same white-box-in-dark-mode defect (seen in the real browser, 2026-12-17). The Payslips dashboard sets a translucent one.
    if (file.endsWith("PaySlips/tabs/DashboardTab.jsx") && !/\bcursor=/.test(m[1])) {
      failures.push(`${file.slice(SRC.length + 1)}: <Tooltip${m[1]}> has no themed hover cursor`);
    }
  }
}
const shared = readFileSync(join(SRC, "components/charts/ChartTooltip.jsx"), "utf-8");
if (!/bg-surface-muted/.test(shared) || !/text-foreground/.test(shared) || /#fff|white|black/i.test(shared)) {
  failures.push("ChartTooltip must use the theme tokens (bg-surface-muted / text-foreground), no hard-coded white or black");
}
// F3 (2026-12-21): the payroll dashboard charts use the shared tooltip too, so dark mode matches on every page.
for (const name of ["CostTrendChart.jsx", "BreakdownsChart.jsx"]) {
  const text = readFileSync(join(SRC, "modules/payroll/DashBoards", name), "utf-8");
  if (!/import ChartTooltip from "\.\.\/\.\.\/\.\.\/components\/charts\/ChartTooltip"/.test(text) || /function ChartTooltip\(/.test(text)) {
    failures.push(`${name}: must use the shared components/charts/ChartTooltip, not a local copy`);
  }
}
if (checked < 8) failures.push(`expected to check the dashboards' tooltips (found ${checked})`);
if (failures.length) { console.error("chart-tooltip-theme-validation FAILED:\n - " + failures.join("\n - ")); process.exit(1); }
console.log(`chart-tooltip-theme-validation: ok (${checked} tooltips)`);
