#!/usr/bin/env node
/**
 * Report Templates (Super Admin, every jurisdiction) — UI validation.
 *
 * The rules are the backend's: activationReadiness is a dry run of the status
 * change (service.report_template_activation_readiness). These checks prove the
 * UI only presents it — the disabled "Active" option and its reason, the
 * banner, the list badges and "Not available — engine not built" — and that it
 * stays generic (no country code decides anything in the layout).
 * Plain-JS helpers are evaluated under Node; the layout is checked by source.
 */
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const SRC = resolve(__dirname, "..", "src");
const read = (p) => readFileSync(resolve(SRC, p), "utf-8");
const load = (p) => import(pathToFileURL(resolve(SRC, p)).href);

let passed = 0;
const failures = [];
const check = (name, ok) => (ok ? (passed += 1) : failures.push(name));

const R = await load("components/reportTemplates/readiness.js");
const layout = read("components/reportTemplates/ReportTemplateLayout.jsx");
const STATUSES = ["Draft", "Review", "Approved", "Published", "Active", "Superseded"];

// Fixtures shaped like the backend's responses.
const G3 = "Belgium form templates (Dimona, DmfA, 281.10, payslip) stay inactive until the authority schemas are archived and the filing path is certified (gate G3).";
const NOT_BUILT_MSG = "Brazil report-template activation is refused: Brazil report templates are not built yet (ZP-BR-ENG-001 Phase 0 scaffolding).";
const gate = (blockerKind, message, g = null) => ({ allowed: false, message, blockerKind, gate: g });
const OPEN = { allowed: true, message: null, blockerKind: null, gate: null };
const full = (status, over = {}) => ({
  status,
  activationReadiness: {
    canActivate: false, blockedReason: null, blockerKind: null, gate: null, countryGate: OPEN, deferredChecks: [],
    nextStatuses: { Draft: ["Review", "Approved"], Review: ["Draft", "Approved"], Approved: ["Draft", "Review", "Published"],
      Published: ["Active", "Superseded"], Active: ["Superseded"], Superseded: [] }[status],
    ...over,
  },
});
const be = full("Published", { blockedReason: G3, blockerKind: "jurisdiction_gate", gate: "G3", countryGate: gate("jurisdiction_gate", G3, "G3") });
const br = full("Published", { blockedReason: NOT_BUILT_MSG, blockerKind: "not_built", countryGate: gate("not_built", NOT_BUILT_MSG) });
const fourEyes = full("Published", { blockedReason: "Four-eyes rule (the approver may not activate): you approved K v1.0.", blockerKind: "four_eyes" });
const ready = full("Published", { canActivate: true });
const draftBe = full("Draft", { blockedReason: "K v1.0 cannot move from Draft to Active (allowed: Review, Approved).",
  blockerKind: "transition", countryGate: gate("jurisdiction_gate", G3, "G3") });
const listRow = (status, countryGate) => ({ status, activationReadiness: { countryGate, partial: true } });

// ── disabled Active option + its reason ─────────────────────────────────────
const opt = (t, v) => R.statusOptions(STATUSES, t).find((o) => o.value === v);
check("blocked Belgium: Active disabled with the backend's exact reason", opt(be, "Active").disabled && opt(be, "Active").reason === G3);
check("not-built Brazil: Active disabled with its reason", opt(br, "Active").disabled && opt(br, "Active").reason === NOT_BUILT_MSG);
check("four-eyes: Active disabled with the four-eyes message", opt(fourEyes, "Active").disabled && /approver may not activate/.test(opt(fourEyes, "Active").reason));
check("activatable template: Active enabled", !opt(ready, "Active").disabled && opt(ready, "Active").reason === null);
check("current status option is never disabled", !opt(be, "Published").disabled);
check("moves the lifecycle does not allow are disabled (Published -> Draft)",
  opt(be, "Draft").disabled && opt(be, "Draft").reason === "Not allowed from Published.");
check("allowed non-Active move stays enabled (Published -> Superseded)", !opt(be, "Superseded").disabled);
check("Draft: Active disabled by the transition rule", opt(draftBe, "Active").disabled && /cannot move from Draft/.test(opt(draftBe, "Active").reason));
check("activeOptionReason gives the text shown beside the dropdown", R.activeOptionReason(STATUSES, be) === G3 && R.activeOptionReason(STATUSES, ready) === null);
check("no readiness (older response): nothing disabled", R.statusOptions(STATUSES, { status: "Published" }).every((o) => !o.disabled));
check("list-only (partial) readiness never drives the dropdown",
  R.statusOptions(STATUSES, listRow("Published", gate("jurisdiction_gate", G3, "G3"))).every((o) => !o.disabled));

// ── QA Bug 2: dropdown lists only current + allowed next; one "next step" line ─
const shown = (t) => R.visibleStatusOptions(STATUSES, t).map((o) => o.value);
check("dropdown: Published lists only itself, Active and Superseded", JSON.stringify(shown(be)) === JSON.stringify(["Published", "Active", "Superseded"]));
check("dropdown: Draft lists only itself, Review and Approved", JSON.stringify(shown(draftBe)) === JSON.stringify(["Draft", "Review", "Approved"]));
check("dropdown: Active stays listed but disabled with the gate's reason when blocked",
  R.visibleStatusOptions(STATUSES, be).find((o) => o.value === "Active")?.disabled === true);
check("dropdown: no readiness (older response) keeps every option", shown({ status: "Published" }).length === STATUSES.length);
check("next-step line says who may act", /different|other than/i.test(R.nextStepLine(full("Draft", {})) || "") && /Super Admin/.test(R.nextStepLine(ready) || ""));
check("next-step line carries the country gate's own reason when blocked", (R.nextStepLine(be) || "").includes(G3) && /G3/.test(R.nextStepLine(be)));
check("layout renders the next-step line", layout.includes("nextStepLine(detail)") && layout.includes('data-testid="next-step-line"'));

// ── list badges and "Not available — engine not built" ──────────────────────
const b1 = R.listBadge(listRow("Draft", gate("jurisdiction_gate", G3, "G3")));
check("list badge: Blocked · G3 with the reason as tooltip", b1?.label === "Blocked · G3" && b1.title === G3 && b1.key === "blocked");
const b2 = R.listBadge(listRow("Published", gate("not_built", NOT_BUILT_MSG)));
check("list badge: Not built", b2?.label === "Not built" && b2.key === "not-built");
check("list badge: none when the country gate is open", R.listBadge(listRow("Published", OPEN)) === null);
check("list badge: none for a four-eyes item inside a country gate (workflow, not blocked)",
  R.listBadge(listRow("Published", gate("four_eyes", "approve it first"))) === null);
