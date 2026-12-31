// QA BUG 8 / 10 (Part 0): the run review screen explains blocked employees and a failed preview request.
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const SRC = resolve(dirname(fileURLToPath(import.meta.url)), "..", "src");
const dir = "modules/payroll/PayRollRuns/";
const rb = await import(pathToFileURL(resolve(SRC, `${dir}reviewBlocked.js`)).href);
const read = (p) => readFileSync(resolve(SRC, p), "utf-8").replace(/\r\n/g, "\n");

const failures = [];
const check = (name, ok) => { if (!ok) failures.push(name); };

const pas = "France PAS rate not available (no personalised rate and no neutral grid applied for the employee in the active France pack)";
check("one reason is the SHORT line", rb.blockedBannerText([{ code: "PAS_NOT_RESOLVED", count: 19, message: pas }], 19).startsWith("19 employees blocked: No PAS rate for the pay date."));
check("the banner no longer prints the long engine text", !rb.blockedBannerText([{ code: "PAS_NOT_RESOLVED", count: 19, message: pas }], 19).includes("no neutral grid"));
check("singular", rb.blockedBannerText([{ code: "X", count: 1, message: "m" }], 1).startsWith("1 employee blocked: m."));
check("two reasons are grouped with counts", rb.blockedBannerText([{ code: "A", count: 2, message: "a" }, { code: "B", count: 1, message: "b" }], 3).startsWith("3 employees blocked: a (2); b (1)."));
check("no summary: a plain count", rb.blockedBannerText(undefined, 4) === "4 employees blocked and excluded from the totals.");

const facts = "France employee facts missing - enter them on the employee record, they are never assumed: cadre, short_contract, apprentice, working_hours (a part-time employee's hours decide the SMIC minimum)";
check("employee facts: a short list of the missing fields", rb.shortReasonFor("EMPLOYEE_FACTS_MISSING", facts) === "Missing: cadre, short contract, apprentice, working hours");
check("row tooltip uses the short reason", rb.shortBlockedReason({ blockedReasonCode: "EMPLOYEE_FACTS_MISSING", blockedReasonMessage: facts }) === "Missing: cadre, short contract, apprentice, working hours");
check("PAS short line", rb.shortBlockedReason({ blockedReasonCode: "PAS_NOT_RESOLVED", blockedReasonMessage: pas }) === "No PAS rate for the pay date");
check("an unknown code keeps its own (short) text", rb.shortBlockedReason({ blockedReasonCode: "AE_X", blockedReasonMessage: "Emirati total wage AED 3,000 is below the AED 6,000 minimum" }) === "Emirati total wage AED 3,000 is below the AED 6,000 minimum");
const long = "x".repeat(300);
check("long unknown reason is cut to a preview", rb.shortBlockedReason({ blockedReasonMessage: long }).length <= 112 && rb.shortBlockedReason({ blockedReasonMessage: long }).endsWith("…"));
check("falls back to the code", rb.shortBlockedReason({ blockedReasonCode: "SOME_CODE" }) === "SOME_CODE");

// Italy employer setup (2026-12-07): short, whole lines instead of a sentence cut mid-word.
const itScope = "no INPS contribution-rate rows configured for CSC_70501 — an unconfigured classification never falls back to a national average rate (IT-002)";
check("Italy: missing INPS rows name the classification", rb.shortReasonFor("X", itScope) === "No INPS rates for CSC_70501 (Italy Employer Profile / Italy pack)");
check("Italy: the banner groups them without cutting", rb.blockedBannerText([{ code: "X", count: 20, message: itScope }, { code: "Y", count: 1, message: "no Italian statutory profile in force for the pay date" }], 21)
  === "21 employees blocked: No INPS rates for CSC_70501 (Italy Employer Profile / Italy pack) (20); no Italian statutory profile in force for the pay date (1). The readiness panel lists what to fix.");
check("Italy: no CSC", rb.shortReasonFor("X", "the INPS rate depends on the employer's CSC code (spec §7); none is configured") === "Italy Employer Profile: CSC code not set");

