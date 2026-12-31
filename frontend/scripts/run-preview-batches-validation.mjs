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
const read = (p) => readFileSync(resolve(SRC, p), "utf-8").replace(/\r\n/g, "\n");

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

// 2026-12-31: rows fill in batch by batch; each batch is announced before its request.
{
  const started = [];
  const soFar = [];
  let n = 0;
  await b.previewInBatches(async (batch) => {
    n += 1;
    if (n === 1) throw new Error("Failed to fetch");
    return part(batch, "DE", batch.length * 10);
  }, Array.from({ length: 120 }, (_, i) => i + 1), {
    onBatchStart: (ids) => started.push(`${ids[0]}-${ids[ids.length - 1]}`),
    onProgress: (_done, _total, merged) => soFar.push(merged),
  });
  check("each batch is announced before its request", started.join(",") === "1-50,51-100,101-120");
  check("while no batch has worked there are no rows so far", soFar[0] === null);
  check("rows so far grow batch by batch and carry the failed batch",
    soFar[1].employees.length === 50 && soFar[2].employees.length === 70
    && soFar[2].failedBatches.length === 1 && soFar[2].failedBatches[0].ids[0] === 1);
}
let threw = null;
try {
  await b.previewInBatches(async () => { throw new Error("Weekly pay isn't supported for IN"); }, [1, 2, 3]);
} catch (err) { threw = err; }
check("when every batch fails, the server's reason is thrown", threw?.message === "Weekly pay isn't supported for IN");

const page = read("modules/payroll/PayRollRuns/PayrollRunsPage.jsx");
check("wizard previews through previewInBatches", page.includes("previewInBatches(") && page.includes("setPreviewProgress"));
check("wizard creates the run in batches and resumes after a failed batch",
  page.includes("chunkIds(pending)") && page.includes("createdEmployeeIdsRef.current.add(empId)"));
{
  const detail = read("modules/payroll/PayRollRuns/RunDetailPage.jsx");
  const table = read("modules/payroll/PayRollRuns/RunsTable.jsx");
  const button = read("modules/payroll/PayRollRuns/ApproveRunButton.jsx");
  check("Calculate step: message and real progress while calculating",
    detail.includes("Calculating payroll for employees. Please wait…")
    && detail.includes("${previewProgress.done} of ${previewProgress.total} employees calculated"));
  check("Calculate step: totals wait for every employee (skeleton cards while calculating)", detail.includes('data-testid="totals-skeleton"'));
  check("rows waiting for their batch show Pending / Calculating with skeleton cells, a lost batch shows Failed",
    table.includes("Pending") && table.includes("Calculating") && table.includes('data-testid="calc-failed"')
    && table.includes("waiting ? <CellSkeleton") && detail.includes("calculationStatusOf({"));
  check("Recalculate: Recalculating… and no second calculation while one runs",
    detail.includes('"Recalculating…"') && page.includes("if (loadingPreview) return;"));
  check("Recalculate: the success message only when every employee came back",
    page.includes('if (await loadPreview(selectedEmployees)) addToast?.("Payroll recalculated from the server.", "success");'));
  check("Approve & Continue: Approving… and disabled while the run is created",
    detail.includes("Approving…") && detail.includes("disabled={loading || creatingRun ||"));
  check("Confirm & Create: one creation at a time, dialog open until the server answered, Retry on error",
    page.includes("if (creatingRunRef.current) return false;") && page.includes("if (await createRunAndAdvance()) setShowConfirmModal(false);")
    && page.includes('"Creating Payroll Run…"') && page.includes('createError ? "Retry" : "Confirm & Create"')
    && page.includes("disabled={Boolean(creatingRun)}"));
  check("Submit: Submitting Payroll…, one request at a time, success only from the server, status on screen sent",
    button.includes('"Submitting Payroll…"') && button.includes("if (busyRef.current || disabled) return;")
    && button.includes("await approveRun(runId, expectedStatus);") && detail.includes('expectedStatus="Draft"')
    && !page.includes('"Payroll run submitted successfully."'));
  check("Submit step no longer says funds are transferred at submit", !detail.includes("Irreversible Action") && detail.includes("No money is paid at this step"));
}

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
  // getRegistrationTaxFields = the same list minus Company-Compliance-only settings (2026-12-18).
  regValidation.includes("for (const field of getRegistrationTaxFields(form.country))")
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
  // Owner decision 2026-12-09: the warnings stay in the data but are no longer shown.
  check("no 'calculated with fallbacks' banner", !detail.includes('data-testid="warnings-banner"') && !detail.includes("calculated with fallbacks"));
  const table = read("modules/payroll/PayRollRuns/RunsTable.jsx");
  check("a calculated row with warnings shows Ready, not 'Calculated, check'",
    !table.includes('data-testid="warning-status"') && !table.includes("Calculated, check") && !table.includes('data-testid="warning-reason"'));
}

// ── Component-level skip-and-continue (2026-12-06) ──
{
  const detail = read("modules/payroll/PayRollRuns/RunDetailPage.jsx");
  check("preview rows carry the skipped components", detail.includes("skippedComponents: Array.isArray(e.skippedComponents)"));
  const table = read("modules/payroll/PayRollRuns/RunsTable.jsx");
  check("a row no longer lists components not calculated (2026-12-09)", !table.includes('data-testid="skipped-components"') && !table.includes("Not calculated:"));
  const stub = read("modules/payroll/PaySlips/PayslipStub.jsx");
  check("the payslip shows no 'components not calculated' box (2026-12-09)",
    !stub.includes('data-testid="payslip-calculation-warnings"') && !stub.includes("Components not calculated"));
}