check("list badge: none for Active / Superseded", R.listBadge(listRow("Active", gate("jurisdiction_gate", G3, "G3"))) === null
  && R.listBadge(listRow("Superseded", gate("not_built", NOT_BUILT_MSG))) === null);
check("availability: engine not built", R.availabilityLabel(br) === "Not available — engine not built" && R.availabilityLabel(be) === null);

// ── detail banner ───────────────────────────────────────────────────────────
const bn = R.activationBanner(be);
check("banner: country gate -> 'Cannot activate yet', reason, link to release readiness", bn?.title === "Cannot activate yet"
  && bn.message === G3 && bn.gate === "G3" && bn.linkToReadiness === true && bn.tone === "error");
check("banner: not built", R.activationBanner(br)?.title === "Not available — engine not built" && R.activationBanner(br).linkToReadiness === false);
check("banner: shown for a Draft already blocked by its country gate", R.activationBanner(draftBe)?.message === G3);
check("banner: Published + four-eyes -> warning with the message", R.activationBanner(fourEyes)?.tone === "warning");
check("banner: none when activatable and nothing deferred", R.activationBanner(ready) === null);
check("banner: deferred checks listed (Mexico payslip proof)",
  R.activationBanner(full("Published", { canActivate: true, deferredChecks: ["Each field must resolve…"] }))?.deferred.length === 1);
check("banner: none for Active", R.activationBanner(full("Active", { countryGate: gate("jurisdiction_gate", G3, "G3") })) === null);

// ── audit: names and collapsed repeated refusals ────────────────────────────
const A = await load("components/reportTemplates/auditView.js");
const refused = (id, at, over = {}) => ({ id, action: "refused", entityType: "report_template", actorId: 1, actorName: "Ada Lovelace",
  oldValue: { status: "Published" }, newValue: { attempted: "Active", result: "REFUSED" }, reason: G3, createdAt: at, ...over });
const change = (id) => ({ id, action: "status_change", entityType: "report_template", actorId: 2, oldValue: { status: "Approved" },
  newValue: { status: "Published" }, createdAt: "2026-11-20T10:00:00Z" });
const log = [refused(9, "2026-11-24T10:04:00Z"), refused(8, "2026-11-24T10:03:00Z"), refused(7, "2026-11-24T10:02:00Z"),
  refused(6, "2026-11-24T10:01:00Z"), change(5), refused(4, "2026-11-19T09:00:00Z"),
  refused(3, "2026-11-18T09:00:00Z", { actorId: 3, actorName: null }), refused(2, "2026-11-18T08:00:00Z", { reason: "other" })];
const grouped = A.groupAuditEntries(log);
check("audit: 4 consecutive identical refusals collapse into one ×4 group",
  grouped[0].kind === "refusals" && grouped[0].count === 4 && grouped[0].latest.id === 9 && grouped[0].entries.map((e) => e.id).join() === "9,8,7,6");
check("audit: a different row breaks the run; a lone refusal stays a plain row", grouped[1].entry?.id === 5 && grouped[2].kind === "entry");
check("audit: a different actor or reason is not grouped", grouped.length === 5 && grouped[3].entry.id === 3 && grouped[4].entry.id === 2);
check("audit: grouping keeps every record (nothing dropped or altered)",
  grouped.flatMap((g) => (g.kind === "refusals" ? g.entries : [g.entry])).map((e) => e.id).join() === log.map((e) => e.id).join()
  && JSON.stringify(log[0]) === JSON.stringify(refused(9, "2026-11-24T10:04:00Z")));
check("audit: actor name, else User #id, else System",
  A.actorLabel(log[0]) === "Ada Lovelace" && A.actorLabel(log[6]) === "User #3" && A.actorLabel({ actorId: null }) === "System");
check("layout renders grouped audit rows with names",
  layout.includes("groupAuditEntries(audit).map") && layout.includes("Refused ×${count} — last at") && layout.includes("by {actorLabel(a)}")
  && !layout.includes("by user #{a.actorId}"));

// ── Approve / Delete per status (the backend's rules) ───────────────────────
const X = await load("components/reportTemplates/actions.js");
const tpl = (status, over = {}) => ({ status, name: "Form", version: "1.0", approvedById: 7, ...over });
check("Approve offered on Draft / Review / Approved only (backend _EDITABLE_TEMPLATE_STATUSES)",
  ["Draft", "Review", "Approved"].every((st) => X.canApprove(tpl(st))) && ["Published", "Active", "Superseded"].every((st) => !X.canApprove(tpl(st))));
check("Delete allowed on Draft / Review / Approved", ["Draft", "Review", "Approved"].every((st) => X.deleteState(tpl(st)).allowed));
check("Delete disabled on Published / Active with the supersede reason",
  ["Published", "Active"].every((st) => !X.deleteState(tpl(st)).allowed && X.deleteState(tpl(st)).reason.includes("supersede")));
check("Delete disabled on Superseded (kept as version history)", !X.deleteState(tpl("Superseded")).allowed
  && /version history/.test(X.deleteState(tpl("Superseded")).reason));