const compliance = read("modules/payroll/Compliances/CompliancePage.jsx");
check("Compliance ?tab=it opens the Italy Employer Profile (readiness link)", compliance.includes('it: "Italy Employer Profile"'));
check("Italy Employer Profile tab shows for 'Italy' as well as 'IT'",
  compliance.includes('normalizeCountryCode(companyDetails.jurisdictionCountry) === "IT" && !italyPaused ? [IT_EMPLOYER_TAB]'));
check("Italy Employer Profile tab is hidden while Italy is paused", compliance.includes('const italyPaused = pausedCountries.includes("Italy")'));
check("Mexico tabs are hidden while Mexico is paused", compliance.includes('const mexicoPaused = pausedCountries.includes("Mexico")')
  && compliance.includes("...(isMexico && !mexicoPaused ? [MX_TAB, MX_SS_TAB] : [])"));
const paused = read("utils/pausedCountries.js");
check("sign-up hides Italy, Mexico and Brazil before the server answers",
  paused.includes('DEFAULT_PAUSED_COUNTRIES = ["Italy", "Mexico", "Brazil"]'));
check("Brazil tab is hidden while Brazil is paused", compliance.includes('const brazilPaused = pausedCountries.includes("Brazil")')
  && compliance.includes("...(isBrazil && !brazilPaused ? [BR_TAB] : [])"));

const real = rb.describePreviewFailure({ status: 400, errorCode: "MISSING_COMPLIANCE_CONFIGURATION", message: "No statutory configuration found for 'active statutory pack' (FR)", requestId: "req-1" });
check("a real server error shows its code, message and request id", real.text.includes("[MISSING_COMPLIANCE_CONFIGURATION]") && real.text.includes("active statutory pack") && real.text.includes("Request ID: req-1") && !real.unexpected);
const generic = rb.describePreviewFailure({ status: 500, errorCode: "INTERNAL_SERVER_ERROR", message: "Something went wrong on the server. Please try again later." });
check("only a bare 500 stays generic", generic.unexpected && /Something went wrong on the server \(HTTP 500\)/.test(generic.text));
check("no message at all still says something", /Failed to calculate payroll preview/.test(rb.describePreviewFailure({ status: 502 }).text));

