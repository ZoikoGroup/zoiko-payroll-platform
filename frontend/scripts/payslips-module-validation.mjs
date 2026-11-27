#!/usr/bin/env node
/**
 * Payslips module — five submodules (phase 1 restructure): UI validation.
 *
 * Plain-JS helpers are evaluated under Node (lifecycle derivation, financial
 * year); the layout is checked by source, like the other UI validations:
 * exactly five main tabs with their sections, state in the URL, the existing
 * Payslip Detail (PayslipStub) still reachable, delete still Draft-only,
 * no hardcoded statistics, and planned features marked as planned.
 */
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const SRC = resolve(__dirname, "..", "src");
const DIR = "modules/payroll/PaySlips/";
const read = (p) => readFileSync(resolve(SRC, p), "utf-8");
const load = (p) => import(pathToFileURL(resolve(SRC, p)).href);

let passed = 0;
const failures = [];
const check = (name, ok) => (ok ? (passed += 1) : failures.push(name));

// ── Evaluated: lifecycle is DERIVED from the run (one approval layer) ──────
const L = await load(`${DIR}payslipLifecycle.js`);
const p = (status) => ({ status });
check("Draft run -> Generated", L.lifecycleOf(p("Pending"), "Draft") === "Generated");
check("Review run -> Under Review", L.lifecycleOf(p("Pending"), "Review") === "Under Review");
check("Approved run -> Approved", L.lifecycleOf(p("Pending"), "Approved") === "Approved");
check("Authorized run -> Approved", L.lifecycleOf(p("Pending"), "Authorized") === "Approved");
check("Paid run -> Published", L.lifecycleOf(p("Paid"), "Paid") === "Published");
check("Closed run -> Published", L.lifecycleOf(p("Paid"), "Closed") === "Published");
check("Failed payslip stays Failed in any run", L.lifecycleOf(p("Failed"), "Paid") === "Failed");
check("Partial payslip stays Partial", L.lifecycleOf(p("Partial"), "Review") === "Partial");
check("unknown run: Paid payslip -> Published", L.lifecycleOf(p("Paid"), undefined) === "Published");
check("India FY is April-March", L.financialYearOf("2026-03-31", "IN") === "FY 2025-26"
  && L.financialYearOf("2026-04-01", "IN") === "FY 2026-27");
check("other countries use the calendar year", L.financialYearOf("2026-03-31", "UK") === "FY 2026");

// ── Source: five main tabs, URL state, detail preserved ───────────────────
const page = read(`${DIR}PayslipsPage.jsx`);
const labels = ["Payslip Dashboard", "Payslip Management", "Distribution & Employee Services",
  "Templates & Compliance", "Reports, History & Settings"];