check("deleting an Approved template warns its approval record will be lost",
  /approval record \(user #7\) will be lost/.test(X.deleteState(tpl("Approved")).confirmMessage)
  && !/approval record/.test(X.deleteState(tpl("Draft")).confirmMessage));
check("superseding the only live version warns and points to the waiting version",
  /only live version/.test(X.supersedeWarning(tpl("Active", { id: 1 }), [{ id: 1, status: "Active" }]))
  && /activate v1\.1 first/.test(X.supersedeWarning(tpl("Active", { id: 1 }), [{ id: 2, status: "Draft", version: "1.1" }])));
check("no supersede warning when another live version exists, or for a Draft",
  X.supersedeWarning(tpl("Active", { id: 1 }), [{ id: 2, status: "Published" }]) === null
  && X.supersedeWarning(tpl("Draft", { id: 1 }), []) === null);
check("layout asks before superseding", layout.includes("supersedeWarning(detail, versions)") && layout.includes("window.confirm(warning)"));
check("layout: Approve hidden outside pre-release, Delete uses the shared disabled pattern",
  layout.includes("{canApprove(detail) && (") && layout.includes("<DisabledReason reason={deletion.reason}>")
  && layout.includes('aria-disabled="true"') && layout.includes("deleteState(deletingTemplate).confirmMessage"));

// ── Overview: Missing warnings, Needs attention, Exact match ────────────────
const beDoc = { regulatoryAuthority: null, sourceReferences: "  ", changeSummary: "", reconciliationTolerance: null };
check("Missing: empty authority / source references / change summary (blank text counts as empty)",
  X.missingRequiredFields(beDoc).join() === "Regulatory Authority,Source References,Change Summary");
check("nothing missing when filled (tolerance is never required)",
  X.missingRequiredFields({ regulatoryAuthority: "Receita Federal", sourceReferences: "ZP-BR", changeSummary: "x" }).length === 0);
check("empty tolerance reads Exact match; a value is shown as is",
  X.toleranceLabel(beDoc) === "Exact match" && X.toleranceLabel({ reconciliationTolerance: 0.5 }) === "0.5"
  && X.toleranceLabel({ reconciliationTolerance: 0 }) === "0");
check("layout: Missing chips, Needs attention count, Exact match",
  (layout.match(/<RequiredField label=/g) || []).length === 3 && layout.includes("Needs attention ({missingFields.length})")
  && layout.includes("toleranceLabel(detail)") && !layout.includes('label="Reconciliation Tolerance" value='));

// ── generic wiring (no country-specific branch decides readiness) ───────────
check("layout renders options from statusOptions with disabled + reason",
  layout.includes("visibleStatusOptions(STATUS_OPTIONS, detail).map") && layout.includes("disabled={o.disabled}") && layout.includes("title={o.reason || undefined}"));
check("layout shows the Active reason as text (unless the banner says the same), linked to the select", layout.includes("activeReason && activeReason !== banner?.message") && layout.includes('data-testid="active-blocked-reason"')
  && layout.includes('aria-describedby={activeReason ? "active-blocked-reason" : undefined}'));
check("layout shows the banner through the shared Notice", layout.includes("<Notice tone={banner.tone}") && layout.includes("?tab=release-readiness"));
check("layout shows list + header badges", (layout.match(/<ReadinessBadge badge=\{listBadge\(/g) || []).length === 2);
check("no country code decides readiness in the layout or helpers",
  !/(jurisdictionCountry|country)\s*===\s*"[A-Z]{2}"/.test(layout) && !/"[A-Z]{2}"/.test(read("components/reportTemplates/readiness.js")));
const routes = (p) => Object.fromEntries([...read(p).split("COUNTRY_CODE_TO_ROUTE = {")[1].split("};")[0]
  .matchAll(/^\s*([A-Z]{2}):\s*"([a-z-]+)"/gm)].map((m) => [m[1], m[2]]));
const complianceRoutes = routes("pages/JurisdictionCompliance/index.js");
const reportRoutes = routes("pages/ReportTemplates/index.js");
check("report-template and compliance slugs are identical (the banner link derives one from the other)",
  Object.keys(reportRoutes).length >= 31
  && JSON.stringify(Object.entries(reportRoutes).sort()) === JSON.stringify(Object.entries(complianceRoutes).sort()));
check("layout derives the compliance link from its own URL (no compliance-page import)",
  layout.includes("/super-admin/report-templates/<slug>") && layout.includes(".exec(pathname)") && !layout.includes("pages/JurisdictionCompliance"));
const jl = read("components/jurisdiction/JurisdictionLayout.jsx");
check("compliance pages accept ?tab= (through tabAliases, unknown -> Overview)",
  jl.includes('searchParams.get("tab")') && jl.includes("setTabRaw((tabAliases && tabAliases[requestedTab]) || requestedTab)"));
check("Belgium maps release-readiness to its Release Readiness tab",
  read("config/jurisdictions/belgiumComplianceConfig.jsx").includes('"release-readiness": "be-release"'));

// Dominican Republic monthly forms (Bugs 15/16, 2026-12-16): the org Reports page generates them per month with their own
// endpoints (IR-3 / TSS-SUIR used to fall through to the payroll-run panel).
{
  const panel = read("modules/payroll/Reports/StatutoryFormPanel.jsx");
  const svc = read("service/payrollService.js");
  const doForms = [["DO_IR3", "generateDoIr3", "ir3"], ["DO_IR4", "generateDoIr4", "ir4"], ["DO_TSS_SUIR", "generateDoTssSuir", "tss-suir"],
    ["DO_TSS_PAYMENT", "generateDoTssPayment", "tss-payment"], ["DO_TSS_NOVELTIES", "generateDoTssNovelties", "tss-novelties"],
    ["DO_INFOTEP", "generateDoInfotep", "infotep"]];
  for (const [type, fn, path] of doForms) {
    check(`DO ${type} is a month form`, panel.includes(`${type}: ["month", ${fn}]`));
    check(`DO ${fn} posts to /do/reports/${path}`, svc.includes(`export const ${fn} = `) && svc.includes(`"/api/payroll/do/reports/${path}"`));
  }
  check("do_month uses the period panel", /\[[^\]]*"do_month"[^\]]*\]\.includes\(form\.generator\)/.test(panel));
}

// Trinidad and Tobago (Bugs 17/18, 2026-12-16): monthly forms per month, the annual return per year, own endpoints.
{
  const panel = read("modules/payroll/Reports/StatutoryFormPanel.jsx");
  const svc = read("service/payrollService.js");
  for (const [type, kind, fn, path] of [["TT_MONTHLY_RETURN", "month", "generateTtMonthlyReturn", "monthly-return"],
    ["TT_NIBTT_DATA", "month", "generateTtNibttData", "nibtt-data"], ["TT_NIS_REMITTANCE", "month", "generateTtNisRemittance", "nis-remittance"],
    ["TT_PAYE_ANNUAL_RETURN", "year", "generateTtPayeAnnualReturn", "paye-annual-return"]]) {
    check(`TT ${type} is a ${kind} form`, panel.includes(`${type}: ["${kind}", ${fn}]`));
    check(`TT ${fn} posts to /tt/reports/${path}`, svc.includes(`export const ${fn} = `) && svc.includes(`"/api/payroll/tt/reports/${path}"`));
  }
  check("tt_month / tt_year use the period panel", /\[[^\]]*"tt_month", "tt_year"[^\]]*\]\.includes\(form\.generator\)/.test(panel));
}