const page = read(`${dir}PayrollRunsPage.jsx`);
const table = read(`${dir}RunsTable.jsx`);
const detail = read(`${dir}RunDetailPage.jsx`);
const api = read("service/api.js");
check("the page shows the server's failure (code, message, request id)", page.includes("describePreviewFailure(err)") && page.includes("previewError={previewError}"));
check("the API client keeps the request id", api.includes("requestId"));
check("blocked rows show the short reason, also as the tooltip", table.includes("shortBlockedReason(emp)") && table.includes("title={shortBlockedReason(emp)}"));
check("a run-level banner is built from blockedSummary", detail.includes("blockedBannerText(previewData?.blockedSummary"));
check("Approve & Continue is disabled while a selected employee is blocked", detail.includes("selectedBlockedCount > 0") && /disabled=\{loading \|\| creatingRun \|\| totals\.count === 0 \|\| selectedBlockedCount > 0/.test(detail));
check("Payable Days never prints the literal \u2014 for blocked rows (display uses {\"\u2014\"})", !/>\u2014</.test(table));

// Bug 16 (2026-12-16, Saudi): employees with no attendance showed Ready, 31/31 days and full pay.
const sa = (id, gross, net, extra = {}) => ({ id, monthlyGross: gross, monthlyTax: 0, monthlyContributions: gross - net, monthlyNet: net, ...extra });
const saRows = [sa(1, 10000, 9000), sa(2, 8000, 7200), sa(3, 5000, 4500, { blocked: true, monthlyGross: null, monthlyNet: null, monthlyContributions: null })];
const gap = (id) => ({ employeeId: id, recordedDays: 0, expectedDays: 21, missingDays: 21 });
const merged = rb.mergeAttendanceMissing({}, [1, 2, 3], { required: true, missing: [gap(2), gap(3)] });
check("attendance: missing rows are remembered by employee", Object.keys(merged).sort().join() === "2,3");
check("attendance: a re-check of only the ticked employees keeps the unticked one's gap", Object.keys(rb.mergeAttendanceMissing(merged, [1, 3], { required: true, missing: [] })).join() === "2");
check("attendance: a report-only policy never holds pay back", Object.keys(rb.mergeAttendanceMissing(merged, [2, 3], { required: false, missing: [gap(2)] })).length === 0);
const gated = rb.withAttendanceGate(saRows, merged, false, [1, 2, 3]);
check("attendance: a missing row has no figures and shows recorded/expected days",
  gated[1].monthlyGross === null && gated[1].monthlyNet === null && gated[1].attendanceMissing.recordedDays === 0 && gated[1].attendanceMissing.expectedDays === 21);
check("attendance: a complete row is untouched", gated[0] === saRows[0]);
const totals = { count: 2, totalGross: 18000, totalTax: 0, totalContributions: 1800, totalNet: 16200 };   // the blocked row is not in the server totals
const shown = rb.totalsWithoutAttendanceGaps(totals, gated);
check("attendance: the missing row's pay leaves the totals (blocked rows were never in them)",
  shown.count === 1 && shown.totalGross === 10000 && shown.totalNet === 9000 && shown.totalContributions === 1000);
const overridden = rb.withAttendanceGate(saRows, merged, true, [1, 2]);
check("attendance: with the override a ticked row shows its pay as Ready (override)", overridden[1].attendanceOverridden && overridden[1].monthlyNet === 7200
  && rb.totalsWithoutAttendanceGaps(totals, overridden).totalNet === 16200);
check("attendance: the override never covers an unticked row", rb.withAttendanceGate(saRows, merged, true, [1])[1].attendanceMissing);
check("attendance: the grid shows Attendance missing and the recorded days", table.includes("Attendance missing") && table.includes("recorded")
  && table.includes("emp.blocked || emp.notCalculated || emp.attendanceMissing ? null"));
check("attendance: the review cards use the totals without the gaps", detail.includes("totalsWithoutAttendanceGaps(totals, enrichedEmployees)") && detail.includes("fmtCurrency(shownTotals.totalNet)"));
check("attendance: ticking / unticking on the review step checks attendance again", page.includes("const changeSelection = (next)") && page.includes("if (next.length) loadReadiness(next);")
  && page.includes("mergeAttendanceMissing(prev, empIds, data)"));

// 2026-12-31: row status while the batched preview runs (Pending / Calculating / Failed, never "Not calculated").
{
  const running = rb.calculationStatusOf({ loading: true, progress: { ids: [1, 2, 3, 4], calculatingIds: [2], failedIds: [] },
    failedBatches: [{ ids: [3], message: "Failed to fetch" }], selectedIds: [1, 2, 3, 4, 5] });
  check("calc status: waiting row is Pending", running(1)?.status === "pending" && running("1")?.status === "pending");
  check("calc status: row of the batch at the server is Calculating", running(2)?.status === "calculating");
  check("calc status: row of a failed batch is Failed with its reason", running(3)?.status === "failed" && running(3).message === "Failed to fetch");
  check("calc status: a row outside the calculation has none", running(5) === null);
  const firstFailed = rb.calculationStatusOf({ loading: true, progress: { ids: [1, 2], calculatingIds: [], failedIds: [1, 2] } });
  check("calc status: rows of a failed batch are Failed before any batch worked", firstFailed(2)?.status === "failed");
  const done = rb.calculationStatusOf({ loading: false, progress: { ids: [1], calculatingIds: [1] }, failedBatches: [] });
  check("calc status: nothing is Pending once the calculation finished", done(1) === null);
  const whole = rb.calculationStatusOf({ loading: false, previewFailed: true, failedMessage: "No statutory configuration", selectedIds: [7] });
  check("calc status: a failed preview marks the selected rows Failed with the reason",
    whole(7)?.status === "failed" && whole(7).message === "No statutory configuration" && whole(8) === null);
}

if (failures.length) { console.error(`run-review-blocked validation FAILED:\n- ${failures.join("\n- ")}`); process.exit(1); }
console.log("run-review-blocked validation passed");
