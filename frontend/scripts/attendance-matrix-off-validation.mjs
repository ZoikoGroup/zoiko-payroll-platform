#!/usr/bin/env node
/**
 * Attendance upload, Month / Year sheet: blank and "off" cells (2026-12-07 fix).
 *
 * normalizeAttStatus turns a blank or unknown value into "present", so the
 * matrix parser used to save every blank / "off" / weekend cell as a present
 * day. The parser now skips those cells before normalizing, and flags any
 * value that is not a known status instead of guessing "present". The two
 * value sets are pulled from the page source and evaluated here.
 */
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const page = readFileSync(resolve(__dirname, "..", "src/modules/payroll/Attendance/uploadParser.js"), "utf-8");

let passed = 0;
const failures = [];
const check = (name, ok) => (ok ? (passed += 1) : failures.push(name));

const grabSet = (name) => {
  const m = page.match(new RegExp(`const ${name} = new Set\\((\\[[\\s\\S]*?\\])\\);`));
  // eslint-disable-next-line no-new-func
  return m ? new Set(Function(`return ${m[1]};`)()) : null;
};
const off = grabSet("MATRIX_OFF_VALUES");
const known = grabSet("KNOWN_ATT_STATUS_VALUES");

check("off-value set exists", Boolean(off));
check("known-status set exists", Boolean(known));
if (off && known) {
  for (const v of ["", "off", "OFF".toLowerCase(), "wo", "holiday", "h", "weekend"]) check(`"${v}" is skipped`, off.has(v));
  for (const v of ["present", "p", "absent", "a", "leave", "half day", "lop"]) check(`"${v}" is a known status`, known.has(v));
  check("no value is both off and a status", [...off].every((v) => !known.has(v)));
  check("an unknown value is not silently known", !known.has("xyz") && !off.has("xyz"));
}

const parser = page.slice(page.indexOf("function parseMatrixSheet"), page.indexOf("if (workbook.SheetNames.length === 0)"));
const skipAt = parser.indexOf("if (MATRIX_OFF_VALUES.has(rawVal)) return;");
const normAt = parser.indexOf("normalizeAttStatus(rawRow[dh])");
check("matrix parser skips off/blank cells", skipAt > 0);
check("skip happens before normalizing to present", skipAt > 0 && normAt > skipAt);
check("unknown cell values are reported as errors", parser.includes("!KNOWN_ATT_STATUS_VALUES.has(rawVal)"));
check("old dead off-check is gone", !parser.includes('statusVal === "off"'));

if (failures.length) {
  console.error(`attendance-matrix-off-validation: ${failures.length} failed\n - ${failures.join("\n - ")}`);
  process.exit(1);
}
console.log(`attendance-matrix-off-validation: ${passed} checks passed`);