// United Kingdom (Bugs 19/20, 2026-12-16): P45 / P60 per employee through /uk/reports/employee; EPS, the PAYE / NIC
// payment and statutory pay records through their own UK endpoints and panel.
{
  const panel = read("modules/payroll/Reports/StatutoryFormPanel.jsx");
  const svc = read("service/payrollService.js");
  for (const [fn, path] of [["generateUkEmployeeReport", "employee"], ["generateUkEps", "eps"], ["generateUkPayePayment", "paye-payment"],
    ["generateUkStatutoryPayRecords", "statutory-pay-records"]]) {
    check(`UK ${fn} posts to /uk/reports/${path}`, svc.includes(`export const ${fn} = `) && svc.includes(`"/api/payroll/uk/reports/${path}"`));
  }
  check("UK P45 / P60 are per-employee forms", /"uk_employee"[^\]]*\]\.includes\(form\.generator\)/.test(panel));
  check("UK P60 runs to 5 April; P45 to the leaving date", panel.includes("-04-05") && panel.includes("dateOfLeaving"));
  check("UK EPS / tax month / tax year use the UK period panel",
    panel.includes('["uk_eps", "uk_tax_month", "uk_tax_year"].includes(form.generator)') && panel.includes("<UkPeriodFormPanel"));
  check("UK tax months run 6th - 5th", panel.includes("M${String(i + 1).padStart(2, \"0\")} (6 ${months[i]} – 5 ${months[i + 1]})"));
}

// France (Bugs 24/25, 2026-12-16): PAS statement per month, certificat de travail per employee, own endpoints.
{
  const panel = read("modules/payroll/Reports/StatutoryFormPanel.jsx");
  const svc = read("service/payrollService.js");
  check("FR PAS statement is a month form", panel.includes('FR_PAS_MONTHLY: ["month", generateFrPasStatement]')
    && /\[[^\]]*"fr_month"[^\]]*\]\.includes\(form\.generator\)/.test(panel));
  check("FR certificat de travail is a per-employee form", /"fr_employee"[^\]]*\]\.includes\(form\.generator\)/.test(panel)
    && panel.includes("fr_employee: generateFrCertificatTravail"));
  check("FR endpoints", svc.includes('"/api/payroll/france/reports/pas-statement"') && svc.includes('"/api/payroll/france/reports/certificat-de-travail"'));
}

// Netherlands (Bug 26, 2026-12-16): Model opgaaf per employee through its own endpoint.
{
  const panel = read("modules/payroll/Reports/StatutoryFormPanel.jsx");
  const svc = read("service/payrollService.js");
  check("NL Model opgaaf is a per-employee form", /"nl_employee"[^\]]*\]\.includes\(form\.generator\)/.test(panel)
    && panel.includes("nl_employee: generateNlModelOpgaaf"));
  check("NL Model opgaaf endpoint", svc.includes('"/api/payroll/netherlands/reports/model-opgaaf"'));
}

// Barbados (Bugs 28/29, 2026-12-16): monthly forms per month, annual return per year, NIS certificate per employee.
{
  const panel = read("modules/payroll/Reports/StatutoryFormPanel.jsx");
  const svc = read("service/payrollService.js");
  for (const [type, kind, fn, path] of [["BB_TAMIS_MONTHLY_PAYE", "month", "generateBbTamisMonthlyPaye", "tamis-monthly-paye"],
    ["BB_NIS_EARNINGS_SCHEDULE", "month", "generateBbNisEarningsSchedule", "nis-earnings-schedule"],
    ["BB_NIS_PAYMENT_RECORD", "month", "generateBbNisPaymentRecord", "nis-payment-record"],
    ["BB_ANNUAL_PAYE_RETURN", "year", "generateBbAnnualPayeReturn", "annual-paye-return"]]) {
    check(`BB ${type} is a ${kind} form`, panel.includes(`${type}: ["${kind}", ${fn}]`));
    check(`BB ${fn} posts to /barbados/reports/${path}`, svc.includes(`"/api/payroll/barbados/reports/${path}"`));
  }
  check("bb_month / bb_year use the period panel", /\[[^\]]*"bb_month", "bb_year"[^\]]*\]\.includes\(form\.generator\)/.test(panel));
  check("BB NIS certificate is a per-employee form", /"bb_employee"[^\]]*\]\.includes\(form\.generator\)/.test(panel)
    && panel.includes("bb_employee: generateBbNisTerminationCertificate")
    && svc.includes('"/api/payroll/barbados/reports/nis-termination-certificate"'));
}

// Ireland (Bugs 30/31, 2026-12-16): Revenue monthly forms per month, RPN record per employee, own endpoints.
{
  const panel = read("modules/payroll/Reports/StatutoryFormPanel.jsx");
  const svc = read("service/payrollService.js");
  for (const [type, fn, path] of [["IE_REVENUE_STATEMENT_MONTHLY", "generateIeRevenueStatement", "revenue-statement"],
    ["IE_MONTHLY_RETURN", "generateIeMonthlyReturn", "monthly-return"],
    ["IE_LIABILITY_PAYMENT_RECORD", "generateIeLiabilityPaymentRecord", "liability-payment-record"]]) {
    check(`IE ${type} is a month form`, panel.includes(`${type}: ["month", ${fn}]`));
    check(`IE ${fn} posts to /ireland/reports/${path}`, svc.includes(`"/api/payroll/ireland/reports/${path}"`));
  }
  check("ie_month uses the period panel", /\[[^\]]*"ie_month"[^\]]*\]\.includes\(form\.generator\)/.test(panel));
  check("IE RPN record is a per-employee form", /"ie_employee"[^\]]*\]\.includes\(form\.generator\)/.test(panel)
    && panel.includes("ie_employee: generateIeRpnRecord") && svc.includes('"/api/payroll/ireland/reports/rpn-record"'));
}

// Sweden (Bug 34, 2026-12-16): AGI main statement and pension premiums per month, SLP reconciliation per year.
{
  const panel = read("modules/payroll/Reports/StatutoryFormPanel.jsx");
  const svc = read("service/payrollService.js");
  for (const [type, kind, fn, path] of [["SE_AGI_MAIN", "month", "generateSeAgiMain", "agi-main"],
    ["SE_PENSION_PREMIUM", "month", "generateSePensionPremium", "pension-premium"], ["SE_SLP_ANNUAL", "year", "generateSeSlpAnnual", "slp-annual"]]) {
    check(`SE ${type} is a ${kind} form`, panel.includes(`${type}: ["${kind}", ${fn}]`));
    check(`SE ${fn} posts to /sweden/reports/${path}`, svc.includes(`"/api/payroll/sweden/reports/${path}"`));
  }
  check("se_month / se_year use the period panel", /\[[^\]]*"se_month", "se_year"[^\]]*\]\.includes\(form\.generator\)/.test(panel));
}

