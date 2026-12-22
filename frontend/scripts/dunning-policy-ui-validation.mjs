// Dunning policy (Super Admin, Subscriptions & Billing). Fails when the dialog stops requiring a reason, stops
// sending the audited PUT, stops blocking double submits, or the page stops mounting it. Wiring check only; the real
// behaviour is covered by backend/tests/test_batchA3_dunning_notices.py.
import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = join(resolve(dirname(fileURLToPath(import.meta.url)), ".."), "src");
const read = (p) => readFileSync(join(SRC, p), "utf-8").replace(/\r\n/g, "\n");
const failures = [];
const need = (name, cond) => { if (!cond) failures.push(name); };

const svc = read("service/commandCenterService.js");
need("service GETs the policy", /apiFetch\("\/api\/super-admin\/billing\/dunning-policy"\)/.test(svc));
need("service PUTs policy + reason", /dunning-policy", \{ method: "PUT", body: \{ policy, reason \} \}/.test(svc));

const dlg = read("components/superAdmin/DunningPolicyDialog.jsx");
need("reason input is required", /id="dp-reason"[^>]*required/.test(dlg));
need("submit is blocked while saving", /if \(saving\) return;/.test(dlg) && /disabled=\{saving\}/.test(dlg));
need("every day input has an accessible label", (dlg.match(/aria-label=\{`\$\{s\.label\}: (warning|restriction) day`\}/g) || []).length === 2);
need("server error is shown", /role="alert"/.test(dlg) && /err\?\.message/.test(dlg));

const page = read("pages/SuperAdmin/SubscriptionsBillingPage.jsx");
need("dialog has the Send dunning notices switch and tells the Super Admin to review the wording first", /Send dunning notices/.test(dlg) && /notices_enabled/.test(dlg) && /You are the approver/.test(dlg) && !/pending finance/i.test(dlg));
need("page mounts the dialog", /<DunningPolicyDialog/.test(page) && /setPolicyOpen\(true\)/.test(page));

const ent = read("components/superAdmin/IssuingEntityDialog.jsx");
need("issuing entities service PUTs entities + reason", /issuing-entities", \{ method: "PUT", body: \{ entities, reason \} \}/.test(svc));
need("issuing entity reason is required", /id="ie-reason"[^>]*required/.test(ent));
need("issuing entity submit blocked while saving", /if \(saving\) return;/.test(ent) && /disabled=\{saving/.test(ent));
need("page mounts the issuing entity dialog", /<IssuingEntityDialog/.test(page) && /setEntityOpen\(true\)/.test(page));

if (failures.length) { console.error("dunning-policy-ui-validation FAILED:\n - " + failures.join("\n - ")); process.exit(1); }
console.log("dunning-policy-ui-validation OK");