check("exactly five main tabs", (page.match(/\{ id: "[a-z]+", label: "/g) || []).length === 5
  && labels.every((l) => page.includes(`label: "${l}"`)));
check("dashboard is the default tab", page.includes("|| TABS[0]") && page.indexOf('id: "dashboard"') < page.indexOf('id: "management"'));
check("tab / section / payslip live in the URL", page.includes("useSearchParams") && page.includes('params.get("tab")')
  && page.includes('params.get("sub")') && page.includes('params.get("payslip")'));
check("main tabs scroll on narrow screens", page.includes("overflow-x-auto") && page.includes("whitespace-nowrap"));
check("existing Payslip Detail (PayslipStub) still opens", page.includes("<PayslipStub payslip={detail}")
  && page.includes("getPayslipById(openPayslipId)"));
check("load errors are shown, not swallowed", page.includes("getPayslipSummary()") && page.includes("<LoadError"));
check("page does not download every payslip", !page.includes("listPayslips("));

const tabs = read(`${DIR}tabs/payslipTabs.js`);
const subs = {
  MANAGEMENT_SUBS: ["All Payslips", "Generate Payslips", "Review & Approval", "Published Payslips", "Cancelled / Superseded"],
  DISTRIBUTION_SUBS: ["Distribution", "Email History", "Employee Requests", "Employee Access", "Acknowledgements"],
  TEMPLATE_SUBS: ["Template Management", "Template Designer", "Preview", "Jurisdiction Mapping", "Compliance Validation"],
  REPORT_SUBS: ["Reports & Analytics", "Revision History", "Audit Logs", "General Settings", "Generation & Distribution", "Security & Access"],
};
for (const [name, list] of Object.entries(subs)) {
  check(`${name} sections present`, tabs.includes(`export const ${name}`) && list.every((l) => tabs.includes(`label: "${l}"`)));
}

// ── Management: table, actions, Draft-only delete, no recalculation ───────
const table = read(`${DIR}tabs/PayslipTable.jsx`);
for (const col of ["Payslip ID", "Employee ID", "Employee Name", "Department", "Pay Period", "Pay Date", "Gross Salary",
  "Total Deductions", "Net Pay", "Currency", "Status"]) {
  check(`All Payslips column: ${col}`, table.includes(`label: "${col}"`));
}
check("row actions: view, preview, download, print", table.includes('label="View details"')
  && table.includes("Preview the payslip PDF") && table.includes('label="Download PDF"') && table.includes('label="Print"'));
check("email only for published payslips", table.includes("disabled={lifecycle !== LIFECYCLE.PUBLISHED}")
  && table.includes('act("email", p)') && table.includes("sendPayslipEmail(p.id)"));
check("bulk email sends published rows only", table.includes("p.lifecycleStatus === LIFECYCLE.PUBLISHED")
  && table.includes("sendPayslipEmails(sendable.map((p) => p.id))"));
check("View history opens the history drawer", table.includes("onClick={() => onHistory?.(p)}") && table.includes("disabled={!onHistory}"));

// ── Review & approval (phase 3): the run workflow, never a second layer ──
const review = read(`${DIR}tabs/ReviewApprovalPanel.jsx`);
check("advancing uses the existing run endpoint", review.includes("await approveRun(run.id)"));
check("return needs a reason of >= 10 characters", review.includes("const MIN_REASON = 10")
  && review.includes("reason.trim().length < MIN_REASON") && review.includes("returnRunToDraft(run.id, reason.trim())"));
check("return offered only for a run in Review", review.includes('run.status === "Review" && ('));
check("each step asks for confirmation", review.includes("<ConfirmDialog"));
check("approval history shown", review.includes("getRunStatusHistory(run.id)") && review.includes("<RunHistoryList"));
check("review lists the run's own payslips", review.includes("runId={run.id}") && table.includes("runId: runId || undefined"));
const drawer = read(`${DIR}tabs/PayslipHistoryDrawer.jsx`);
check("history drawer compares with the previous payslip", drawer.includes("getPayslipComparison(payslip.id)")
  && drawer.includes("c.lines.map"));
const mgmt2 = read(`${DIR}tabs/ManagementTab.jsx`);
check("Management uses the review panel and history drawer", mgmt2.includes("<ReviewApprovalPanel")
  && mgmt2.includes("<PayslipHistoryDrawer"));
check("search, sort, pagination, bulk selection", table.includes("toggleSort") && table.includes("PAGE_SIZES")
  && table.includes("Select all on this page"));
check("delete only for Draft-run payslips", table.includes('const canDelete = onDelete && p.runStatus === "Draft"')
  && table.includes('selectedRows.filter((p) => p.runStatus === "Draft")'));
check("list is paged, sorted and filtered on the server", table.includes("getPayslipsPage(params)")
  && table.includes("result.total") && table.includes("sort: sort.key, direction: sort.dir"));
check("status shown is the server's derived lifecycle", table.includes("p.lifecycleStatus || p.status"));
check("fixed statuses keyed as a string (no re-fetch loop)", table.includes('const fixedKey = fixedStatuses ? fixedStatuses.join(",") : ""'));
check("table load errors are shown with retry", table.includes("<LoadError message={result.error}"));
const mgmt = read(`${DIR}tabs/ManagementTab.jsx`);
check("draft runs computed from real runs", mgmt.includes('runs.filter((r) => r.status === "Draft")'));
check("generation uses Payroll Runs (no recalculation in Payslips)", mgmt.includes('navigate("/payroll/payroll-runs")')
  && ![mgmt, table].some((src) => /recalculateEmployeePayslip|generatePayslips/.test(src)));
check("delete asks for confirmation", mgmt.includes("<ConfirmDialog"));

// ── Dashboard: real data only, currencies never mixed ─────────────────────
const dash = read(`${DIR}tabs/DashboardTab.jsx`);
check("dashboard counts come from the server summary", dash.includes("getPayslipSummary(params)")
  && dash.includes("s?.byStatus?.[status]") && !/value=\{\s*\d+\s*\}/.test(dash));
check("untracked statuses are not invented", dash.includes('label="Employee viewed" value="—"'));
check("emailed count comes from the server", dash.includes("s?.distributed ?? 0") && dash.includes("s.deliveryFailed"));
check("retry failed emails opens the failed history", dash.includes('goTo("distribution", "email-history", { status: "failed" })'));
check("money charts only within one currency", dash.includes("moneyCurrency ?") && dash.includes("never added together")
  && dash.includes("m.byCountry?.[moneyCountry]"));
check("dashboard filters", ["Financial year", "Payroll month", "Department", "Employee", "Jurisdiction"]
  .every((l) => dash.includes(`label="${l}"`)));
check("quick actions", ["Generate payslips", "Review pending payslips", "Publish payslips", "Retry failed emails", "Download reports"]
  .every((l) => dash.includes(l)));

// ── Other tabs reuse what exists ──────────────────────────────────────────
const tpl = read(`${DIR}tabs/TemplatesComplianceTab.jsx`);
check("templates reuse the existing dashboard and modals", tpl.includes("<PayslipTemplateDashboard />")
  && tpl.includes("<PayslipTemplateEditorModal") && tpl.includes("<PayslipTemplatePreviewModal")
  && tpl.includes("<PayslipTemplateAssignmentModal"));
check("compliance validation uses the server's checks", tpl.includes("previewPayslipTemplate("));
const rep = read(`${DIR}tabs/ReportsSettingsTab.jsx`);
check("register exports CSV / Excel / PDF", rep.includes("exportToCsv(") && rep.includes("exportToExcel(") && rep.includes("exportToPdf("));
check("register is built from the server at export time", rep.includes("await listPayslips(period ? { period } : {})"));
check("existing payroll register downloads kept", rep.includes("downloadReport(id, format)"));
const dist = read(`${DIR}tabs/DistributionTab.jsx`);
check("distribution shows the real email setting", dist.includes("getEmailSettings()") && dist.includes("notifyPayslipReady"));
check("acknowledgement is not proof of payment", dist.includes("never treated as proof that salary was paid"));
check("run email covers published payslips of Paid / Closed runs", dist.includes('new Set(["Paid", "Closed"])')
  && dist.includes("status: LIFECYCLE.PUBLISHED") && dist.includes("<ConfirmDialog"));
check("run email respects the server cap", dist.includes("BULK_CHUNK = 500"));
check("no scheduling is pretended", dist.includes("Scheduled sending is") && dist.includes("not available"));
const hist = read(`${DIR}tabs/EmailHistoryPanel.jsx`);
check("email history is server-paged", hist.includes("getPayslipDistributions(params)") && hist.includes("pageSize: PAGE_SIZE"));
check("delivery status is the server's", hist.includes("STATUS_LABEL[row.status]") && !hist.includes('status: "sent"'));
check("retry only where the server allows it", hist.includes("row.canRetry &&") && hist.includes("retryPayslipDistribution(row.id)"));
check("sent is not read as opened", hist.includes("does not prove the employee opened it"));
const tabsDef = read(`${DIR}tabs/payslipTabs.js`);
check("email history is no longer marked planned", tabsDef.includes('{ id: "email-history", label: "Email History", icon: MailCheck },'));
const svc = read("service/payrollService.js");
check("distribution API calls", ["/send`", '"/api/payroll/payslips/send"', '"/api/payroll/payslip-distributions"', "/retry`"]
  .every((u) => svc.includes(u)));

if (failures.length) {
  console.error(`payslips-module validation: ${failures.length} failed, ${passed} passed`);
  for (const f of failures) console.error(`  ✗ ${f}`);
  process.exit(1);
}
console.log(`payslips-module validation: ${passed} checks passed`);