// Singapore (Bug 35, 2026-12-17): Appendix 8A per income year through its own endpoint.
{
  const panel = read("modules/payroll/Reports/StatutoryFormPanel.jsx");
  const svc = read("service/payrollService.js");
  check("SG Appendix 8A is a year form", panel.includes('SG_APPENDIX_8A: ["year", generateSgAppendix8a]')
    && /\[[^\]]*"sg_year"[^\]]*\]\.includes\(form\.generator\)/.test(panel));
  check("SG Appendix 8A endpoint", svc.includes('"/api/payroll/singapore/reports/appendix-8a"'));
}

// "Action needed" on Caribbean reports (2026-12-30, Bug 56): a value nobody entered is a task with a link, never a 0.
{
  const actions = await import("../src/modules/payroll/Reports/reportActions.js");
  const people = Array.from({ length: 7 }, (_, i) => ({ id: i + 1, name: `E${i + 1}` }));
  const report = { jurisdictionCountry: "KY", renderedData: { validation: [
    { level: "WARNING", code: "HEALTH_PREMIUM_MISSING", message: "a", fix: "employee", employees: people },
    { level: "WARNING", code: "PAYMENT_NOT_RECORDED", message: "b", fix: "records" },
    { level: "WARNING", code: "TRN_MISSING", message: "c", fix: "organization" },
    { level: "INFO", code: "NOTE", message: "d" }] } };
  const { actions: list, notes } = actions.splitValidation(report);
  check("action needed: three tasks, one note", list.length === 3 && notes.length === 1 && notes[0].code === "NOTE");
  check("action needed: five names, the rest behind + more", list[0].links.length === 5 && list[0].more.length === 2);
  check("action needed: the employee opens in edit mode", list[0].links[0].to === "/payroll/employees?employee=1&focus=edit");
  check("action needed: records open the country's tab", list[1].links[0].to === "/payroll/reports?country=KY&tab=ky-statutory-records");
  check("action needed: organization opens at tax details", list[2].links[0].to === "/organization-admin/organization?edit=tax");
  check("a per-employee report links to its own employee", actions.splitValidation({ employeeId: 9, jurisdictionCountry: "BS",
    renderedData: { validation: [{ level: "WARNING", code: "NIB_MISSING", message: "x", fix: "employee" }] } }).actions[0].links[0].to.includes("employee=9"));
  check("a payment not recorded alone is not incomplete", !actions.isIncomplete({ jurisdictionCountry: "BS",
    renderedData: { validation: [{ code: "P", message: "p", fix: "records" }] } }) && actions.isIncomplete(report));
  check("the generated message counts the items", actions.actionNote(report).includes("incomplete: 3 items") && actions.actionNote({}) === "");
  const reports = read("modules/payroll/Reports/ReportsPage.jsx");
  const page = read("modules/payroll/Reports/GeneratedReportPreview.jsx");
  for (const c of actions.CARIBBEAN_COUNTRIES) check(`${c} has the Statutory records tab the link opens`, reports.includes(`id: "${c.toLowerCase()}-statutory-records"`));
  check("preview: text such as Not recorded is never formatted as 0", page.includes("{cell(value, c.fieldType)}") && page.includes("!Number.isNaN(Number(value))"));
  check("employee panel opens in edit mode from a report", read("modules/payroll/Payroll_Employees/EmployeeDetailPanel.jsx").includes('openPanel === "edit" ? "edit" : "view"'));
  check("organization page reads ?edit=tax", read("modules/organization-admin/OrganizationPage.jsx").includes('searchParams.get("edit") === "tax"'));
}

// UK reports Bugs 29-33 (2027-01-01): pence on screen as on the PDF, no repeated template strip on a UK form, named
// reconciliation rows, and Statutory Pay Records as a form PDF.
{
  const actions = await import("../src/modules/payroll/Reports/reportActions.js");
  const preview = read("modules/payroll/Reports/GeneratedReportPreview.jsx");
  const renderer = read("modules/payroll/Reports/templateReportRenderer.js");
  for (const c of ["UK", "CA", "US", "AU", "KY", "BE"]) check(`${c} reports show cents`, actions.CENTS_COUNTRIES.has(c));
  check("UK is not a regenerate-from-preview country", !actions.FORM_COUNTRIES.has("UK"));
  check("preview money follows CENTS_COUNTRIES", preview.includes("CENTS_COUNTRIES.has(report?.jurisdictionCountry)"));
  const form = { jurisdictionCountry: "UK", renderedData: { formSections: [{ key: "months", rows: [] }] } };
  check("a UK form shows its own sections only", actions.showsOwnSectionsOnly(form)
    && !actions.showsOwnSectionsOnly({ jurisdictionCountry: "UK", renderedData: {} })
    && !actions.showsOwnSectionsOnly({ jurisdictionCountry: "KY", renderedData: form.renderedData }));
  check("preview hides the template strip on such a form", preview.includes("rows.length > 0 && !showsOwnSectionsOnly(report)"));
  check("reconciliation rows are named", actions.reconciliationLabel("grossPay") === "Gross pay"
    && actions.reconciliationLabel("totalNet") === "Net pay" && actions.reconciliationLabel("employee_count") === "Employee count"
    && preview.includes("{reconciliationLabel(d.field)}"));
  check("a whole-period report doesn't say it covers one run", preview.includes("one document covers the whole period."));
  check("Statutory Pay Records has a form PDF", renderer.includes('"UK_STATUTORY_PAY_RECORDS"'));
}

// Canada Bugs 34-41 (2027-01-01): declarations as form PDFs, T4 / RL-1 / ROE per employee, PD7A per month, and Canada
// forms show their own sections only.
{
  const actions = await import("../src/modules/payroll/Reports/reportActions.js");
  const panel = read("modules/payroll/Reports/StatutoryFormPanel.jsx");
  const renderer = read("modules/payroll/Reports/templateReportRenderer.js");
  for (const t of ["CA_TD1", "CA_TD1_PROVINCIAL", "QC_TP1015_3", "CA_TD1X", "CA_CPT30", "CA_ADDITIONAL_TAX"]) {
    check(`${t} has a form PDF`, renderer.includes(`"${t}"`));
  }
  check("a Canada form shows its own sections only",
    actions.showsOwnSectionsOnly({ jurisdictionCountry: "CA", renderedData: { formSections: [{ key: "federal", rows: [] }] } }));
  check("T4 / RL-1 / ROE are per-employee certificates", /"ca_certificate"[^\]]*\]\.includes\(form\.generator\)/.test(panel)
    && panel.includes('form.generator === "ca_certificate"') && panel.includes('form.reportType !== "ROE"'));
  check("PD7A is generated per month", panel.includes('PD7A: ["month"') && panel.includes("generateCaPd7a({")
    && panel.includes('"ca_pd7a"'));
}

