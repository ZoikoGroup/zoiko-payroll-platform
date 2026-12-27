// Zoiko Commercial (Super Admin) checks that need no browser:
//  A1  every action that emails a customer goes through the recipients confirm dialog and sends an explicit flag
//  A5  a contract with no price / 0 price is refused unless "Complimentary" has a reason; Issue invoice is disabled with a tooltip
//  B1  both pages and both CSV exports take their segment from the server's shared definition (billing/status_definitions.py)
// The terms rules are executed for real (orderFormTerms.js is plain JS); the rest are wiring checks. The backend behaviour is
// covered by backend/tests/test_billing_documents.py, test_order_form_lifecycle.py and test_revenue_report.py.
import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { pathToFileURL } from "node:url";

const SRC = join(resolve(dirname(fileURLToPath(import.meta.url)), ".."), "src");
const read = (p) => readFileSync(join(SRC, p), "utf-8").replace(/\r\n/g, "\n");
const failures = [];
const need = (name, cond) => { if (!cond) failures.push(name); };

// ── A5: the real validation rules ─────────────────────────────────────────────────────────────────────────────
const terms = await import(pathToFileURL(join(SRC, "components/superAdmin/orderForms/orderFormTerms.js")).href);
const base = () => ({ ...terms.emptyTerms(), contract_reference: "OF-1" });
need("A5: no price is an error", Boolean(terms.validateTerms(base()).errors.amount));
need("A5: price 0 is an error", Boolean(terms.validateTerms({ ...base(), amount: "0" }).errors.amount));
need("A5: a real price passes", !terms.validateTerms({ ...base(), amount: "1200" }).errors.amount);
need("A5: complimentary without a reason is an error", Boolean(terms.validateTerms({ ...base(), complimentary: true }).errors.complimentary_reason));
const comp = { ...base(), complimentary: true, complimentary_reason: "Pilot approved by CEO" };
need("A5: complimentary with a reason passes", !terms.validateTerms(comp).errors.amount && !terms.validateTerms(comp).errors.complimentary_reason);
const compPayload = terms.payloadFromTerms(comp).negotiated_price_terms;
need("A5: complimentary payload carries the flag and reason", compPayload.complimentary === true && compPayload.complimentary_reason === "Pilot approved by CEO" && compPayload.amount === undefined);

const drawer = read("components/superAdmin/orderForms/ContractDrawer.jsx");
need("A5: Issue invoice is disabled with the 'Add a price first' tooltip",
  /disabled=\{!\(Number\(row\.price\?\.amount\) > 0\)\} title=\{Number\(row\.price\?\.amount\) > 0 \? undefined : "Add a price first"\}/.test(drawer));

// ── A1: confirm dialogs + explicit flags ──────────────────────────────────────────────────────────────────────
const svc = read("service/commandCenterService.js");
need("A1: sendOrderForm sends confirm_send", /order-form\/send`, \{\s*method: "POST",\s*params: \{ confirm_send: true \}/.test(svc));
need("A1: resend sends confirm_send", (svc.match(/confirm_send: true/g) || []).length >= 3);
need("A1: accept sends send_email", /order-form\/accept`, \{[^}]*params: \{ send_email: Boolean\(sendEmail\) \}/s.test(svc));
need("A1: contract drawer confirms send / record-as-signed / amend / renew",
  (drawer.match(/<SendConfirmDialog/g) || []).length >= 4 && /send_email: sendEmail/.test(drawer) && /acceptOrderForm\(id, (true|false)\)/.test(drawer));
need("A1: new order form page confirms 'Save and send' and 'Record as signed'",
  (read("pages/SuperAdmin/OrderFormsPage.jsx").match(/<SendConfirmDialog/g) || []).length >= 2);
