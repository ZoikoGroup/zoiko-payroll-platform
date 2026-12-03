// QA bug report 2026-11-18 / Bug 5. Fails when:
//   * any .jsx prints a literal "\uXXXX" because the escape sits in JSX text
//     (not inside {"..."} or a JS string) - the Payable Days "—" bug;
//   * the run review table drops the blocked state and shows "Ready" for rows
//     the server could not calculate.
import { readFileSync, readdirSync, statSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = join(resolve(dirname(fileURLToPath(import.meta.url)), ".."), "src");
const read = (p) => readFileSync(p, "utf-8").replace(/\r\n/g, "\n");
const walk = (d) => readdirSync(d).flatMap((n) => {
  const p = join(d, n);
  return statSync(p).isDirectory() ? walk(p) : [p];
});

const failures = [];
// JSX text = between ">" and "<" on one line, outside braces/quotes.
const JSX_TEXT_ESCAPE = />[^<>{}"'`=;()]*[\\]u[0-9a-fA-F]{4}[^<>{}]*</;
for (const f of walk(SRC).filter((p) => p.endsWith(".jsx"))) {
  read(f).split("\n").forEach((line, i) => {
    if (line.trim().startsWith("//") || line.trim().startsWith("*")) return;
    if (JSX_TEXT_ESCAPE.test(line)) failures.push(`${f}:${i + 1}: unicode escape in JSX text prints literally: ${line.trim()}`);
  });
}

const table = read(join(SRC, "modules/payroll/PayRollRuns/RunsTable.jsx"));
const detail = read(join(SRC, "modules/payroll/PayRollRuns/RunDetailPage.jsx"));
if (!/emp\.blocked/.test(table) || !/Blocked/.test(table)) failures.push("RunsTable no longer renders a Blocked status");
if (!/blockedReasonMessage/.test(detail)) failures.push("RunDetailPage drops blockedReasonMessage from preview rows");
if (/monthlyNet:\s*Number\(emp\.ctc\)\s*\/\s*12/.test(detail)) failures.push("fallback rows show CTC/12 as net pay when no preview exists");

if (failures.length) {
  console.error(`run-preview-display validation FAILED:\n- ${failures.join("\n- ")}`);
  process.exit(1);
}
console.log("run-preview-display validation passed");