// Japan (Bug 39, 2026-12-17): the employee declarations per employee and tax year.
{
  const panel = read("modules/payroll/Reports/StatutoryFormPanel.jsx");
  const svc = read("service/payrollService.js");
  check("JP declarations are per-employee tax-year forms", /"jp_employee"[^\]]*\]\.includes\(form\.generator\)/.test(panel)
    && panel.includes("jp_employee: generateJpDeclarationRecord"));
  check("JP declaration endpoint", svc.includes('"/api/payroll/japan/reports/declaration-record"'));
}

// Saudi Arabia (Bugs 40/41, 2026-12-17): WPS / GOSI monthly forms and the final settlement statement per employee.
{
  const panel = read("modules/payroll/Reports/StatutoryFormPanel.jsx");
  const svc = read("service/payrollService.js");
  for (const [type, fn, path] of [["SA_WPS_WAGE_FILE", "generateSaWpsWageFile", "wps-wage-file"],
    ["SA_GOSI_REGISTER", "generateSaGosiRegister", "gosi-register"],
    ["SA_GOSI_JOINER_LEAVER", "generateSaGosiJoinerLeaver", "gosi-joiner-leaver"],
    ["SA_GOSI_WAGE_AMENDMENT", "generateSaGosiWageAmendment", "gosi-wage-amendment"]]) {
    check(`SA ${type} is a month form`, panel.includes(`${type}: ["month", ${fn}]`));
    check(`SA ${fn} posts to /saudi-arabia/reports/${path}`, svc.includes(`"/api/payroll/saudi-arabia/reports/${path}"`));
  }
  check("sa_month uses the period panel", /\[[^\]]*"sa_month"[^\]]*\]\.includes\(form\.generator\)/.test(panel));
  check("SA final settlement is a per-employee form", /"sa_employee"[^\]]*\]\.includes\(form\.generator\)/.test(panel)
    && panel.includes("sa_employee: generateSaFinalSettlementStatement")
    && svc.includes('"/api/payroll/saudi-arabia/reports/final-settlement-statement"'));
}

// Switzerland (Bugs 42/43, 2026-12-17): the QST declaration per month, AHV/FAK and UVG/KTG per year.
{
  const panel = read("modules/payroll/Reports/StatutoryFormPanel.jsx");
  const svc = read("service/payrollService.js");
  for (const [type, kind, fn, path] of [["CH_QST_DECLARATION", "month", "generateChQstDeclaration", "qst-declaration"],
    ["CH_AHV_FAK_ANNUAL", "year", "generateChAhvFakAnnual", "ahv-fak-annual"],
    ["CH_UVG_KTG_ANNUAL", "year", "generateChUvgKtgAnnual", "uvg-ktg-annual"]]) {
    check(`CH ${type} is a ${kind} form`, panel.includes(`${type}: ["${kind}", ${fn}]`));
    check(`CH ${fn} posts to /switzerland/reports/${path}`, svc.includes(`"/api/payroll/switzerland/reports/${path}"`));
  }
  check("ch_month / ch_year use the period panel", /\[[^\]]*"ch_month", "ch_year"[^\]]*\]\.includes\(form\.generator\)/.test(panel));
}