// ── Update Employees: country payroll facts (2026-12-07) ──
{
  const panel = read("modules/payroll/Payroll_Employees/EmployeeBulkEditPanel.jsx");
  check("Update Employees offers the country's payroll facts", panel.includes("REGISTRY_FIELD_SPECS") && panel.includes("countryFactFields(commonCountry)"));
  check("country facts are validated like the fill-in sheet", panel.includes("validateOneField(field.spec"));
  check("country facts are saved as compliance fields", panel.includes("patch.complianceFields"));
}

// ── One pay period at a time (2026-12-15) ──
{
  const { periodProblem, periodFrom, periodOptions, lastCompletedPeriod, organizationToday } =
    await import("../src/modules/payroll/PayRollRuns/payPeriods.js");
  const problem = (schedule, periodStart, periodEnd, today, rules) => periodProblem({ schedule, periodStart, periodEnd }, today, rules);
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  const D15 = "2026-12-15";
  check("end before start", problem("Monthly", "2026-12-02", "2026-12-01", D15) === "Pay period end date cannot be before the start date.");
  check("dates from two periods", problem("Monthly", "2026-10-01", "2026-11-30", D15).includes("not one pay period"));
  check("a month crossing two calendar months", problem("Monthly", "2026-10-26", "2026-11-25", D15).includes("not one pay period"));
  check("current month refused", problem("Monthly", "2026-12-01", "2026-12-31", D15).includes("has not ended yet"));
  check("last completed month allowed", problem("Monthly", "2026-11-01", "2026-11-30", D15) === "");
  check("end = today refused", problem("Monthly", "2026-12-01", "2026-12-31", "2026-12-31").includes("2027-01-01"));
  check("the day after is allowed", problem("Monthly", "2026-12-01", "2026-12-31", "2027-01-01") === "");
  check("blank period refused", problem("Monthly", "", "", D15) === "Choose a pay period.");
  // Bug 17 (2026-12-28): the pay date must be in [period start, period end + 31 days].
  const payProblem = (payDate) => periodProblem({ schedule: "Monthly", periodStart: "2026-09-01", periodEnd: "2026-09-30", payDate }, D15);
  check("pay date before the period refused (Sep run paid 1 Jun)", payProblem("2026-06-01").includes("before the pay period"));
  check("pay date on the period end allowed", payProblem("2026-09-30") === "");
  check("pay date 31 days after allowed", payProblem("2026-10-31") === "");
  check("pay date 32 days after refused", payProblem("2026-11-01").includes("more than 31 days"));
  check("blank pay date refused", payProblem("") === "Choose a pay date.");
  check("no pay date passed: not checked", problem("Monthly", "2026-11-01", "2026-11-30", D15) === "");
  check("policy switch allows the current period, never a future one",
    problem("Monthly", "2026-12-01", "2026-12-31", D15, { allowUnfinished: true }) === ""
    && problem("Monthly", "2027-01-01", "2027-01-31", D15, { allowUnfinished: true }) !== "");
  check("31 / 30 / 28 / 29 day months", ["2026-01-01", "2026-04-01", "2026-02-01", "2028-02-01"].map((d) => periodFrom("Monthly", d).periodEnd.slice(8)).join() === "31,30,28,29");
  check("weekly and bi-weekly may cross two months", periodFrom("Weekly", "2026-11-28").periodEnd === "2026-12-04" && periodFrom("Bi-Weekly", "2026-12-25").periodEnd === "2027-01-07");
  check("semi-monthly halves", periodFrom("Semi-Monthly", "2028-02-16").periodEnd === "2028-02-29" && periodFrom("Semi-Monthly", "2026-02-10").periodEnd === "");
  check("default is the last completed period", same(lastCompletedPeriod("Monthly", "2027-01-01"), { periodStart: "2026-12-01", periodEnd: "2026-12-31" })
    && same(lastCompletedPeriod("Semi-Monthly", "2026-12-16"), { periodStart: "2026-12-01", periodEnd: "2026-12-15" })
    && lastCompletedPeriod("Weekly", D15).periodEnd === "2026-12-14");
  check("every listed period is a whole period", ["Monthly", "Semi-Monthly"].every((s) => periodOptions(s, D15).every((o) => periodFrom(s, o.periodStart).periodEnd === o.periodEnd && o.ended === (o.periodEnd < D15))));
  check("Mexican quincena only where allowed", problem("Monthly", "2026-06-01", "2026-06-15", D15, { halves: true }) === "" && problem("Monthly", "2026-06-01", "2026-06-15", D15) !== "");
  const late = new Date("2026-12-31T20:00:00Z");
  check("today is the organization's own day", organizationToday("Asia/Tokyo", late) === "2027-01-01" && organizationToday(null, late) === "2026-12-31" && organizationToday("Not/AZone", late) === "2026-12-31");
  const wizard = read("modules/payroll/PayRollRuns/RunDetailPage.jsx");
  check("Calculate is disabled for a bad period", wizard.includes("disabled={Boolean(period.error) || selectedEmployees.length === 0"));
  check("figures wait for both checks", wizard.includes('readinessStatus === "ready" && (!attendance || Boolean(attendance.readiness))') && wizard.split("{checksDone && (<>").length === 3);
  check("Approve & Continue waits for both checks", wizard.includes("selectedBlockedCount > 0 || !checksDone ||"));
  check("changing the period drops the old figures", /setWizardConfig\(\(c\) => \{[\s\S]*?return next;\s*\}\);\s*resetCalculation\(\);/.test(page));
  check("a new period moves a pay date that no longer fits to the period end (Bug 17)", page.includes("next.payDate = next.periodEnd;"));
}

if (failures.length) {
  console.error(`run-preview-batches validation: ${failures.length} failed, ${passed} passed`);
  for (const f of failures) console.error(`  ✗ ${f}`);
  process.exit(1);
}
console.log(`run-preview-batches validation: ${passed} checks passed`);
