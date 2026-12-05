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
check("Approve & Continue is disabled while a selected employee is blocked", detail.includes("selectedBlockedCount > 0") && /disabled=\{loading \|\| totals\.count === 0 \|\| selectedBlockedCount > 0/.test(detail));
check("Payable Days never prints the literal \u2014 for blocked rows (display uses {\"\u2014\"})", !/>\u2014</.test(table));

if (failures.length) { console.error(`run-review-blocked validation FAILED:\n- ${failures.join("\n- ")}`); process.exit(1); }
console.log("run-review-blocked validation passed");
