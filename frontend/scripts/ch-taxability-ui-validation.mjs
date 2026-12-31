// Swiss earning classification, simplified 2026-12-03: one-click standard
// set, a saved rule governs at once, no source document.
import { readFileSync } from "node:fs";
import { resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const SRC = resolve(__dirname, "..", "src");
const read = (p) => readFileSync(resolve(SRC, p), "utf-8");

let passed = 0;
const failures = [];
const check = (name, ok) => (ok ? (passed += 1) : failures.push(name));

const tab = read("components/jurisdiction/switzerland/CHTaxabilityTab.jsx");
const svc = read("service/superAdminService.js");

check("no source document field or payload", !/sourceDocumentId|Source artifact|source document/i.test(tab));
check("no second-approver wording", !/other than its author/i.test(tab));
check("one-click button calls the apply-standard API",
  tab.includes("Apply standard Switzerland classification") && tab.includes("applyStandardSwissClassification()"));
check("service posts to taxability-rules/apply-standard",
  /applyStandardSwissClassification\s*=\s*\(\)\s*=>\s*_chRequest\(`\$\{CH_SA\}\/taxability-rules\/apply-standard`/.test(svc));
check("confirm text says existing rules are kept", tab.includes("Rules you already have are"));
check("new rule is saved (not created as Draft)", tab.includes(">Save<") && !tab.includes("(Draft)"));

const backend = (() => {
  try {
    return readFileSync(resolve(__dirname, "..", "..", "backend", "app", "modules", "payroll", "switzerland_service.py"), "utf-8");
  } catch { return null; }
})();
if (backend) {
  check("backend no longer requires a source document to approve", !backend.includes("needs a source document before it can be approved"));
  check("backend no longer requires a second Super Admin for a classification rule",
    !backend.includes("the rule must be approved by a Super Admin other than its author"));
  check("backend has the one-click standard set", backend.includes("def apply_standard_ch_classification("));
}

if (failures.length) {
  console.error(`ch-taxability UI validation: ${failures.length} failed, ${passed} passed`);
  for (const f of failures) console.error(`  ✗ ${f}`);
  process.exit(1);
}
console.log(`ch-taxability UI validation: ${passed} checks passed`);
