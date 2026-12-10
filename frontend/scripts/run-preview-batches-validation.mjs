// 2026-12-03 production fixes:
//  - Run preview / creation in batches (previewBatches.js): a 449-employee
//    German run in one request ran past the proxy timeout ("Failed to fetch").
//  - German sign-up: the Steuernummer is the required ID (jurisdictionTax.js),
//    the asterisk follows `required` (not `primary`), and the step check
//    (registerValidation.js) refuses an empty required ID.
import { readFileSync } from "node:fs";
import { resolve, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const SRC = resolve(__dirname, "..", "src");
const load = (p) => import(pathToFileURL(resolve(SRC, p)).href);
const read = (p) => readFileSync(resolve(SRC, p), "utf-8");

const b = await load("modules/payroll/PayRollRuns/previewBatches.js");
const tax = await load("utils/jurisdictionTax.js");

let passed = 0;
const failures = [];
function check(name, ok) {
  if (ok) passed += 1;
  else failures.push(name);
}

// ── batching ────────────────────────────────────────────────────────────
const ids = Array.from({ length: 449 }, (_, i) => i + 1);
const chunks = b.chunkIds(ids);
check("449 employees -> 9 batches of at most 50", chunks.length === 9 && chunks.every((c) => c.length <= 50));
check("batches keep every id once, in order", chunks.flat().join(",") === ids.join(","));
check("no ids -> no batches", b.chunkIds([]).length === 0);

const part = (emps, country, gross, blocked = 0) => ({
  employees: emps.map((id) => ({ employeeId: id, country })),
  totals: { count: emps.length - blocked, totalGross: gross, totalTax: 10, totalContributions: 5, totalNet: gross - 15 },
  totalsByCountry: [{ country, currency: country === "DE" ? "EUR" : "MYR", count: emps.length - blocked, totalGross: gross,
    totalTax: 10, totalContributions: 5, totalNet: gross - 15 }],
  calculationMode: "standard",
});
const merged = b.mergePreviewResults([part([1, 2], "DE", 100), part([3], "MY", 50), part([4], "DE", 30)]);
check("merge concatenates employees", merged.employees.map((e) => e.employeeId).join(",") === "1,2,3,4");
check("merge sums totals", merged.totals.count === 4 && merged.totals.totalGross === 180 && merged.totals.totalNet === 135);
check("merge sums per country in first-seen order",
  merged.totalsByCountry.map((r) => `${r.country}:${r.count}:${r.totalGross}:${r.currency}`).join("|") === "DE:3:130:EUR|MY:1:50:MYR");
check("merge keeps calculationMode", merged.calculationMode === "standard");
check("merge of nothing is null", b.mergePreviewResults([]) === null);
const summaries = b.mergePreviewResults([
  { ...part([1, 2], "DE", 0, 2), blockedSummary: [{ code: "DE_PAP", count: 2, message: "PAP missing" }] },
  { ...part([3, 4, 5], "DE", 0, 3), blockedSummary: [{ code: "DE_PAP", count: 1, message: "PAP missing" },
    { code: "UNEXPECTED_ERROR", count: 2, message: "unexpected" }] },
]);
check("blockedSummary counts are added up per reason across batches",
  summaries.blockedSummary.map((g) => `${g.code}:${g.count}`).join(",") === "DE_PAP:3,UNEXPECTED_ERROR:2");

let calls = 0;
const progress = [];
const out = await b.previewInBatches(async (batch) => {
  calls += 1;
  if (calls === 2) throw new Error("Failed to fetch");
  return part(batch, "DE", batch.length * 10);
}, Array.from({ length: 120 }, (_, i) => i + 1), { onProgress: (done, total) => progress.push(`${done}/${total}`) });
check("one failed batch keeps the others' rows", calls === 3 && out.employees.length === 70);
check("failed batch is reported with its ids and message",
  out.failedBatches.length === 1 && out.failedBatches[0].ids.length === 50 && out.failedBatches[0].message === "Failed to fetch");
check("progress reported after every batch", progress.join(",") === "50/120,100/120,120/120");
let threw = null;
try {
  await b.previewInBatches(async () => { throw new Error("Weekly pay isn't supported for IN"); }, [1, 2, 3]);
} catch (err) { threw = err; }
check("when every batch fails, the server's reason is thrown", threw?.message === "Weekly pay isn't supported for IN");

const page = read("modules/payroll/PayRollRuns/PayrollRunsPage.jsx");
check("wizard previews through previewInBatches", page.includes("previewInBatches(") && page.includes("setPreviewProgress"));
check("wizard creates the run in batches and resumes after a failed batch",
  page.includes("chunkIds(pending)") && page.includes("createdEmployeeIdsRef.current.add(empId)"));
check("Calculate step shows batch progress",
  read("modules/payroll/PayRollRuns/RunDetailPage.jsx").includes("Calculating ${previewProgress.done} of ${previewProgress.total} employees"));

// ── German registration IDs ─────────────────────────────────────────────
const de = Object.fromEntries(tax.getJurisdictionTaxFields("DE").map((f) => [f.key, f]));
check("Steuernummer is the required + primary German ID", de.steuernummer?.required === true && de.steuernummer?.primary === true);
check("USt-IdNr. and HRB are optional", !de.ust_idnr?.required && !de.ust_idnr?.primary && !de.hrb?.required);
check("Steuernummer is listed first", tax.getJurisdictionTaxFields("DE")[0].key === "steuernummer");
const steuernummern = ["93815/08152", "181/815/08155", "21/815/08150", "048/815/08155", "75 815 08152", "02/815/08156",
  "013 815 08153", "079/815/08151", "24/815/08151", "133/8150/8159", "22/815/0815/4", "010/815/08182", "201/123/12340",
  "101/815/08154", "29/815/08158", "151/815/08156", "2893081508152"];
check("every state's Steuernummer layout and the ELSTER form pass",
  steuernummern.every((v) => tax.isJurisdictionTaxValueValid(de.steuernummer, v)));
check("a VAT ID or a short number is not a Steuernummer",
  ["DE312345678", "123/45", "12345678901234", "143//123/45678"].every((v) => !tax.isJurisdictionTaxValueValid(de.steuernummer, v)));
check("no other country marks an ID required (the asterisk used to follow `primary`)",
  ["IN", "US", "UK", "AU", "FR", "IE"].every((c) => tax.getJurisdictionTaxFields(c).every((f) => !f.required)));

const backend = (() => { try { return readFileSync(resolve(__dirname, "..", "..", "backend", "app", "core", "jurisdiction.py"), "utf-8"); } catch { return null; } })();
if (backend) {
  const deBlock = backend.slice(backend.indexOf('"DE": {'), backend.indexOf('"FR": {'));
  check("backend DE schema: Steuernummer first, required and primary",
    deBlock.indexOf('"steuernummer"') < deBlock.indexOf('"ust_idnr"') && /"key": "steuernummer"[\s\S]*?"primary": True,\s*"required": True/.test(deBlock));
  check("backend and frontend Steuernummer patterns are the same",
    deBlock.includes(`r"${de.steuernummer.pattern}"`));
}

const step = read("components/auth/register/OrganizationStep.jsx");
check("registration asterisk follows `required`", step.includes("required={Boolean(f.required)}") && !step.includes("required={f.primary}"));
// registerValidation.js uses Vite-style extensionless imports (not loadable
// by plain node), so its required-ID rule is checked by source here.
const regValidation = read("components/auth/register/registerValidation.js");
check("the registration step refuses an empty required ID",
  regValidation.includes("for (const field of getJurisdictionTaxFields(form.country))")
  && regValidation.includes("if (field.required && !String(form.taxIdentifiers?.[field.key] || \"\").trim())"));
check("Compliance form pre-fills the primary field only from a matching legacy tax no.",
  read("modules/payroll/Compliances/ComplianceForm.jsx").includes("isJurisdictionTaxValueValid(f, legacyTaxNo)"));

// ── Payslip Payment Mode labels match backend bank_routing.py ───────────
{
  const bankFields = read("modules/payroll/Payroll_Employees/bankFieldsFor.js");
  const parsePaymentMap = (src) => {
    const start = src.indexOf("PAYMENT_MODE_LABEL = {");
    const end = src.indexOf("};", start) === -1 ? src.indexOf("}", start) : src.indexOf("};", start);
    const block = src.slice(start, end);
    return Object.fromEntries(
      [...block.matchAll(/^\s*(?:"([A-Z]{2})"|([A-Z]{2})):\s*"([^"]+)"/gm)].map((m) => [m[1] || m[2], m[3]]),
    );
  };
  const feMap = parsePaymentMap(bankFields);
  check("frontend PAYMENT_MODE_LABEL includes the 6 added jurisdictions (HK, SG, SE, IT, JP, NZ)",
    feMap.HK === "FPS / Autopay" && feMap.SG === "GIRO / FAST" && feMap.SE === "Bankgiro"
    && feMap.IT === "SEPA" && feMap.JP === "Zengin" && feMap.NZ === "Direct Credit");

  const bankRouting = (() => {
    try { return readFileSync(resolve(__dirname, "..", "..", "backend", "app", "modules", "payroll", "bank_routing.py"), "utf-8"); }
    catch { return null; }
  })();
  if (bankRouting) {
    const beMap = parsePaymentMap(bankRouting);
    const beKeys = Object.keys(beMap).sort();
    const feKeys = Object.keys(feMap).sort();
    check(`frontend PAYMENT_MODE_LABEL matches backend bank_routing.py (${beKeys.length} countries)`,
      beKeys.length >= 30 && beKeys.join(",") === feKeys.join(",") && beKeys.every((k) => feMap[k] === beMap[k]));
  }

  check("bankPaymentModeLabel/payslipPaymentModeText do not gate on BANK_ROUTING_COUNTRIES",
    !bankFields.includes("PAYMENT_MODE_LABEL[normalizeCountry(country)]")
    && bankFields.includes("export function payslipPaymentModeText("));

  const stub = read("modules/payroll/PaySlips/PayslipStub.jsx");
  check("PayslipStub has no UK-only 'BACS' special case and uses payslipPaymentModeText",
    !/isUk\s*\?\s*["']BACS["']/.test(stub) && stub.includes("payslipPaymentModeText("));
}

// ── Calculated with fallbacks (2026-12-04, Ireland emergency week / MyFutureFund) ──
{
  const merged2 = b.mergePreviewResults([
    { ...part([1], "IE", 100), employees: [{ employeeId: 1, country: "IE", warnings: ["Emergency tax: week 1 derived"] }] },
    { ...part([2], "IE", 100), employees: [{ employeeId: 2, country: "IE", warnings: [] }] },
  ]);
  check("batch merge keeps each row's warnings",
    merged2.employees[0].warnings.length === 1 && merged2.employees[1].warnings.length === 0);
  const detail = read("modules/payroll/PayRollRuns/RunDetailPage.jsx");
  check("preview rows carry the server's warnings", detail.includes("warnings: Array.isArray(e.warnings) ? e.warnings : []"));
  check("a banner names employees calculated with fallbacks",
    detail.includes('data-testid="warnings-banner"') && detail.includes("calculated with fallbacks"));
check("the warnings banner names each employee on a fallback with the reason and what to do (France neutral PAS default), and has no dismiss control",
  detail.includes('data-testid="warnings-banner-list"') && /e\.warnings\[0\]/.test(detail) && !/warnings-banner[\s\S]{0,1500}(onClick|dismiss)/i.test(detail.slice(detail.indexOf('data-testid="warnings-banner"'), detail.indexOf('data-testid="warnings-banner"') + 1500)));
  const table = read("modules/payroll/PayRollRuns/RunsTable.jsx");
  check("a calculated row with warnings shows 'Calculated, check' and the first warning",
    table.includes('data-testid="warning-status"') && table.includes("Calculated, check") && table.includes('data-testid="warning-reason"'));
}

// ── Component-level skip-and-continue (2026-12-06) ──
{
  const detail = read("modules/payroll/PayRollRuns/RunDetailPage.jsx");
  check("preview rows carry the skipped components", detail.includes("skippedComponents: Array.isArray(e.skippedComponents)"));
  const table = read("modules/payroll/PayRollRuns/RunsTable.jsx");
  check("a row lists the components not calculated", table.includes('data-testid="skipped-components"') && table.includes("Not calculated:"));
  const stub = read("modules/payroll/PaySlips/PayslipStub.jsx");
  check("the payslip shows the components not calculated",
    stub.includes('data-testid="payslip-calculation-warnings"') && stub.includes("Components not calculated"));
}

// ── Update Employees: country payroll facts (2026-12-07) ──
{
  const panel = read("modules/payroll/Payroll_Employees/EmployeeBulkEditPanel.jsx");
  check("Update Employees offers the country's payroll facts", panel.includes("REGISTRY_FIELD_SPECS") && panel.includes("countryFactFields(commonCountry)"));
  check("country facts are validated like the fill-in sheet", panel.includes("validateOneField(field.spec"));
  check("country facts are saved as compliance fields", panel.includes("patch.complianceFields"));
}

if (failures.length) {
  console.error(`run-preview-batches validation: ${failures.length} failed, ${passed} passed`);
  for (const f of failures) console.error(`  ✗ ${f}`);
  process.exit(1);
}
console.log(`run-preview-batches validation: ${passed} checks passed`);
