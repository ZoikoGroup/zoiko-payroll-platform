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
import { existsSync, readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const SRC = resolve(__dirname, "..", "src");
const DIR = "modules/payroll/PaySlips/";
const read = (p) => readFileSync(resolve(SRC, p), "utf-8");
const exists = (p) => existsSync(resolve(SRC, p));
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

// ── Source: four main tabs, URL state, detail preserved ───────────────────
const page = read(`${DIR}PayslipsPage.jsx`);
const labels = ["Payslip Dashboard", "Payslip Management", "Distribution & Employee Services",
  "Reports, History & Settings"];
check("exactly four main tabs", (page.match(/\{ id: "[a-z]+", label: "/g) || []).length === 4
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
check("advancing uses the existing run endpoint, with the status on screen", review.includes("await approveRun(run.id, run.status)"));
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
check("employee viewed / acknowledged come from the server", dash.includes("s?.viewed ?? 0") && dash.includes("s?.acknowledged ?? 0")
  && dash.includes("not proof of payment"));
check("emailed count comes from the server", dash.includes("s?.distributed ?? 0") && dash.includes("s?.deliveryFailed"));
check("money charts only within one currency", dash.includes("moneyCurrency ?") && dash.includes("never added together")
  && dash.includes("m.byCountry?.[moneyCountry]"));
check("dashboard filters", ["Financial year", "Payroll month", "Department", "Employee", "Jurisdiction"]
  .every((l) => dash.includes(`label="${l}"`)));
// Quick actions removed (2027-01-01): every action lives on its own tab; Check deductions moved to Review & approval.
check("no quick actions on the dashboard", !dash.includes("Quick actions") && !dash.includes("DeductionCheckDialog"));
check("check deductions is on Review & approval", review.includes("<CheckDeductionsButton />") && review.includes("<DeductionCheckDialog"));

// ── Other tabs reuse what exists ──────────────────────────────────────────
check("organisation payslip templates are removed (standard layout per country only)",
  !page.includes("TemplatesComplianceTab") && !page.includes('id: "templates"') && !tabs.includes("TEMPLATE_SUBS")
  && !exists(`${DIR}templates`) && !exists(`${DIR}tabs/TemplatesComplianceTab.jsx`));
const stub = read(`${DIR}PayslipStub.jsx`);
check("payslip detail never asks for a template rendering", !stub.includes("getPayslipRenderedHtml") && !stub.includes("srcDoc="));
const rep = read(`${DIR}tabs/ReportsSettingsTab.jsx`);
check("register exports CSV / Excel / PDF", rep.includes("exportToCsv(") && rep.includes("exportToExcel(") && rep.includes("exportToPdf("));
check("register is built from the server at export time", rep.includes("await listPayslips(period ? { period } : {})"));
check("existing payroll register downloads kept", rep.includes("downloadReport(id, format)"));
const dist = read(`${DIR}tabs/DistributionTab.jsx`);
check("distribution shows the real email setting", dist.includes("getEmailSettings()") && dist.includes("notifyPayslipReady"));
const panels = read(`${DIR}tabs/EmployeeServicesPanels.jsx`);
check("acknowledgement is not proof of payment", panels.includes("never treated as proof that salary was paid"));
check("employee services tabs are real panels", dist.includes("<RequestsPanel") && dist.includes("<EmployeeAccessPanel")
  && dist.includes("<AcknowledgementsPanel") && !dist.includes("NotYetAvailable"));
check("links are never shown to administrators", panels.includes("can't be shown here") && !/token/i.test(panels));
check("revoking asks for confirmation", panels.includes("<ConfirmDialog") && panels.includes("revokeEmployeePayslipLinks(")
  && panels.includes("revokePayslipAccessLink("));
check("rejecting a request needs a reason", panels.includes('acting?.status === "rejected"') && panels.includes("note.trim().length < 5"));
check("request answers do not touch payroll", panels.includes("produced through the normal payroll screens"));
check("panels are server-paged without setState in effects", panels.includes("function usePaged(") && panels.includes("if (!cancelled) setResult("));
const pub = read("pages/PublicPayslipsPage.jsx");
check("public page uses the link only (no login)", pub.includes("getPublicPayslips(token)") && !pub.includes("getAccessToken"));
check("public page keeps the link out of referrers", pub.includes('meta.content = "no-referrer"'));
check("public page: download (no View button, 2026-12-29), acknowledge, request", pub.includes("fetchPublicPayslipPdf(token, p.id, true)")
  && !pub.includes("> View")
  && pub.includes("acknowledgePublicPayslip(token, p.id)") && pub.includes("raisePublicPayslipRequest(token,"));
check("public page: acknowledging is not payment proof", pub.includes("does not confirm that salary was paid"));
// Request notifications (employee emails, admin badges, send copy).
check("public page: request success shown under Send request, errors on top",
  pub.includes("setRequestSent({ emailed: created.emailed === true })") && pub.includes('aria-live="polite"')
  && pub.includes('role="alert"') && !pub.includes('setNotice("Your request was sent'));
check("public page: readable statuses, payslip and message per request",
  pub.includes('open: "Open, waiting for payroll"') && pub.includes("Payslip: {about.period}") && pub.includes("You wrote: {r.message}"));
check("answers report whether the employee was emailed", panels.includes("function emailOutcome(out)")
  && panels.includes("emailOutcome(out)") && panels.includes('out?.emailNote === "no_email"'));
check("duplicate copy can be approved and sent in one step", panels.includes("sendPayslipRequestCopy(r.id)")
  && panels.includes('r.type === "duplicate" && r.payslipId') && panels.includes("Approve & send copy"));
const ui = read(`${DIR}PayslipsUi.jsx`);
check("open requests badge on the tab and section", ui.includes("t.badge ?") && page.includes("getOpenPayslipRequestCount()")
  && page.includes('t.id === "distribution" && openRequests') && dist.includes('t.id === "requests" ? { ...t, badge: openRequests }'));
check("review & approval points to employee requests", review.includes("<RequestsPointer") && review.includes("Open employee requests"));
const settingsPanel = read(`${DIR}tabs/PayslipSettingsPanels.jsx`);
check("employee update emails can be switched off", settingsPanel.includes('set("emailRequestUpdates")')
  && settingsPanel.includes("emailRequestUpdates: emailRequestUpdates !== false"));
// Policy → Integrations → Email is the main switch for payroll emails (2026-12-28).
const policyPage = read("modules/payroll/PayrollPolicy/PayrollPolicyPage.jsx");
const emailPanel = read("modules/payroll/PayrollPolicy/PayrollEmailSettingsPanel.jsx");
check("Email switch drives the email settings panel", policyPage.includes('<PayrollEmailSettingsPanel emailOn={items.find((i) => i.providerKey === "email")?.enabled !== false} />')
  && emailPanel.includes("PayrollEmailSettingsPanel({ emailOn = true })") && emailPanel.includes("Email is off, so no payroll emails are sent")
  && (emailPanel.match(/ disabled=\{!emailOn\}/g) || []).length === 4 && emailPanel.includes("savingIdentity || !emailOn"));
check("payslip settings and request answers explain Email off", settingsPanel.includes("state.data?.emailChannelOn === false")
  && panels.includes('out?.emailNote === "email_off"'));
const app = read("App.jsx");
const auth = read("context/AuthContext.jsx");
check("public route registered outside the login guard", app.includes('<Route path="/payslips/view/:token" element={<PublicPayslipsPage />} />')
  && app.indexOf('path="/payslips/view/:token"') < app.indexOf("<Route element={<ProtectedRoute />}>")
  && auth.includes('"/payslips/view"'));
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
check("employee services are no longer marked planned", ['{ id: "requests", label: "Employee Requests", icon: Inbox },',
  '{ id: "access", label: "Employee Access", icon: KeyRound },',
  '{ id: "acknowledgements", label: "Acknowledgements", icon: BadgeCheck },'].every((l) => tabsDef.includes(l))
  && !tabsDef.includes("phase: 5"));
const svc = read("service/payrollService.js");
check("distribution API calls", ["/send`", '"/api/payroll/payslips/send"', '"/api/payroll/payslip-distributions"', "/retry`"]
  .every((u) => svc.includes(u)));
check("public payslip calls never send the session", svc.includes("const PUBLIC_PAYSLIPS = ")
  && (svc.split("{ auth: false }").length - 1) >= 5 && svc.includes('credentials: "omit"'));

// ── Phase 6: cancel / supersede / revision history ───────────────────────
const revDlg = read(`${DIR}tabs/RevisePayslipDialog.jsx`);
const revHist = read(`${DIR}tabs/RevisionHistoryPanel.jsx`);
const mgmt6 = read(`${DIR}tabs/ManagementTab.jsx`);
const life = read(`${DIR}payslipLifecycle.js`);
check("cancelled / superseded are lifecycle statuses", life.includes('CANCELLED: "Cancelled"') && life.includes('SUPERSEDED: "Superseded"')
  && life.includes("LIFECYCLE.CANCELLED, LIFECYCLE.SUPERSEDED,"));
check("revise only published payslips", table.includes("onRevise && lifecycle === LIFECYCLE.PUBLISHED"));
check("revising needs a reason", revDlg.includes("const MIN_REASON = 10") && revDlg.includes("reason.trim().length >= MIN_REASON"));
check("revising never claims to reverse payroll", revDlg.includes("are not") && revDlg.includes("reversed") && revDlg.includes("correction payroll run"));
check("supersede picks a server-offered replacement", revDlg.includes("getReplacementCandidates(payslip.id)")
  && revDlg.includes("supersedePayslip(payslip.id, Number(replacement)") && revDlg.includes("cancelPayslip(payslip.id"));
check("cancelled / superseded sub-tab is a real list", mgmt6.includes("fixedStatuses: [LIFECYCLE.CANCELLED, LIFECYCLE.SUPERSEDED]")
  && !mgmt6.includes("NotYetAvailable"));
check("revision history from the server, diffs stored not recalculated", revHist.includes("getPayslipRevisions(params)")
  && revHist.includes("r.diff.lines.map(") && revHist.includes("never recalculated"));
check("country corrections are read-only", revHist.includes("getCountryPayslipCorrections()") && revHist.includes("(read-only)")
  && !/cancelPayslip|supersedePayslip/.test(revHist));
check("no phase-6 placeholders remain", !tabsDef.includes("phase: 6") && !rep.includes('title="Revision history" phase={6}'));
check("dashboard counts cancelled / superseded from the server", dash.includes("count(LIFECYCLE.CANCELLED) + count(LIFECYCLE.SUPERSEDED)"));
check("detail shows the revision banner", page.includes("detail.revision") && page.includes("Open the replacement")
  && page.includes("Open the original"));
check("revision API calls", ["/cancel`", "/supersede`", "/replacement-candidates`", '"/api/payroll/payslip-revisions"',
  '"/api/payroll/payslip-revisions/country-corrections"'].every((u) => svc.includes(u)));

// ── Phase 7: reports and ZIP ─────────────────────────────────────────────
const rpt = read(`${DIR}tabs/PayslipReportsPanel.jsx`);
check("reports are built by the server", rpt.includes("getPayslipReport(report, params)") && rpt.includes("getPayslipReportCatalog()")
  && !/\.reduce\(/.test(rpt));
check("reports export with the shared helper", rpt.includes("exportToCsv(result.columns, result.rows")
  && rpt.includes("exportToExcel(result.columns, result.rows") && rpt.includes("exportToPdf(result.title, result.columns, result.rows"));
check("report totals stay per currency", rpt.includes("result.totals.map((t)") && rpt.includes("t.currency"));
check("annual statement needs employee + financial year", rpt.includes('annual_statement: ["employeeId", "financialYear"]')
  && rpt.includes("missing.length > 0"));
check("reports say published-only, no double counting", rpt.includes("live published payslips only") && rpt.includes("counted twice"));
check("reports tab shows the new panel and keeps the run register", rep.includes("<PayslipReportsPanel data={data} />")
  && rep.includes("<ReportsPanel data={data} />"));
check("selected payslips download as one ZIP", table.includes("downloadPayslipsZip(selectedRows.map((p) => p.id))")
  && table.includes('"Download ZIP"'));
check("report + zip API calls", svc.includes('"/api/payroll/payslip-reports"') && svc.includes("/api/payroll/payslip-reports/${")
  && svc.includes("/api/payroll/payslips/zip"));

// ── Phase 8: settings, audit, security ───────────────────────────────────
const p8 = read(`${DIR}tabs/PayslipSettingsPanels.jsx`);
check("settings come from and save to the server", p8.includes("getPayslipSettings()") && p8.includes("updatePayslipSettings({"));
check("settings respect server limits", p8.includes("limits.linkExpiryDays") && p8.includes("limits.maxOpenRequests") && p8.includes("!valid"));
check("auto email on publish is shown, not duplicated", p8.includes("autoEmailOnPublish") && p8.includes("Notify on payslip ready"));
check("audit log is server-paged and merges sources", p8.includes("getPayslipAuditLog(params)")
  && ["admin", "approval", "employee"].every((s) => p8.includes(`${s}:`)));
check("security page reads the enforced registry", p8.includes("getPayslipSecurityOverview()") && p8.includes("state.data.routes.map("));
check("reports tab uses the phase 8 panels", rep.includes("<AuditLogPanel />") && rep.includes("<GenerationSettingsPanel />")
  && rep.includes("<SecurityAccessPanel />") && !rep.includes("function AuditPanel()") && !rep.includes("phase 8"));
check("employee page honours the settings", pub.includes("data.acknowledgementEnabled !== false") && pub.includes("data.requestsEnabled !== false"));
check("settings / audit API calls", ['"/api/payroll/payslip-settings"', '"/api/payroll/payslip-audit"', '"/api/payroll/payslip-settings/security"']
  .every((u) => svc.includes(u)));

if (failures.length) {
  console.error(`payslips-module validation: ${failures.length} failed, ${passed} passed`);
  for (const f of failures) console.error(`  ✗ ${f}`);
  process.exit(1);
}
console.log(`payslips-module validation: ${passed} checks passed`);
