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

// ── India Forms 122 / 124 / 123 import (2026-12-21) ─────────────────────────
{
  const I = await load("modules/payroll/Reports/indiaStatutoryImport.js");
  const tpl = I.indiaImportTemplate([{ employeeCode: "EMP003", name: "Imran Shaik" }]);
  check("import template: one sheet per form, employee list and how-to", ["Form 122 declarations", "Form 124 claims", "Form 123 benefits", "India employees", "How to fill"].every((n) => tpl[n]));
  check("import template: form sheets are headings only (no example rows to import by mistake)", ["Form 122 declarations", "Form 124 claims", "Form 123 benefits"].every((n) => tpl[n].length === 1));
  check("import template: employee list names the Employee ID", tpl["India employees"][1][0] === "EMP003");

  const book = {
    ...tpl,
    "Form 124 claims": [
      tpl["Form 124 claims"][0],
      ["EMP003", "Imran", "", "80C", 150000, "RCPT-1"],
      ["", "", "", "", "", ""],
      ["EMP003", "Imran", "", "HRA", "180000", "RENT-1", "", 15000, 12, "Owner", "ABCDE1234F"],
    ],
    "Form 123 benefits": [tpl["Form 123 benefits"][0], ["EMP003", "", "", "CAR", 12000, "", "", "", "12/01/2026"], ["EMP003", "", "", "CAR", 1, "", "", "", new Date(2026, 3, 1)]],
    "Form 122 declarations": [["Employee ID", "Previous salary", "Previous TDS", "Employed from"], ["EMP003", "3,00,000", 0, "1 Apr 2026"]],
  };
  const parsed = I.parseIndiaImportBook(book);
  check("import parse: claims read with row numbers, empty row skipped", parsed.payload.claims.map((r) => r.row_number).join() === "2,4");
  check("import parse: values sent as text for the server to check", parsed.payload.claims[0].claimed_amount === "150000" && parsed.payload.claims[1].landlord_pan === "ABCDE1234F" && parsed.payload.claims[1].rent_months === "12");
  check("import parse: headings without the (…) hint and a short sheet still read", parsed.payload.declarations[0].prior_employer_salary === "3,00,000" && parsed.payload.declarations[0].prev_employment_from === "2026-04-01");
  check("import parse: an ambiguous date refuses that row with its sheet, row and column", parsed.payload.benefits.length === 1 && parsed.errors.some((e) => /^Form 123 benefits, row 2, column Valuation date: .*ambiguous/.test(e)));
  check("import parse: an Excel date cell becomes YYYY-MM-DD", parsed.payload.benefits[0].valuation_date === "2026-04-01");
  check("import parse: the name column is never sent", !("employee_name" in parsed.payload.claims[0]) && Object.keys(parsed.payload.claims[0]).every((k) => k === "row_number" || /^[a-z_]+$/.test(k)));
  check("import parse: missing required heading is named", I.parseIndiaImportSheet("claims", [["Employee ID", "Claim type"], ["E1", "80C"]]).errors.some((e) => e.includes('"Claimed amount"')));
  check("import parse: a CSV is recognised by its headings", I.detectSheetKind("upload.csv", ["Employee ID", "Benefit type"]) === "benefits");
  check("import parse: no form sheet is reported", I.parseIndiaImportBook({ Sheet1: [["a"], ["b"]] }).errors.some((e) => e.startsWith("No Form 122")));
  const result = { claims: { accepted: [{ row: 4 }], refused: [{ row: 2 }] }, declarations: { accepted: [], refused: [] }, benefits: { accepted: [{ row: 3 }], refused: [] } };
  const kept = I.acceptedOnly(parsed.payload, result);
  check("import save: only rows the server accepted are sent", kept.claims.map((r) => r.row_number).join() === "4" && kept.declarations.length === 0 && kept.benefits.length === 1);

  const panel = read("modules/payroll/Reports/IndiaStatutoryImportPanel.jsx");
  const formPanel = read("modules/payroll/Reports/StatutoryFormPanel.jsx");
  check("import panel: checks first (dry run), saves only accepted rows", panel.includes("importIndiaStatutoryRecords(parsed.payload, true)") && panel.includes("importIndiaStatutoryRecords(acceptedOnly(preview.payload, preview.result), false)"));
  check("import panel: Save and approve needs the confirmation tick", /disabled=\{busy \|\| !checked\} onClick=\{\(\) => save\(true\)\}/.test(panel));
  check("import panel: shown on the Form 122 / 123 / 124 tabs only", /\["in_form_122", "in_form_123", "in_form_124"\]\.includes\(form\.generator\) && <IndiaStatutoryImportPanel \/>/.test(formPanel));
}

if (failures.length) {
  console.error(`report-template UI validation: ${failures.length} failed, ${passed} passed`);
  for (const f of failures) console.error(`  ✗ ${f}`);
  process.exit(1);
}
console.log(`report-template UI validation: ${passed} checks passed`);