need("A1: revenue page confirms the invoice email", /<SendConfirmDialog/.test(read("pages/SuperAdmin/RevenueCollectionsPage.jsx")));
need("A1: email-log drawer confirms resend", (read("components/superAdmin/BillingEmailsDrawer.jsx").match(/<SendConfirmDialog/g) || []).length >= 3);
const dlg = read("components/superAdmin/SendConfirmDialog.jsx");
need("A1: dialog lists recipients, blocks double click, shows a spinner", /getBillingRecipients/.test(dlg) && /if \(busy\) return;/.test(dlg) && /animate-spin/.test(dlg));

// ── B1: one segment definition, both pages, both CSVs ─────────────────────────────────────────────────────────
const subs = read("pages/SuperAdmin/SubscriptionsBillingPage.jsx");
const rev = read("pages/SuperAdmin/RevenueCollectionsPage.jsx");
need("B1: subscription cards use the server segment", /r\.segment === "paying"/.test(subs) && /r\.segment === "free_plan"/.test(subs) && /r\.segment === "in_trial"/.test(subs) && /r\.segment === "trial_ended"/.test(subs));
need("B1: no local 'Paying = ACTIVE' rule is left on the Subscriptions page", !/key: "paying"[^\n]*displayStatus\(r\) === "ACTIVE"/.test(subs));
need("B1: Subscriptions CSV exports the server segment", /key: "segment", label: "Segment", accessor: \(r\) => r\.segment_label/.test(subs));
need("B1: Revenue CSV derives its status from the server segment", /p\.segment === "free_plan"/.test(rev) && /p\.segment === "contract"/.test(rev));
need("B1: Revenue trial lists split by the server segment", /t\.segment !== "trial_ended"/.test(rev) && /t\.segment === "trial_ended"/.test(rev));

// ── C1: no "Not set" in the plan forms; every limit is a number or Unlimited; features are On/Off switches ──────────
const plans = read("pages/SuperAdmin/PlansEntitlementsPage.jsx");
need("C1: no 'Not set' option or placeholder", !/Not set/.test(plans.replace(/\/\/[^\n]*/g, "")));
need("C1: limits are number-or-Unlimited and required", /required=\{v\.mode === "number"\}/.test(plans) && /Unlimited/.test(plans));
need("C1: features are On/Off switches", /role="switch"/.test(plans));
need("C1: the payload sends 'unlimited' / 'on' / 'off', never null", /"unlimited" : Number/.test(plans) && /"on" : "off"/.test(plans));
need("C1: the form refuses to submit with a missing limit", (plans.match(/Every limit needs a number or Unlimited/g) || []).length >= 2);
need("A4: the raw 'Add entitlement flag' panel is gone", !/Add Entitlement Flag/.test(plans) && !/Plan Version ID/.test(plans));

// ── C4 / C6 ───────────────────────────────────────────────────────────────────────────────────────────────────────
need("C4: prices are shown and proposed per currency, no conversion", /Prices by currency/.test(plans) && /never converts/.test(plans) && /published_prices/.test(plans));
need("C6: override org is found by search, not a typed id", /Find organization \(name, code, email or country\)/.test(plans) && !/Organization ID/.test(plans));
need("C6: overrides can be removed with a reason", /removeEntitlementOverride/.test(plans) && /Granted by/.test(plans));

