// Part 1: the readiness panel is grouped by TASK (one card per cause, employees collapsed, a progress line) and only offers actions the
// host handles. Static checks (the panel is JSX and calls the API, so it is read as text under Node).
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = resolve(dirname(fileURLToPath(import.meta.url)), "..", "src");
const panel = readFileSync(resolve(SRC, "modules/payroll/PayRollRuns/PayrollReadinessPanel.jsx"), "utf-8").replace(/\r\n/g, "\n");
const failures = [];
const check = (name, ok) => { if (!ok) failures.push(name); };

check("renders the backend's tasks, not one line per employee", panel.includes("data.tasks") && !panel.includes("data.employees"));
check("one card per task with a count", panel.includes("data-testid={`task-${task.key}`}") && panel.includes("task.count"));
check("company setup card says how many details are missing", panel.includes("Company setup:") && panel.includes("detail"));
check("employees are collapsed under 'Show employees (n)'", panel.includes("Show employees (") && panel.includes("aria-expanded={open}"));
check("a progress line at the top", panel.includes('data-testid="readiness-progress"') && panel.includes("left before"));
check("Zoiko items are information only", panel.includes("Waiting on Zoiko compliance:") && panel.includes("nothing for you to enter"));
check("actions the host does not handle are not shown", panel.includes("HANDLED_HERE") && panel.includes('typeof onAction === "function"'));
check("link actions navigate, tool actions call the host", panel.includes('a.kind === "link" ? navigate(a.path) : onAction(task, a)'));
check("advance warnings are listed separately and never counted as a task left", panel.includes('data-testid="readiness-warnings"') && panel.includes('t.kind === "notice"') && panel.includes('t.kind !== "notice"'));
check("the excluded list is kept", panel.includes("Not in this run ("));

check("a failed check is reported to the run wizard and can be tried again", panel.includes('onStatus?.("error")') && panel.includes("onClick={tryAgain}"));

// Compliance › Documents was removed (2026-12-15); an old link to it opens Overview.
const compliance = readFileSync(resolve(SRC, "modules/payroll/Compliances/CompliancePage.jsx"), "utf-8");
check("no Documents tab", !/Documents/.test(compliance));
check("an unknown ?tab= falls back to the first tab, Overview", compliance.includes('const BASE_TABS = ["Overview",') && compliance.includes("linkedIndex >= 0 ? linkedIndex : activeTab") && !/^\s*documents:/m.test(compliance));

if (failures.length) { console.error(`readiness-panel validation FAILED:\n- ${failures.join("\n- ")}`); process.exit(1); }
console.log("readiness-panel validation passed");