// Generated report downloads (2026-12-21): a template without fields never
// gives a blank PDF; India / UK / Canada forms download as their form PDF,
// never as a ZIP of the generic certificate or a fields-only table.
{
  const renderer = read("modules/payroll/Reports/templateReportRenderer.js");
  const preview = read("modules/payroll/Reports/GeneratedReportPreview.jsx");
  const history = read("modules/payroll/Reports/GeneratedReportsHistoryTable.jsx");
  check("no fields -> an error, not a blank file", /if \(!columns\.length\) throw new Error\(NO_FIELDS_MESSAGE\)/.test(renderer));
  check("the no-fields message says how to fix it", /Ask a Super Admin to add fields to the template/.test(renderer));
  check("an employer-level PDF prints label / value down the page",
    renderer.includes('[{ key: "label", label: "Field" }, { key: "value", label: "Value" }]'));
  for (const t of ["FORM_122", "FORM_123", "FORM_124", "FORM_130", "FORM_138", "P45", "P60", "UK_P11D", "UK_P32",
                   "T4", "CA_T4_SUMMARY", "RL1", "ROE", "PD7A"]) {
    check(`${t} has a form PDF`, renderer.includes(`"${t}"`));
  }
  check("form type lists live in one place", !/const (INDIA|UK_CA)_FORM_TYPES/.test(preview));
  check("preview: per-employee forms show no ZIP", preview.includes("isPerEmployee ? (!hasFormPdf && ("));
  check("preview: employer-level forms hide the fields-only PDF", preview.includes("{!hasFormPdf && (\n                <button"));
  check("preview: table downloads show the error as a toast", /function handleTableDownload[\s\S]*addToast\?\.\(err\.message/.test(preview));
  check("history: forms get the Form PDF action first", /formPdfRegion\(r\) \? \([\s\S]*handleDownloadFormPdf\(r\)[\s\S]*: r\.documentScope === "PER_EMPLOYEE"/.test(history));
  check("history: download errors show their own message", /catch \(err\) \{\s*addToast\?\.\(err\?\.message \|\| "Failed to download report\."/.test(history));
}

// ── India Forms 122 / 124 / 123 import + Reports status (2026-12-21 / 12-22) ──
{
  const I = await load("modules/payroll/Reports/indiaStatutoryImport.js");
  const overview = {
    taxYear: "2026-27", currentTaxYear: "2026-27",
    employees: [
      { id: 1, employeeCode: "EMP003", name: "Imran Shaik", dateOfJoining: "2026-07-01", taxRegime: "old", panOnFile: true,
        counts: { declarations: { Draft: 0, Submitted: 0, Approved: 0 }, claims: { Draft: 1, Submitted: 0, Approved: 1, Rejected: 0 }, benefits: { Draft: 0, Issued: 1 } } },
      { id: 2, employeeCode: "EMP004", name: "Priya Rao", dateOfJoining: null, taxRegime: "new", panOnFile: false,
        counts: { declarations: { Approved: 0 }, claims: { Draft: 0 }, benefits: { Issued: 0 } } },
    ],
    records: [
      { form: "124", id: 5, employeeCode: "EMP003", type: "SECTION_80C", amount: "150000.00", status: "Approved", reference: "RCPT-1", date: null },
      { form: "123", id: 6, employeeCode: "EMP004", type: "CAR", amount: "48000.00", status: "Issued", reference: null, date: "2026-04-01" },
    ],
  };

  // Scope and pre-filled template
  check("scope: all / selected / one", I.employeesForScope(overview, "all").length === 2
    && I.employeesForScope(overview, "selected", [2]).map((e) => e.employeeCode).join() === "EMP004"
    && I.employeesForScope(overview, "one", [], 1).map((e) => e.employeeCode).join() === "EMP003");
  const one = I.indiaImportTemplate(overview, I.employeesForScope(overview, "one", [], 1), { includeExisting: true });
  const claimsSheet = one["Form 124 claims"];
  check("template: one pre-filled row per chosen employee on each form sheet", ["Form 122 declarations", "Form 124 claims", "Form 123 benefits"].every((n) => one[n].length === 2 && one[n][1][0] === "EMP003"));
  check("template: reference columns filled from the Employees module and marked (not read)",
    claimsSheet[0].slice(1, 5).every((h) => /\(not read\)$/.test(h)) && claimsSheet[1].slice(1, 5).join("|") === "Imran Shaik|2026-07-01|Old|Yes");
  check("template: form columns left empty", claimsSheet[1].slice(5).every((v) => v === ""));
  check("template: Already recorded lists only the chosen employees' records", one["Already recorded"].length === 3 && one["Already recorded"][2][1] === "EMP003" && one["Already recorded"][2][4] === 150000);
  check("template: Already recorded can be left out", !I.indiaImportTemplate(overview, overview.employees, { includeExisting: false })["Already recorded"]);
  check("template: column widths fit the headings", I.columnWidths(claimsSheet).every((c, i) => c.wch >= String(claimsSheet[0][i]).length));

  // Reading the filled workbook
  const H = claimsSheet[0];
  const at = (h) => H.indexOf(h);
  const claimRow = (code, type, amount, ev, extra = {}) => { const r = Array(H.length).fill(""); r[0] = code; r[1] = "Ignored name"; r[at("Claim type")] = type; r[at("Claimed amount")] = amount; r[at("Evidence reference")] = ev; for (const [h, v] of Object.entries(extra)) r[at(h)] = v; return r; };
  const book = {
    ...one,
    "Form 124 claims": [H, claimRow("EMP003", "80C", 150000, "RCPT-1"), [...claimsSheet[1]], claimRow("EMP003", "HRA", "180000", "RENT-1", { "Monthly rent (HRA)": 15000, "Rent months (HRA)": 12 })],
    "Form 123 benefits": [one["Form 123 benefits"][0],
      (() => { const r = [...one["Form 123 benefits"][1]]; const h = one["Form 123 benefits"][0]; r[h.indexOf("Benefit type")] = "CAR"; r[h.indexOf("Taxable value")] = 12000; r[h.indexOf("Valuation date")] = "12/01/2026"; return r; })(),
      (() => { const r = [...one["Form 123 benefits"][1]]; const h = one["Form 123 benefits"][0]; r[h.indexOf("Benefit type")] = "CAR"; r[h.indexOf("Taxable value")] = 1; r[h.indexOf("Valuation date")] = new Date(2026, 3, 1); return r; })()],
    "Form 122 declarations": [["Employee ID", "Previous salary", "Previous TDS", "Employed from"], ["EMP003", "3,00,000", 0, "1 Apr 2026"]],
  };
  const parsed = I.parseIndiaImportBook(book);
  check("parse: an untouched pre-filled row is skipped; filled rows keep their row numbers", parsed.payload.claims.map((r) => r.row_number).join() === "2,4");
  check("parse: values sent as text; (not read) columns never sent", parsed.payload.claims[0].claimed_amount === "150000" && parsed.payload.claims[1].rent_months === "12"
    && Object.keys(parsed.payload.claims[0]).every((k) => k === "row_number" || /^[a-z_]+$/.test(k)) && !JSON.stringify(parsed.payload).includes("Ignored name"));
  check("parse: short headings still read", parsed.payload.declarations[0].prior_employer_salary === "3,00,000" && parsed.payload.declarations[0].prev_employment_from === "2026-04-01");
  check("parse: an ambiguous date refuses that row with its sheet, row and column", parsed.payload.benefits.length === 1
    && parsed.errors.some((e) => /^Form 123 benefits, row 2, column Valuation date: .*ambiguous/.test(e)) && parsed.rejected.benefits[0].row === 2);
  check("parse: an Excel date cell becomes YYYY-MM-DD", parsed.payload.benefits[0].valuation_date === "2026-04-01");
  check("parse: missing required heading is named", I.parseIndiaImportSheet("claims", [["Employee ID", "Claim type"], ["E1", "80C"]]).errors.some((e) => e.includes('"Claimed amount"')));
  check("parse: a CSV is recognised by its headings", I.detectSheetKind("upload.csv", ["Employee ID", "Benefit type"]) === "benefits");
  check("parse: no form sheet is reported", I.parseIndiaImportBook({ Sheet1: [["a"], ["b"]] }).errors.some((e) => e.startsWith("No Form 122")));

  // Review, save and refused rows
  const result = {
    taxYear: "2026-27",
    claims: { accepted: [{ row: 2, employeeName: "Imran Shaik", warnings: ["80C above the limit"] }], refused: [{ row: 4, reason: "Rent above ₹1,00,000 a year needs the landlord's PAN." }] },
    declarations: { accepted: [{ row: 2, employeeName: "Imran Shaik", warnings: [] }], refused: [] },
    benefits: { accepted: [{ row: 3, employeeName: "Imran Shaik", warnings: [] }], refused: [] },
  };
  const claimReview = I.reviewRows("claims", parsed.payload, result, parsed.rejected, overview);
  check("review: warning / refused rows with their notes", claimReview.map((r) => r.result).join() === "warning,refused" && claimReview[1].notes[0].includes("landlord"));
  const benefitReview = I.reviewRows("benefits", parsed.payload, result, parsed.rejected, overview);
  check("review: rows refused while reading are listed as refused", benefitReview.map((r) => `${r.row}:${r.result}`).join() === "2:refused,3:ok");
  check("review: counts", JSON.stringify(I.reviewCounts(claimReview)) === JSON.stringify({ ok: 0, warning: 1, refused: 1 }));
  const kept = I.acceptedOnly(parsed.payload, result);
  check("save: only rows the server accepted are sent", kept.claims.map((r) => r.row_number).join() === "2" && kept.benefits.length === 1 && kept.declarations.length === 1);
  const refusedBook = I.refusedRowsWorkbook(book, result, parsed.rejected);
  const rc = refusedBook["Form 124 claims"];
  check("refused rows file: only refused rows, with a Reason column", rc.length === 2 && rc[0].at(-1) === I.REASON_HEADING && rc[1][0] === "EMP003" && rc[1].at(-1).includes("landlord")
    && refusedBook["Form 123 benefits"].length === 2 && !refusedBook["Form 122 declarations"]);
  check("refused rows file: uploads again with the Reason column ignored", I.parseIndiaImportBook(refusedBook).payload.claims.length === 1
    && !("reason" in I.parseIndiaImportBook(refusedBook).payload.claims[0]));

  // Status line
  const [imran, priya] = overview.employees;
  const s124 = I.employeeStatus(imran, "in_form_124", "2026-27");
  check("status: counts per form", s124.lines.find(([f]) => f === "Form 124")[1] === "2 claims · 1 Draft · 1 Approved" && s124.lines.find(([f]) => f === "Form 122")[1] === "none" && s124.hint === null);
  check("status: hint when Form 124 has no claims", /No Form 124 claims for 2026-27/.test(I.employeeStatus(priya, "in_form_124", "2026-27").hint));
  check("status: hint when Form 122 has no approved declaration", /No approved Form 122 declaration/.test(I.employeeStatus(imran, "in_form_122", "2026-27").hint));
  check("status: Form 130 hint when no PAN; none for Form 123", /no PAN on file/.test(I.employeeStatus(priya, "in_form_130", "2026-27").hint) && I.employeeStatus(priya, "in_form_123", "2026-27").hint === null);

  // Layout (source)
  const panel = read("modules/payroll/Reports/IndiaStatutoryImportPanel.jsx");
  const formPanel = read("modules/payroll/Reports/StatutoryFormPanel.jsx");
  const statusSrc = read("modules/payroll/Reports/IndiaEmployeeRecordsStatus.jsx");
  const modal = read("modules/payroll/Payroll_Employees/IndiaStatutoryFormsModal.jsx");
  check("import: checks first (dry run), saves only accepted rows", panel.includes("importIndiaStatutoryRecords(parsed.payload, true)") && panel.includes("importIndiaStatutoryRecords(acceptedOnly(preview.payload, preview.result), false)"));
  check("import: Save and approve needs the confirmation tick", /disabled=\{busy \|\| !checked\} onClick=\{\(\) => save\(true\)\}/.test(panel));
  check("import: scope choice all / selected / one and the Already recorded tick", panel.includes('setScope("all")') && panel.includes('setScope("selected")') && panel.includes('setScope("one")') && panel.includes("setIncludeExisting"));
  check("India helpers only for India 122 / 123 / 124 / 130", formPanel.includes('const isIndia = country === "IN" && IN_STATUS_FORMS.includes(form.generator)')
    && formPanel.includes("isIndia && IN_IMPORT_FORMS.includes(form.generator) && !india.forbidden"));
  check("Generate is not disabled by the status hint", formPanel.includes("disabled={!employeeId || !selected} onClick={handleGenerate}"));
  check("Manage opens the employee window on the form's tab", statusSrc.includes("initialTab={TAB_FOR_FORM[form]") && modal.includes('initialTab = "gratuity"'));
  check("status line never shows a PAN, only on file / missing", !/\.pan\b|panNumber/.test(statusSrc));
}

// Org Admin Reports: Void and the generate → preview / History refresh path.
{
  const history = read("modules/payroll/Reports/GeneratedReportsHistoryTable.jsx");
  const page = read("modules/payroll/Reports/ReportsPage.jsx");
  check("Void is offered only to payroll operators", history.includes("const canVoid = canOperatePayroll(role)")
    && history.includes('canVoid && r.status !== "Void" && ('));
  check("Void sends the reason the user typed, then reloads History", history.includes("await voidGeneratedReport(voiding.id, reason)")
    && /<ConfirmDialog[\s\S]*?\breason\b[\s\S]*?\/>/.test(history));
  check("Built-in generating panels receive onGenerated", ["INForm138Panel", "CAPd7aPanel", "USForm941Panel", "USForm940Panel"]
    .every((p) => page.includes(`(props) => <${p} {...props} />`))
    && ["CAPd7aPanel", "USForm941Panel", "USForm940Panel"].every((p) => read(`modules/payroll/Reports/${p}.jsx`).includes("onGenerated?.(generated)")));
}


{
  // 2026-12-23: due dates follow the template's Active status; no per-date Activate button.
  const cal = read("components/reportTemplates/FilingCalendarTab.jsx");
  check("filing calendar has no per-date Activate button", !cal.includes("handleActivate") && !cal.includes("setFilingCalendarEntryStatus"));
  check("filing calendar explains dates go live with the template", cal.includes('data-testid="calendar-follows-template"')
    && cal.includes("go live automatically when this report template is made Active"));
}

{
  // Bug 27 (2026-12-30): the report PDF button did nothing. pdfmake 0.3's fonts module registers its files only when
  // pdfmake is already loaded; loaded in parallel (on demand) the fonts came first and every PDF failed, silently.
  const { createRequire } = await import("node:module");
  const require = createRequire(import.meta.url);
  const fontsModule = require("pdfmake/build/vfs_fonts.js");          // the fonts module first, as the race can order it
  const pdfMake = require("pdfmake/build/pdfmake.js");
  const { registerPdfFonts } = await load("utils/exportTable.js");
  registerPdfFonts(pdfMake, fontsModule);
  let built = 0;
  try {
    built = (await pdfMake.createPdf({ content: ["Employer Payment Summary (EPS/FPS) £62,142"] }).getBuffer()).length;
  } catch (err) {
    built = 0;
  }
  check("table PDF builds when the fonts module loads before pdfmake", built > 0);
  const preview = read("modules/payroll/Reports/GeneratedReportPreview.jsx");
  const history = read("modules/payroll/Reports/GeneratedReportsHistoryTable.jsx");
  check("report preview waits for the download, so a failure shows a message",
    preview.includes("await downloadGeneratedReportAs(report, format)"));
  check("generated reports table waits for the download, so a failure shows a message",
    history.includes("await downloadGeneratedReportAs(report, format)"));
  check("exportToPdf waits for pdfmake's download", read("utils/exportTable.js").includes("await pdfMake.createPdf(docDefinition).download("));
}

if (failures.length) {
  console.error(`report-template UI validation: ${failures.length} failed, ${passed} passed`);
  for (const f of failures) console.error(`  ✗ ${f}`);
  process.exit(1);
}
console.log(`report-template UI validation: ${passed} checks passed`);