// ── D ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
const subsPage = read("pages/SuperAdmin/SubscriptionsBillingPage.jsx");
const dunDlg = read("components/superAdmin/DunningPolicyDialog.jsx");
const termsDlg = read("components/superAdmin/PaymentTermsDialog.jsx");
const emailSw = read("components/superAdmin/BillingEmailSettingsDialog.jsx");
const emailLog = read("components/superAdmin/BillingEmailsDrawer.jsx");
need("D1: toolbar actions are grouped into menus", /ToolbarMenu label="Billing settings"/.test(subsPage) && /ToolbarMenu label="Tools"/.test(subsPage));
need("D3: the organization drawer opens on an Overview tab", /SubscriptionOverview/.test(subsPage) && /Account details/.test(read("components/superAdmin/OrganizationDetailDrawer.jsx")));
need("D5: email log is wide, recipients truncate, 'Welcome' label", /max-w-5xl/.test(emailLog) && /truncate[^"]*"[^>]*title=\{e\.recipient\}/.test(emailLog) && /organization_created": "Welcome"/.test(emailLog));
need("D6: dunning text counts from the due date and validates the order", /invoice DUE DATE/.test(dunDlg) && !/counts? from the first failed payment/i.test(dunDlg) && /must come in order/.test(dunDlg) && /warning email day must be before/.test(dunDlg));
need("D7: billing emails are real switches with a per-change reason", /role="switch"/.test(emailSw) && /Reason \(required, recorded in the audit log\)/.test(emailSw));
need("D8: payment terms limited to 0-120 days", /max="120"/.test(termsDlg) && /0 to 120/.test(termsDlg));

need("no window.prompt/alert/confirm in the Super Admin billing pages", ![plans, subsPage, read("pages/SuperAdmin/RevenueCollectionsPage.jsx"), read("pages/SuperAdmin/OrderFormsPage.jsx")].some((t) => /window\.(prompt|alert|confirm)\(/.test(t)));
need("override removal uses the in-app reason dialog", /ReasonDialog/.test(plans) && !/window\.prompt/.test(plans));

// ── G1 / G3 ───────────────────────────────────────────────────────────────────────────────────────────────────────
const wordDlg = read("components/superAdmin/DunningWordingDialog.jsx");
need("G3: wording dialog previews, sends a test to me and needs a confirm", /Send test to me/.test(wordDlg) && /Confirm wording/.test(wordDlg) && /Preview/.test(wordDlg));
need("G3: switching notices ON asks first and names the overdue organizations", /overdue right now/.test(dunDlg) && /setConfirmOn\(true\)/.test(dunDlg));
need("G1: Set by <Super Admin> on <date> is shown", /Set by/.test(read("components/superAdmin/SetByLine.jsx")) && /SetByLine/.test(termsDlg) && /SetByLine/.test(dunDlg));
need("G1: no 'pending finance' wording left in the Super Admin screens", ![dunDlg, termsDlg, wordDlg, emailSw, subsPage].some((t) => /pending finance|finance approval/i.test(t)));

// ── H ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
const taxDlg = read("components/superAdmin/TaxRulesDialog.jsx");
need("H1: tax rules dialog (entity, country, name, rate, applies to, reverse-charge note, effective date, reason)", ["Issuing entity", "Customer country", "Tax name", "Rate (%)", "Applies to", "Reverse-charge note", "Effective from", "Reason for change"].every((t) => taxDlg.includes(t)));
need("H1: reachable from Billing settings", /TaxRulesDialog/.test(subsPage) && /label: "Tax rules"/.test(subsPage));
need("G2: issuing entities menu entry", /Issuing entities/.test(subsPage));
need("H3: revenue page shows tax collected separately and says revenue excludes tax", /Tax collected \(not revenue\)/.test(read("pages/SuperAdmin/RevenueCollectionsPage.jsx")) && /NOT including tax/.test(read("pages/SuperAdmin/RevenueCollectionsPage.jsx")));

// ── E ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
const cDrawer = read("components/superAdmin/orderForms/ContractDrawer.jsx");
const ofPageSrc = read("pages/SuperAdmin/OrderFormsPage.jsx");
need("E1: Draft and Sent filter chips", /key: "draft", label: "Draft"/.test(ofPageSrc) && /Sent \(awaiting signature\)/.test(ofPageSrc));
need("E2: org picker hides test orgs by default and shows the reason", /Include test organizations/.test(ofPageSrc) && /block_reason/.test(ofPageSrc));
need("E3: the ZP-OF number is the main contract ID; customer reference is separate and optional", /order_form_number/.test(ofPageSrc) && /Customer ref/.test(ofPageSrc) && /\(optional\)/.test(read("components/superAdmin/orderForms/ContractTermsForm.jsx")));
need("E4/E8: needs-attention bar, uninvoiced count, Signed PDF missing chip", /uninvoiced contract/.test(ofPageSrc) && /Signed PDF missing/.test(ofPageSrc) && /Invoice due/.test(ofPageSrc));
need("E5: issue-invoice modal shows due terms, locked currency, differs warning, tax preview, recipients", /Differs from contract price/.test(cDrawer) && /readOnly/.test(cDrawer) && /Tax \(not configured\)/.test(cDrawer) && /Will be emailed to/.test(cDrawer) && /-day terms/.test(cDrawer));
need("E6: invoice rows have Number, Issued, Due, Amount, Paid on, Status and View/Download/Resend/Mark paid/Credit note", ["Number", "Issued", "Due", "Paid on", "Status"].every((h) => cDrawer.includes(`>${h}</th>`)) && ["View", "Resend", "Mark paid", "Credit note"].every((t) => cDrawer.includes(t)));
need("E7: mark paid asks date, method, reference, reason and offers the receipt email through the confirm dialog", /Payment date/.test(cDrawer) && /Method/.test(cDrawer) && /Reason \(required, audited\)/.test(cDrawer) && /Mark paid &amp; email receipt/.test(cDrawer));
need("E7: statuses read Outstanding / Paid / Overdue / Credited", ["Outstanding", "Overdue", "Credited", "Paid"].every((w) => read("components/superAdmin/orderForms/orderFormTerms.js").includes(`"${w}"`)));

need("E9: the ended-contract drawer says what the organization became", /org_status_after/.test(cDrawer) && /After the contract ended/.test(cDrawer));
need("E10: every drawer action reloads the drawer and the list", /const done = \(\) => \{ setDialog\(null\); load\(\); onChanged\?\.\(\); \}/.test(cDrawer));

// 2026-12-21: no plan change without payment; the real card in Revenue & Collections.
const orgSub = read("modules/organization-admin/SubscriptionPage.jsx");
const billingSvc = read("service/billingService.js");
if (!/payment_required \|\| result\?\.needs_card/.test(orgSub) || !orgSub.includes("Payment needed to complete upgrade") || !orgSub.includes("pending-upgrade-banner"))
  failures.push("Subscription page: an upgrade that still needs payment must say 'Payment needed to complete upgrade' with a Pay button, not claim the plan changed");
if (!orgSub.includes("Cancel scheduled change") || !orgSub.includes("Changes to ") || !billingSvc.includes("scheduled-change/cancel"))
  failures.push("Subscription page: a scheduled downgrade shows 'Changes to <plan> on <date>' with a Cancel scheduled change button");
if (!orgSub.includes("starts after payment") || !orgSub.includes("planChangeBlocked") || !orgSub.includes("planChange.reason"))
  failures.push("Subscription page: trial choice reads 'Scheduled: <plan> - starts after payment'; contract orgs see the server's reason instead of plan buttons");
if (!rev.includes("function CardCell") || !rev.includes("card.tone") || !rev.includes("<CardCell card={p.card} />") || !rev.includes("<CardCell card={t.card}"))
  failures.push("Revenue & Collections: the Card column (trials, pending and paying) renders the server's card status, red only for a paying org");
// 2026-12-22: plan limits (Off / Warn / Enforce), usage vs limit, disabled buttons with a reason.
const limitsDialog = read("components/superAdmin/PlanLimitsDialog.jsx");
const subsLimitsPage = read("pages/SuperAdmin/SubscriptionsBillingPage.jsx");
const overview = read("components/superAdmin/SubscriptionOverview.jsx");
const runsPage = read("modules/payroll/PayRollRuns/PayrollRunsPage.jsx");
const apiPage = read("modules/organization-admin/ApiClientsPage.jsx");
if (!limitsDialog.includes("already over this limit") || !limitsDialog.includes("Reason for the change") || !limitsDialog.includes("Enforce"))
  failures.push("Plan limits dialog: switching to Enforce lists the organizations already over the limit and needs a reason");
if (!subsLimitsPage.includes("PlanLimitsDialog") || !subsLimitsPage.includes("over_limit") || !subsLimitsPage.includes("Plan limits"))
  failures.push("Subscriptions & Billing: Billing settings -> Plan limits and the 'Over a plan limit' segment");
if (!overview.includes("Usage vs plan limits") || !overview.includes("getOrganizationPlanLimits"))
  failures.push("Organization drawer Overview shows usage vs limit per key");
if (!runsPage.includes("runsBlocked") || !runsPage.includes("PlanLimitHint") || !apiPage.includes("apiBlocked") || !apiPage.includes("PlanLimitHint"))
  failures.push("Create run / New API client are disabled with a reason and an Upgrade plan link when the limit is enforced");
if (!orgSub.includes("plan-limit-warning") || !orgSub.includes("plan-usage"))
  failures.push("Subscription page shows plan usage and a warning when over a limit in Warn mode");
// ── Contact sales: a pop-up with Copy / Gmail / email app, never a bare mailto: that does nothing without an email app ──
const sales = await import(pathToFileURL(join(SRC, "utils/contactSales.js")).href);
need("Contact sales: mailto carries the address and encoded subject",
  sales.salesMailtoHref() === "mailto:sales@zoikogroup.com?subject=Zoiko%20Payroll%20Enterprise%20inquiry");
const gmail = new URL(sales.salesGmailHref());
need("Contact sales: Gmail compose link fills the address and subject",
  gmail.hostname === "mail.google.com" && gmail.searchParams.get("view") === "cm"
  && gmail.searchParams.get("to") === sales.SALES_EMAIL && gmail.searchParams.get("su") === sales.SALES_SUBJECT);
const salesDialog = read("components/billing/ContactSalesDialog.jsx");
need("Contact sales dialog: Copy, Open in Gmail (new tab), Open email app, Escape closes",
  salesDialog.includes("navigator.clipboard.writeText(SALES_EMAIL)") && salesDialog.includes("salesGmailHref()")
  && salesDialog.includes('target="_blank"') && salesDialog.includes('rel="noopener noreferrer"')
  && salesDialog.includes("salesMailtoHref()") && salesDialog.includes('"Escape"'));
for (const page of ["modules/organization-admin/SubscriptionPage.jsx", "components/auth/register/PlanStep.jsx"]) {
  const src = read(page);
  need(`${page}: "contact sales" opens the dialog, no bare mailto: link`,
    src.includes("<ContactSalesDialog") && !src.includes('href="mailto:'));
}

// ── Sign-up address: always a plain /register, the step lives in the history entry (Back / refresh still work) ──
const registerPage = read("pages/RegisterPage.jsx");
need("Register: no ?step= is written to the address", !registerPage.includes("setSearchParams") && !/step:\s*String\(/.test(registerPage));
need("Register: the step is kept in the history entry (location state) and read back first",
  registerPage.includes("registerStep: target") && registerPage.includes("location.state?.registerStep")
  && registerPage.includes('parseStep(stateStep ?? searchParams.get("step"))'));
need("Register: Continue/Back push a history entry; corrections and the provider return replace it",
  /function goToStep[\s\S]*?showStep\(target\);/.test(registerPage)
  && registerPage.includes("showStep(step, { replace: true })")
  && /showStep\(isPrivateRelay \? Math\.min\(firstOpen, 2\) : firstOpen, \{ replace: true \}\)/.test(registerPage));
need("Register: an old ?step= / error query is tidied away", registerPage.includes("if (location.search || stateStep !== step)"));

if (failures.length) {
  console.error("billing-commercial validation FAILED:\n - " + failures.join("\n - "));
  process.exit(1);
}
console.log("billing-commercial validation passed");
