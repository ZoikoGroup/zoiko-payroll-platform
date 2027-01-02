import { api, getAccessToken, API_BASE_URL } from "./api";
import { getCurrencyForCountry, getCountryNameFromCode, normalizeCountryCode } from "../utils/currency";

// ── Company Profile ────────────────────────────────────
export const getCompanyProfile = async () => {
  try {
    const data = await api.get("/api/payroll/filings");
    const company = data?.company || data || null;
    if (!company) return null;
    // Map jurisdiction to currency code — delegates to utils/currency.js's
    // comprehensive map (46 currencies) instead of a narrow IN/US/UK-only
    // table, which silently fell back to USD for AU/DE/CA and anything else.
    const jurisdiction = company.jurisdictionCountry || company.jurisdiction_country || "";
    const currencyInfo = getCurrencyForCountry(jurisdiction);
    return {
      ...company,
      currency: currencyInfo?.code || null,  // unknown country: no currency, never a guessed USD
    };
  } catch {
    return null;
  }
};

// ── Compliance packs (inlined from compliancePacks.js) ──
export const COMPLIANCE_COUNTRIES = [
  { code: "IN", name: "India" },
  { code: "US", name: "United States" },
  { code: "UK", name: "United Kingdom" },
  { code: "AU", name: "Australia" },
  { code: "DE", name: "Germany" },
  { code: "CA", name: "Canada" },
  // Caribbean production jurisdictions (2026-09-21). The ~25 other
  // Caribbean jurisdictions ("Coming Soon") are NOT listed here — this
  // array feeds the real, configurable Compliance jurisdiction picker;
  // Coming Soon entries live only in utils/caribbeanJurisdictions.js's
  // region-grouped master, which is a display-only view.
  { code: "BB", name: "Barbados" },
  { code: "KY", name: "Cayman Islands" },
  { code: "DO", name: "Dominican Republic" },
  { code: "GY", name: "Guyana" },
  { code: "JM", name: "Jamaica" },
  { code: "BS", name: "Bahamas" },
  { code: "TT", name: "Trinidad and Tobago" },
  // France (2026-09-24, ZP-FR-ENG-001) — Europe expansion.
  { code: "FR", name: "France" },
  // Ireland (2026-09-25, ZP-IE-ENG-001) — Europe expansion.
  { code: "IE", name: "Ireland" },
];

export const DEFAULT_COUNTRY = "IN";

// Delegates to utils/currency.js's comprehensive country/currency map
// instead of a narrow IN/US/UK-only table, which silently defaulted every
// other jurisdiction (AU/DE/CA...) back to "India" — e.g. the Compliance
// page's "{country} compliance pack" badge. Handles both storage forms seen
// in this field historically — a 2-letter code ("AU") from the country
// dropdown, or a full name ("India") from the old schema default.
export function getCountryMeta(country) {
  // No jurisdiction recorded: say so. It used to answer "India", which put "India compliance pack" on the page of
  // organisations that had not set (or could not load) a country, e.g. a South-Africa-only organisation.
  if (!country) return { name: "Not set" };
  const code = normalizeCountryCode(country) || (country.length === 2 ? country.toUpperCase() : "");
  const name = getCountryNameFromCode(code) || country;
  return { name };
}

export function getFieldPack(country) {
  return [
    { label: "Company Legal Name", field: "name", type: "text" },
    { label: "Company Type", field: "type", type: "text" },
    { label: "Tax Registration No. (PAN/GST)", field: "taxNo", type: "text" },
    { label: "Employer ID", field: "employerId", type: "text" },
    { label: "Registered Address", field: "address", type: "text" },
    { label: "Industry", field: "industry", type: "text" },
    { label: "Jurisdiction — Country", field: "jurisdictionCountry", type: "text" },
    { label: "Jurisdiction — State", field: "jurisdictionState", type: "text" },
    { label: "Compliance Pack", field: "compliancePack", type: "text" },
  ];
}

// ── Dashboard ──────────────────────────────────────────
export const getDashboardSummary = async ({ year, month } = {}) => {
  try {
    const params = {};
    if (year) params.year = year;
    if (month) params.month = month;
    return await api.get("/api/payroll/dashboard/summary", { params });
  } catch {
    // `unavailable` lets the cards say the figures could not be loaded instead
    // of presenting zeros as real totals.
    return { totalPayrollCost: 0, headcount: 0, activeCount: 0, pendingApprovals: 0, totalGross: 0, totalTaxes: 0, totalNet: 0, unavailable: true };
  }
};

// country (ISO code): that country's payslips only, every point in its
// currency (points then carry `currency`). Omitted: whole runs, all currencies.
export const getDashboardTrend = async ({ months = 6, year, month, country } = {}) => {
  try {
    const params = { months };
    if (year) params.year = year;
    if (month) params.month = month;
    if (country) params.country = country;
    const res = await api.get("/api/payroll/dashboard/trend", { params });
    return Array.isArray(res) ? res : [];
  } catch {
    return [];
  }
};

export const getDashboardRecentRuns = async ({ year, month } = {}) => {
  try {
    const params = {};
    if (year) params.year = year;
    if (month) params.month = month;
    const res = await api.get("/api/payroll/runs", { params });
    const runs = Array.isArray(res) ? res : [];
    return runs.slice(0, 5);
  } catch {
    return [];
  }
};

export const getRecentActivity = async ({ year, month } = {}) => {
  try {
    const params = {};
    if (year) params.year = year;
    if (month) params.month = month;
    const res = await api.get("/api/payroll/dashboard/activity", { params });
    return Array.isArray(res) ? res : [];
  } catch {
    return [];
  }
};

export const getDashboardBreakdowns = async ({ year, month } = {}) => {
  try {
    const params = {};
    if (year) params.year = year;
    if (month) params.month = month;
    return await api.get("/api/payroll/dashboard/breakdowns", { params });
  } catch {
    return { byDepartment: [], payTypes: [], deductions: [] };
  }
};

// ── Employees ──────────────────────────────────────────
// Errors come back as an empty list unless `throwOnError` — the employee
// list page needs the real error to explain a no-plan (403) refusal.
export const getEmployees = async (params, { throwOnError = false } = {}) => {
  try {
    const res = await api.get("/api/payroll/employees", { params });
    const list = res?.items || res?.data || res || [];
    return Array.isArray(list) ? list : [];
  } catch (err) {
    if (throwOnError) throw err;
    return [];
  }
};

export const getEmployeeById = async (id) => {
  return await api.get(`/api/payroll/employees/${id}`);
};

export const createEmployee = async (payload) => {
  return await api.post("/api/payroll/employees", payload);
};

export const updateEmployee = async (id, payload) => {
  return await api.put(`/api/payroll/employees/${id}`, payload);
};

// ── Germany statutory profile / ELStAM boundary (Phase 8N) ──────────────
// Never calls ELSTER/BZSt — these are plain CRUD/import calls against
// Zoiko's own backend, exactly like every other function in this file.

export const getEmployeeStatutoryProfile = async (employeeId, asOf) => {
  return await api.get(`/api/payroll/employees/${employeeId}/statutory-profile`, {
    params: asOf ? { as_of: asOf } : {},
  });
};

export const getEmployeeStatutoryProfileHistory = async (employeeId) => {
  return await api.get(`/api/payroll/employees/${employeeId}/statutory-profile/history`);
};

export const createEmployeeStatutoryProfile = async (employeeId, payload) => {
  return await api.post(`/api/payroll/employees/${employeeId}/statutory-profile`, payload);
};

export const importEmployeeElstamPayload = async (employeeId, payload) => {
  return await api.post(`/api/payroll/employees/${employeeId}/elstam-import`, payload);
};

export const getEmployeeElstamImportAttempts = async (employeeId) => {
  return await api.get(`/api/payroll/employees/${employeeId}/elstam-imports`);
};

// ── Germany ELStAM change-list batches (Phase 8O Super Admin surface) ───
// Metadata-only records (no live ELSTER polling, no auto-apply) — see
// backend service.create_elstam_change_list_batch's own docstring.

export const createElstamChangeListBatch = async (payload) => {
  return await api.post("/api/payroll/germany/elstam-change-list-batches", payload);
};

export const listElstamChangeListBatches = async () => {
  return await api.get("/api/payroll/germany/elstam-change-list-batches");
};

export const getElstamChangeListBatch = async (id) => {
  return await api.get(`/api/payroll/germany/elstam-change-list-batches/${id}`);
};

export const updateElstamChangeListBatchStatus = async (id, payload) => {
  return await api.patch(`/api/payroll/germany/elstam-change-list-batches/${id}/status`, payload);
};

// Phase 8BF — read-only, org-independent (these registries are global):
// whether Germany's statutory registries are published/effective today, so
// the employee-creation form can warn BEFORE an org admin creates a DE
// employee, instead of only failing closed at actual payroll-run time.
export const getGermanyStatutoryConfigurationReadiness = async () => {
  return await api.get("/api/payroll/germany/statutory-configuration-readiness");
};

// Phase 8BI — Germany statutory payroll summary, aggregated from real,
// persisted PayslipItem/PayrollRun rows (never a fabricated figure). Optional
// periodStart/periodEnd (YYYY-MM-DD) filter by the owning run's period.
export const getGermanyPayrollSummaryReport = async (params = {}) => {
  return await api.get("/api/payroll/germany/reports/summary", { params });
};

// ── Germany ELSTER transmission boundary (Phase 8BF) ─────────────────────
// These calls only prepare/validate GermanyElsterTransmission records and
// certificate-config references against Zoiko's own backend — they never
// transmit to ELSTER/BZSt (the transmitter is BLOCKED_EXTERNAL and fails
// closed by design). No Transferticket is ever fabricated.

export const getGermanyElsterCertificateConfig = async () => {
  return await api.get("/api/payroll/germany/elster-certificate-config");
};

export const setGermanyElsterCertificateConfig = async (payload) => {
  return await api.put("/api/payroll/germany/elster-certificate-config", payload);
};

export const createGermanyElsterTransmission = async (payload) => {
  return await api.post("/api/payroll/germany/elster-transmissions", payload);
};

export const listGermanyElsterTransmissions = async () => {
  return await api.get("/api/payroll/germany/elster-transmissions");
};

export const validateGermanyElsterTransmission = async (id) => {
  return await api.post(`/api/payroll/germany/elster-transmissions/${id}/validate`);
};

export const transmitGermanyElsterTransmission = async (id) => {
  return await api.post(`/api/payroll/germany/elster-transmissions/${id}/transmit`);
};

// ── Germany overtime/shift-premium (Phase 8AC-8AH backend; Phase 8AI
// frontend) ──────────────────────────────────────────────────────────
// Fact capture → statutory classification → wage-tax/SI calculation →
// premium component → explicit payslip attachment. Never calls PAP/
// ELStAM/ELSTER — plain CRUD/calculation-preview calls against Zoiko's
// own backend, exactly like every other function in this file.

export const listGermanyOvertimeWorkRecords = async (employeeId, { dateFrom, dateTo } = {}) => {
  return await api.get(`/api/payroll/employees/${employeeId}/germany-overtime-work-records`, {
    params: { dateFrom: dateFrom || undefined, dateTo: dateTo || undefined },
  });
};

export const createGermanyOvertimeWorkRecord = async (employeeId, payload) => {
  return await api.post(`/api/payroll/employees/${employeeId}/germany-overtime-work-records`, payload);
};

export const setGermanyOvertimeWorkRecordApproval = async (employeeId, recordId, hrApprovalStatus) => {
  return await api.post(
    `/api/payroll/employees/${employeeId}/germany-overtime-work-records/${recordId}/approval`,
    { hrApprovalStatus },
  );
};

export const classifyGermanyOvertimeWorkRecord = async (employeeId, recordId) => {
  return await api.post(`/api/payroll/employees/${employeeId}/germany-overtime-work-records/${recordId}/classification`);
};

export const getGermanyOvertimeClassification = async (employeeId, recordId) => {
  return await api.get(`/api/payroll/employees/${employeeId}/germany-overtime-work-records/${recordId}/classification`);
};

export const calculateGermanyOvertimeWageTax = async (employeeId, recordId) => {
  return await api.post(`/api/payroll/employees/${employeeId}/germany-overtime-work-records/${recordId}/wage-tax-calculation`);
};

export const getGermanyOvertimeWageTaxResult = async (employeeId, recordId) => {
  return await api.get(`/api/payroll/employees/${employeeId}/germany-overtime-work-records/${recordId}/wage-tax-calculation`);
};

export const calculateGermanyOvertimeSocialInsurance = async (employeeId, recordId) => {
  return await api.post(`/api/payroll/employees/${employeeId}/germany-overtime-work-records/${recordId}/social-insurance-calculation`);
};

export const getGermanyOvertimeSocialInsuranceResult = async (employeeId, recordId) => {
  return await api.get(`/api/payroll/employees/${employeeId}/germany-overtime-work-records/${recordId}/social-insurance-calculation`);
};

export const buildGermanyOvertimePremiumComponents = async (employeeId, recordId) => {
  return await api.post(`/api/payroll/employees/${employeeId}/germany-overtime-work-records/${recordId}/premium-components`);
};

export const getGermanyOvertimePremiumComponents = async (employeeId, recordId) => {
  return await api.get(`/api/payroll/employees/${employeeId}/germany-overtime-work-records/${recordId}/premium-components`);
};

export const attachGermanyOvertimePremiumComponentToPayslip = async (employeeId, recordId, componentId, payslipItemId) => {
  return await api.post(
    `/api/payroll/employees/${employeeId}/germany-overtime-work-records/${recordId}/premium-components/${componentId}/attach-to-payslip`,
    { payslipItemId },
  );
};

// Phase 8AQ — explicit detach. Reverses attach; never deletes the
// component or its attach history (see GermanyOvertimePanel.jsx).
export const detachGermanyOvertimePremiumComponentFromPayslip = async (employeeId, recordId, componentId) => {
  return await api.post(
    `/api/payroll/employees/${employeeId}/germany-overtime-work-records/${recordId}/premium-components/${componentId}/detach-from-payslip`,
  );
};

// Phase 8AO — batch attach. Still explicit/operator-initiated (see
// GermanyOvertimePanel.jsx's own docstring) — the caller supplies exact
// (componentId, payslipItemId) pairs; every pair is re-validated
// server-side regardless of what this UI believes about eligibility.
export const listGermanyOvertimePremiumComponentsForBatchAttach = async ({ employeeId, workDateFrom, workDateTo, attachmentState } = {}) => {
  return await api.get("/api/payroll/germany-overtime-premium-components/eligible-for-batch-attach", {
    params: {
      employeeId: employeeId || undefined, workDateFrom: workDateFrom || undefined,
      workDateTo: workDateTo || undefined, attachmentState: attachmentState || undefined,
    },
  });
};

export const batchAttachGermanyOvertimePremiumComponentsToPayslips = async (items) => {
  return await api.post("/api/payroll/germany-overtime-premium-components/batch-attach", { items });
};

export const deleteEmployee = async (id) => {
  return await api.delete(`/api/payroll/employees/${id}`);
};

// UK Statutory Sick Pay / Statutory Family Pay calculator (ZP-TAX-UK-
// 2026-27-001 §11/§12 gap-closure Phase 5, 2026-09-09) — an on-demand
// preview, not a payslip mutation. `payload` shape matches the backend's
// UKStatutoryPayRequest: { employeeId, paymentType, eventStartDate,
// weekNumber?, qualifyingDaysInPeriod?, qualifyingDaysPerWeek?,
// averageWeeklyEarnings?, includeEmployerRecovery?, priorYearTotalClass1Nic? }.
export const calculateUkStatutoryPay = async (payload) => {
  return await api.post("/api/payroll/uk/statutory-pay/calculate", {
    employee_id: payload.employeeId,
    payment_type: payload.paymentType,
    event_start_date: payload.eventStartDate,
    week_number: payload.weekNumber ?? 1,
    qualifying_days_in_period: payload.qualifyingDaysInPeriod ?? null,
    qualifying_days_per_week: payload.qualifyingDaysPerWeek ?? null,
    average_weekly_earnings: payload.averageWeeklyEarnings ?? null,
    include_employer_recovery: payload.includeEmployerRecovery ?? false,
    prior_year_total_class1_nic: payload.priorYearTotalClass1Nic ?? null,
  });
};

// UK NI category relief-eligibility facts (Freeport/Investment Zone/
// veteran/apprentice, ZP-TAX-UK-2026-27-001 §8.2/§9.3 gap-closure Part 2,
// 2026-09-09) — feeds derive_ni_category() once _UK_DERIVE_NI_CATEGORY_
// ENABLED_COUNTRIES is on (enabled 2026-09-10). Same snake_case-request/
// camelCase-response split as the court-orders API above.
export const listUkNiReliefFacts = async (employeeId) => {
  return await api.get(`/api/payroll/uk/employees/${employeeId}/ni-relief-facts`);
};

export const createUkNiReliefFact = async (employeeId, payload) => {
  return await api.post(`/api/payroll/uk/employees/${employeeId}/ni-relief-facts`, {
    relief_type: payload.reliefType,
    reference: payload.reference || null,
    effective_from: payload.effectiveFrom,
    effective_to: payload.effectiveTo || null,
  });
};

export const deleteUkNiReliefFact = async (employeeId, factId) => {
  return await api.delete(`/api/payroll/uk/employees/${employeeId}/ni-relief-facts/${factId}`);
};

// UK Court-Ordered Deductions (ZP-TAX-UK-2026-27-001 §17 gap-closure Part
// 8, 2026-09-09) — England & Wales Attachment of Earnings Orders, Scottish
// arrestments, Northern Ireland's own equivalent. The create/list/status
// endpoints take/return snake_case for the create payload (backend has no
// alias on UKCourtOrderCreate) but camelCase for the response
// (UKCourtOrderResponse) — matched exactly below, not assumed consistent.
export const listUkCourtOrders = async (employeeId, status) => {
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  return await api.get(`/api/payroll/uk/employees/${employeeId}/court-orders${query}`);
};

export const createUkCourtOrder = async (employeeId, payload) => {
  return await api.post(`/api/payroll/uk/employees/${employeeId}/court-orders`, {
    jurisdiction: payload.jurisdiction,
    order_type: payload.orderType,
    start_date: payload.startDate,
    court_reference: payload.courtReference || null,
    issue_date: payload.issueDate || null,
    end_date: payload.endDate || null,
    priority: payload.priority !== "" && payload.priority !== undefined ? Number(payload.priority) : null,
    fixed_deduction_rate_pct: payload.fixedDeductionRatePct || null,
    fixed_deduction_amount: payload.fixedDeductionAmount || null,
    protected_earnings_amount: payload.protectedEarningsAmount || null,
    total_amount_to_collect: payload.totalAmountToCollect || null,
  });
};

export const setUkCourtOrderStatus = async (employeeId, orderId, status) => {
  return await api.put(`/api/payroll/uk/employees/${employeeId}/court-orders/${orderId}/status`, { status });
};

export const calculateUkCourtOrderDeductions = async (payload) => {
  return await api.post("/api/payroll/uk/court-orders/calculate", {
    employee_id: payload.employeeId,
    attachable_earnings: payload.attachableEarnings,
    pay_frequency: payload.payFrequency,
    as_of: payload.asOf || null,
  });
};

// UK Employer Annual Charges — Employment Allowance + Class 1A/1B
// (ZP-TAX-UK-2026-27-001 §9.3/§14 gap-closure Phase 6, 2026-09-09).
// Whole-tax-year, run-independent employer liabilities — see the
// matching backend endpoints under /api/payroll/uk/employer-charges/.
export const getUkEmployerChargesSummary = async () => {
  return await api.get("/api/payroll/uk/employer-charges/summary");
};

export const calculateUkEmploymentAllowance = async (employerHasClaimed) => {
  return await api.post("/api/payroll/uk/employer-charges/employment-allowance", {
    employer_has_claimed: employerHasClaimed,
  });
};

export const calculateUkClass1A1BCharge = async (chargeType, amount) => {
  return await api.post("/api/payroll/uk/employer-charges/class-1a-1b", {
    charge_type: chargeType,
    amount,
  });
};

// countryCode: a per-country import — every row is an employee of that
// country (the server refuses rows for another country).
export const bulkCreateEmployees = async (employees, countryCode) => {
  // Expected response shape: { created: [...employees], failed: [{ row, reason }] }
  return await api.post("/api/payroll/employees/bulk", countryCode ? { employees, countryCode } : { employees });
};

export const bulkDeleteEmployees = async (employeeIds) => {
  return await api.post("/api/payroll/employees/bulk-delete", { employee_ids: employeeIds });
};

// Bulk update in batches (2026-12-14). A fill-in sheet for a whole organization (e.g. 449 Germany employees, each also
// getting a statutory profile) in ONE request can run past the 120 s proxy timeout and reach the browser as "Failed to
// fetch" - the same failure the run preview had (previewBatches.js). Rows go BULK_UPDATE_BATCH_SIZE at a time, one
// request after another; the answers are merged into the single-response shape { updated, employees, failed }. Each
// batch is saved by the server on its own, so when a later batch fails the earlier ones stay saved: the failed batch's
// rows are listed in "failed" with the reason instead of throwing (which would wrongly say nothing was changed).
export const BULK_UPDATE_BATCH_SIZE = 100;

export const bulkUpdateEmployees = async (employees) => {
  // Expected response shape: { updated, employees: [...updated], failed: [{ row, reason }] }
  const list = Array.isArray(employees) ? employees : [];
  if (list.length <= BULK_UPDATE_BATCH_SIZE) {
    return await api.post("/api/payroll/employees/bulk-update", { employees: list });
  }
  const merged = { message: "", updated: 0, employees: [], failed: [] };
  for (let i = 0; i < list.length; i += BULK_UPDATE_BATCH_SIZE) {
    const batch = list.slice(i, i + BULK_UPDATE_BATCH_SIZE);
    try {
      const res = await api.post("/api/payroll/employees/bulk-update", { employees: batch });
      merged.updated += Number(res?.updated ?? (res?.employees || []).length) || 0;
      merged.employees.push(...(res?.employees || []));
      merged.failed.push(...(res?.failed || []));
      merged.message = res?.message || merged.message;
    } catch (err) {
      if (i === 0) throw err; // nothing saved yet: the caller's "nothing was changed" message is true
      const reason = `Not saved: ${err?.message || "the update was not accepted"}`;
      merged.failed.push(...batch.map((row) => ({ row: { id: row?.id, name: row?.name }, reason })));
    }
  }
  return merged;
};

// Defined in employeeConstants.js (a plain module, so the employee-import template can be built and tested
// without the API client); re-exported here under the same names.
import { EMPLOYMENT_TYPES, EMPLOYEE_STATUSES, DEPARTMENTS } from "./employeeConstants";
export { EMPLOYMENT_TYPES, EMPLOYEE_STATUSES, DEPARTMENTS };

// ── Payroll Runs ───────────────────────────────────────
export const fetchRuns = async (params) => {
  try {
    const res = await api.get("/api/payroll/runs", { params });
    return Array.isArray(res) ? res : res?.data || res?.items || [];
  } catch {
    return [];
  }
};

export const getRunById = async (id) => {
  return await api.get(`/api/payroll/runs/${id}`);
};

export const getRunItems = async (id) => {
  try {
    const res = await api.get(`/api/payroll/runs/${id}/items`);
    return Array.isArray(res) ? res : res?.data || res?.items || [];
  } catch {
    return [];
  }
};

export const getRunLeaveSummary = async (id) => {
  try {
    return await api.get(`/api/payroll/runs/${id}/leave-summary`);
  } catch {
    return {};
  }
};

export const getBankTransferSummary = async (runId) => {
  return await api.get(`/api/payroll/runs/${runId}/bank-transfer-summary`);
};

// `country` is required by the backend when the run pays employees in more
// than one country (one bank file per country, each in its own currency);
// single-country runs omit it exactly as before.
export const downloadBankTransferFile = async (runId, format, country) => {
  const token = getAccessToken();
  const query = new URLSearchParams();
  if (format) query.set("format", format);
  if (country) query.set("country", country);
  const qs = query.toString();
  const requestUrl = `${API_BASE_URL}/api/payroll/runs/${runId}/bank-transfer-file${qs ? `?${qs}` : ""}`;
  const res = await fetch(requestUrl, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) {
    // Show the server's reason (e.g. "already paid through SEPA") — not a generic failure.
    let detail = "Failed to generate bank transfer file";
    try { detail = (await res.json())?.detail || detail; } catch { /* non-JSON error body */ }
    throw new Error(typeof detail === "string" ? detail : "Failed to generate bank transfer file");
  }
  const blob = await res.blob();
  const disposition = res.headers.get("Content-Disposition") || "";
  const match = disposition.match(/filename="?([^"]+)"?/);
  // The server's name arrives in Content-Disposition (CORS-exposed since the
  // bank-file fix); if a proxy strips it, build the same name (per-country
  // files must not all download under one name).
  // The extension follows what the server actually sent (the Banking Policy
  // format when none was chosen), never a name without one.
  const type = (res.headers.get("Content-Type") || "").toLowerCase();
  const typeExt = type.includes("spreadsheetml") ? "xlsx" : type.includes("csv") ? "csv"
    : type.includes("pdf") ? "pdf" : type.includes("text/plain") ? "txt" : "";
  const ext = typeExt || format || "";
  const filename = match ? match[1] : `bank-transfer_${runId}${country ? `_${country}` : ""}${ext ? `.${ext}` : ""}`;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 100);
  return { filename, size: blob.size };
};

export const createRun = async (payload) => {
  return await api.post("/api/payroll/runs", payload);
};

// Payslips › Review & Approval: send a run under Review back to Draft (the
// reason, >= 10 characters, is recorded in the approval history).
export const returnRunToDraft = async (id, reason) => api.put(`/api/payroll/runs/${id}/return`, { reason });
// A run's status changes, oldest first: [{fromStatus, toStatus, action, reason, actorName, at}].
export const getRunStatusHistory = async (id) => api.get(`/api/payroll/runs/${id}/status-history`);
// A payslip next to the employee's previous payslip, line by line.
export const getPayslipComparison = async (payslipId) => api.get(`/api/payroll/payslips/${payslipId}/comparison`);

// Moves a run one step on. expectedStatus (optional) = the status on screen: a run that has already moved on is
// refused (409, errorCode RUN_STATUS_CHANGED) instead of being moved a second step by a double click or another tab.
export const approveRun = async (id, expectedStatus) => {
  return await api.put(`/api/payroll/runs/${id}/approve`, expectedStatus ? { expectedStatus } : undefined);
};

export const recalculateEmployeePayslip = async (runId, employeeId) => {
  return await api.put(`/api/payroll/runs/${runId}/employees/${employeeId}/recalculate`);
};

export const updateRun = async (id, payload) => {
  return await api.put(`/api/payroll/runs/${id}`, payload);
};

export const deletePayRun = async (id) => {
  return await api.delete(`/api/payroll/runs/${id}`);
};

export const previewPayrollRun = async (employeeIds, country = "IN", periodStart = undefined, periodEnd = undefined, calculationMode = undefined, payDate = undefined, schedule = undefined) => {
  return await api.post("/api/payroll/runs/preview", {
    employeeIds,
    country,
    // Without these, the backend has no pay period to look up attendance
    // records against, so rewards/bonus/other compensation entered on the
    // Attendance screen silently get excluded from the preview totals —
    // even though the actual generated payslip includes them. Sending
    // them here keeps preview and generation in sync.
    ...(periodStart ? { periodStart } : {}),
    ...(periodEnd ? { periodEnd } : {}),
    ...(calculationMode ? { calculationMode } : {}),
    // The run's pay date — Mexico selects the law by it (MX-004) and refuses
    // a preview without it; other countries ignore it.
    ...(payDate ? { payDate } : {}),
    // Pay schedule — a Weekly preview pays CTC / 52, same as the run.
    ...(schedule ? { schedule } : {}),
  });
};

// ── Company Holidays ─────────────────────────────────────
// Shared calendar backing LOP proration in the payroll engine. Intended to
// also replace whatever separate holiday sources the Attendance/Leave pages
// currently use, so all three agree on the same list.
export const getPayrollHolidays = async (year, country) => {
  return await api.get("/api/payroll/holidays", { params: { ...(year ? { year } : {}), ...(country ? { country } : {}) } });
};

// Phase 5 (2027-01-01): per payroll country, holidays saved for the year and the official ones not in the list.
export const getHolidayCoverage = async (year, country) => {
  return await api.get("/api/payroll/holidays/coverage", { params: { year, ...(country ? { country } : {}) } });
};

// Adds only the official holidays with no row yet; existing holidays (and admin edits) never change.
export const addOfficialHolidays = async (year, country) => {
  return await api.post("/api/payroll/holidays/add-official", null, { params: { year, country } });
};

export const upsertPayrollHolidays = async (holidays, country) => {
  // holidays: [{ date: "2026-01-26", name: "Republic Day" }, ...]
  // country: one of the org's payroll countries; omitted = the org's own.
  return await api.post("/api/payroll/holidays/bulk", { holidays, ...(country ? { country } : {}) });
};

export const deletePayrollHoliday = async (id) => {
  return await api.delete(`/api/payroll/holidays/${id}`);
};

// ── Payslips ───────────────────────────────────────────
export const getPayslips = async (params) => {
  try {
    const res = await api.get("/api/payroll/payslips", { params });
    return Array.isArray(res) ? res : res?.data || res?.items || [];
  } catch {
    return [];
  }
};

// Same list, but a failure is reported (getPayslips above returns [] on any
// error, so a page could never tell "no payslips" from "could not load").
export const listPayslips = async (params) => {
  const res = await api.get("/api/payroll/payslips", { params });
  return Array.isArray(res) ? res : res?.data || res?.items || [];
};

// Payslips module: one page of payslips, filtered and sorted on the server.
// params: page, pageSize, sort, direction, search, period, employeeId,
// department, country, status (comma-separated lifecycle), runStatus,
// month (YYYY-MM), financialYear. Returns {items, total, page, pageSize}.
export const getPayslipsPage = async (params = {}) => api.get("/api/payroll/payslips/page", { params });

// Payslips dashboard: counts by lifecycle status, by month / department /
// country (money per country, never summed across currencies) + facets.
export const getPayslipSummary = async (params = {}) => api.get("/api/payroll/payslips/summary", { params });

// Payslip distribution (phase 4): only published payslips (run Paid /
// Closed) can be emailed; the server refuses anything else (409).
export const sendPayslipEmail = async (payslipId) => api.post(`/api/payroll/payslips/${payslipId}/send`);
export const sendPayslipEmails = async (payslipIds) => api.post("/api/payroll/payslips/send", { payslipIds });
export const getPayslipDistributions = async (params = {}) => api.get("/api/payroll/payslip-distributions", { params });
export const retryPayslipDistribution = async (distributionId) =>
  api.post(`/api/payroll/payslip-distributions/${distributionId}/retry`);

// Payslips phase 5 — administrators: employee links, requests, acknowledgements.
export const getPayslipAccessLinks = async (params = {}) => api.get("/api/payroll/payslip-access/links", { params });
export const sendPayslipAccessLink = async (employeeId) => api.post("/api/payroll/payslip-access/links", { employeeId });
export const revokePayslipAccessLink = async (linkId) => api.post(`/api/payroll/payslip-access/links/${linkId}/revoke`);
export const revokeEmployeePayslipLinks = async (employeeId) =>
  api.post(`/api/payroll/payslip-access/employees/${employeeId}/revoke`);
export const getPayslipRequests = async (params = {}) => api.get("/api/payroll/payslip-requests", { params });
export const resolvePayslipRequest = async (requestId, status, note) =>
  api.put(`/api/payroll/payslip-requests/${requestId}`, { status, note });
// Duplicate-copy request: email the payslip to the employee and resolve the request.
export const sendPayslipRequestCopy = async (requestId) =>
  api.post(`/api/payroll/payslip-requests/${requestId}/send-copy`, {});
// Open employee requests, for the badges (one row fetched; the count is `open`).
export const getOpenPayslipRequestCount = async () => {
  try {
    const res = await api.get("/api/payroll/payslip-requests", { params: { status: "open", pageSize: 1 } });
    return Number(res?.open) || 0;
  } catch {
    return 0;
  }
};
export const getPayslipAcknowledgements = async (params = {}) => api.get("/api/payroll/payslip-acknowledgements", { params });

// Payslips phase 5 — the employee's personal link (no login; the token is the
// only credential, so the admin's own session is never sent).
const PUBLIC_PAYSLIPS = "/api/payroll/public/payslips";
export const getPublicPayslips = async (token) =>
  api.get(`${PUBLIC_PAYSLIPS}/${encodeURIComponent(token)}`, { auth: false });
export const acknowledgePublicPayslip = async (token, payslipId) =>
  api.post(`${PUBLIC_PAYSLIPS}/${encodeURIComponent(token)}/payslips/${payslipId}/acknowledge`, {}, { auth: false });
export const raisePublicPayslipRequest = async (token, type, payslipId, message) =>
  api.post(`${PUBLIC_PAYSLIPS}/${encodeURIComponent(token)}/requests`,
    { type, payslipId: payslipId || null, message: message || "" }, { auth: false });
export const fetchPublicPayslipPdf = async (token, payslipId, download = false) => {
  const res = await fetch(
    `${API_BASE_URL}${PUBLIC_PAYSLIPS}/${encodeURIComponent(token)}/payslips/${payslipId}/pdf${download ? "?download=true" : ""}`,
    { credentials: "omit", cache: "no-store" });
  if (!res.ok) {
    let detail = "The payslip could not be opened.";
    try { detail = (await res.json())?.detail || detail; } catch { /* not JSON */ }
    throw new Error(typeof detail === "string" ? detail : "The payslip could not be opened.");
  }
  return res.blob();
};

// Payslips phase 6 — cancel / supersede published payslips (never edited) and
// the revision history.
export const cancelPayslip = async (payslipId, reason) => api.post(`/api/payroll/payslips/${payslipId}/cancel`, { reason });
export const supersedePayslip = async (payslipId, replacementPayslipId, reason) =>
  api.post(`/api/payroll/payslips/${payslipId}/supersede`, { replacementPayslipId, reason });
export const getReplacementCandidates = async (payslipId) =>
  api.get(`/api/payroll/payslips/${payslipId}/replacement-candidates`);
export const getPayslipRevisions = async (params = {}) => api.get("/api/payroll/payslip-revisions", { params });
export const getCountryPayslipCorrections = async () => api.get("/api/payroll/payslip-revisions/country-corrections");

// Payslips phase 7 — server reports (JSON; exported in the browser) and a ZIP
// of selected payslips.
export const getPayslipReportCatalog = async () => api.get("/api/payroll/payslip-reports");
export const getPayslipReport = async (report, params = {}) =>
  api.get(`/api/payroll/payslip-reports/${encodeURIComponent(report)}`, { params });
export const downloadPayslipsZip = async (payslipIds) => {
  const token = getAccessToken();
  const res = await fetch(`${API_BASE_URL}/api/payroll/payslips/zip`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: JSON.stringify({ payslipIds }),
  });
  if (!res.ok) {
    let detail = "The ZIP could not be created.";
    try { detail = (await res.json())?.detail || detail; } catch { /* not JSON */ }
    throw new Error(typeof detail === "string" ? detail : "The ZIP could not be created.");
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `payslips-${payslipIds.length}.zip`;
  a.click();
  URL.revokeObjectURL(url);
};

// Payslips phase 8 — settings, audit log and security overview.
export const getPayslipSettings = async () => api.get("/api/payroll/payslip-settings");
export const updatePayslipSettings = async (payload) => api.put("/api/payroll/payslip-settings", payload);
export const getPayslipAuditLog = async (params = {}) => api.get("/api/payroll/payslip-audit", { params });
export const getPayslipSecurityOverview = async () => api.get("/api/payroll/payslip-settings/security");

export const getPayslipById = async (id) => {
  return await api.get(`/api/payroll/payslips/${id}`);
};

/** Read-only: what makes up one payslip's Total Deductions (own organization only). */
export const getPayslipDeductionCheck = (id) => api.get(`/api/payroll/payslips/${id}/deduction-check`);
/** Read-only: this organization's payslips that carry a LOP deduction or an employee LWF. */
export const getPayslipsDeductionCheckList = () => api.get("/api/payroll/payslips/deduction-check");

// Opens the payslip PDF in a new tab (the browser's own viewer prints it).
export const openPayslipPdf = async (payslip) => {
  const token = getAccessToken();
  const res = await fetch(`${API_BASE_URL}/api/payroll/payslips/${payslip.id}/download`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) throw new Error("Failed to open the payslip PDF");
  const url = URL.createObjectURL(await res.blob());
  // ("noopener" would make window.open return null, hiding a blocked pop-up.)
  const win = window.open(url, "_blank");
  if (!win) {
    URL.revokeObjectURL(url);
    throw new Error("The browser blocked the new tab — allow pop-ups for this site to print.");
  }
  win.opener = null;
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
};

export const downloadPayslip = async (payslip) => {
  const token = getAccessToken();
  const res = await fetch(`${API_BASE_URL}/api/payroll/payslips/${payslip.id}/download`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) throw new Error("Failed to download payslip");
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `payslip-${payslip.id || "download"}.pdf`;
  a.click();
  URL.revokeObjectURL(url);
};

export const downloadRunPayslips = async (runId) => {
  const token = getAccessToken();
  const res = await fetch(`${API_BASE_URL}/api/payroll/runs/${runId}/download`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) throw new Error("Failed to download payslips");
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `payslips_run_${runId}.zip`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 100);
};

export const deletePayslip = async (id) => {
  return await api.delete(`/api/payroll/payslips/${id}`);
};

// ── Jurisdiction Compliance Pack (identity/metadata) ────
export const fetchJurisdictionPack = async (country, state) => {
  try {
    const res = await api.get("/api/payroll/compliance/jurisdiction-packs", {
      params: { country, state: state || undefined },
    });
    const packs = Array.isArray(res) ? res : res?.data || res?.items || [];
    return packs.length > 0 ? packs[0] : null;
  } catch {
    return null;
  }
};

export const upsertJurisdictionPack = async (payload) => {
  return await api.put("/api/payroll/compliance/jurisdiction-packs", payload);
};

// ── Compliance / Filings ───────────────────────────────
//
// fetchContributionRates / fetchTaxSlabs return exactly what the backend
// has — including an empty array when nothing is configured yet — and
// REJECT on a real fetch failure, so the screens can say which of the two it
// is. Never substitute built-in rates here: they would look live.

export const fetchComplianceData = async (params) => {
  try {
    return await api.get("/api/payroll/filings", { params });
  } catch {
    return { company: null, filings: [] };
  }
};

export const fetchContributionRates = async (countryCode) => {
  if (!countryCode) return [];                       // no country known: ask for nothing rather than India's rates
  const res = await api.get("/api/payroll/compliance/contribution-rates", {
    params: { country: countryCode },
  });
  return Array.isArray(res) ? res : res?.data || res?.items || [];
};

export const fetchTaxSlabs = async (countryCode) => {
  if (!countryCode) return [];
  const res = await api.get("/api/payroll/compliance/tax-slabs", {
    params: { country: countryCode },
  });
  return Array.isArray(res) ? res : res?.data || res?.items || [];
};

// A state/province's own canonical MARGINAL_RATE brackets (US state tax,
// CA provincial/territorial tax) — deliberately a SEPARATE fetch from
// fetchTaxSlabs above, which excludes every state-scoped row by design
// (2026-09-11 fix, keeps them out of federal bracket calculation). Returns
// [] (not an error) when state is falsy, matching the backend's own
// falsy-state short-circuit.
export const fetchStateTaxSlabs = async (countryCode, state) => {
  if (!state || !countryCode) return [];
  const res = await api.get("/api/payroll/compliance/tax-slabs/state", {
    params: { country: countryCode, state },
  });
  return Array.isArray(res) ? res : res?.data || res?.items || [];
};

// Real local-tax rates for THIS org's own employees' work_locality codes
// (US City/County/Local Payroll Tax in TaxConfigurationTab.jsx) — resolves
// through the same Active-dataset lookup payroll calculation itself uses,
// so what's shown here is exactly what an employee's paycheck applies.
export const fetchOrgLocalityRates = async (countryCode) => {
  if (!countryCode) return [];
  const res = await api.get("/api/payroll/compliance/locality-rates", {
    params: { country: countryCode },
  });
  return Array.isArray(res) ? res : res?.data || res?.items || [];
};

export const updateCompanyDetails = async (payload) => {
  return await api.put("/api/payroll/compliance/company-details", payload);
};

// ──────────────────────────────────────────────
// Attendance & Compensation (Rewards, Bonus, etc.)
// ──────────────────────────────────────────────

// Fetch all payroll employees as a roster scaffold with default attendance fields.
// WARNING: This does NOT return saved attendance data — it only provides the employee
// list with hardcoded defaults (status: "present", default times, today's date).
// For real saved records, use getAttendanceRecords() or getAttendanceHistory().
export const getEmployeeRoster = async (params = {}) => {
  try {
    const employees = await api.get("/api/payroll/employees/roster", { params });
    const records = Array.isArray(employees) ? employees : [];
    // Add default attendance + compensation fields
    return records.map((emp) => ({
      employeeId: emp.id,
      employeeCode: emp.employee_code || "",
      // The employee's own status (Active / On Leave / Inactive) — `status`
      // below is the attendance status of the row.
      employeeStatus: emp.status || null,
      name: emp.name,
      department: emp.department,
      designation: emp.designation,
      employmentType: emp.employment_type || "",
      // Effective country (own, else the organisation's): decides which
      // holidays are days off for this employee — same rule as the payroll
      // run's attendance check.
      countryCode: emp.country_code || null,
      date: new Date().toISOString().split("T")[0],
      checkIn: "09:00",
      checkOut: "18:00",
      checkInPeriod: "AM",
      checkOutPeriod: "PM",
      breakMinutes: 60,
      status: "present",
      hours: "",
      rewards: 0,
      bonus: 0,
      otherCompensation: 0,
      notes: "",
    }));
  } catch {
    return [];
  }
};

// Backward-compatible alias (prefer getEmployeeRoster in new code)
export const getAttendanceBase = getEmployeeRoster;

// Save attendance + compensation records for a pay period
// `mode`: "overwrite" (default) replaces existing days; "fill_empty" keeps
// days that already have a record. `reason` lands on the audit row.
// `skipLocked`: days inside an Approved / Paid run are left out (listed in lockedSkipped) instead of refusing the whole save.
export const saveAttendanceRecords = async (records, { mode, reason, source, skipLocked } = {}) => {
  return await api.post("/api/payroll/attendance/bulk", {
    records,
    ...(mode ? { mode } : {}),
    ...(skipLocked ? { skip_locked: true } : {}),
    ...(reason ? { reason } : {}),
    ...(source ? { source } : {}),
  });
};

// Dry run of a bulk or uploaded save: day codes, hours, overtime, working days and row errors. Saves nothing.
export const previewAttendance = async (records, { mode, source, periodStart, periodEnd } = {}) => {
  return await api.post("/api/payroll/attendance/preview", {
    records,
    ...(mode ? { mode } : {}),
    ...(source ? { source } : {}),
    ...(periodStart ? { periodStart } : {}),
    ...(periodEnd ? { periodEnd } : {}),
  });
};

// Employees x days with row, day and grand totals (at most 92 days). params: startDate, endDate, employeeIds, search, department,
// country, employmentType, status, page, pageSize.
export const getAttendanceGrid = async ({ employeeIds, ...params }) => {
  return await api.get("/api/payroll/attendance/grid", {
    params: { ...params, ...(employeeIds ? { employeeIds: employeeIds.join(",") } : {}) },
  });
};

// The same grid and filters as a PDF, every matching employee (the server allows 1,000).
export const downloadAttendanceGridPdf = async ({ employeeIds, ...params }, fileName) => {
  const token = getAccessToken();
  const query = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== ""));
  if (employeeIds) query.set("employeeIds", employeeIds.join(","));
  const res = await fetch(`${API_BASE_URL}/api/payroll/attendance/grid/pdf?${query}`, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
  if (!res.ok) {
    let detail = "";
    try { detail = (await res.json())?.detail; } catch { /* not JSON */ }
    throw new Error(typeof detail === "string" && detail ? detail : `the PDF could not be created (HTTP ${res.status})`);
  }
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = fileName;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};

// Read-only: which of these employees already have attendance in the range
// and whether an Approved/Authorized/Paid run blocks changing it.
export const checkAttendanceConflicts = async (employeeIds, startDate, endDate, dates) => {
  return await api.post("/api/payroll/attendance/conflicts", {
    employeeIds,
    startDate,
    endDate,
    ...(dates ? { dates } : {}),
  });
};

// Distinct employee ids + date span of a record list, for conflict checks.
export const summariseAttendanceRecords = (records) => {
  const ids = new Set();
  let first = null;
  let last = null;
  const dates = new Set();
  for (const r of records || []) {
    if (r.employeeId != null) ids.add(Number(r.employeeId));
    if (r.date) {
      dates.add(r.date);
      if (!first || r.date < first) first = r.date;
      if (!last || r.date > last) last = r.date;
    }
  }
  return { employeeIds: [...ids], startDate: first, endDate: last, dates: [...dates].sort() };
};

// Saves attendance in batches so a large range (employees × days) never hits
// the proxy's request-size limit or timeout in a single request. Results are
// aggregated into the same { saved, skipped, skippedDetails, records } shape
// as one call. On failure the thrown error carries `savedCount` (rows the
// server already confirmed in earlier batches) so callers can report partial
// progress honestly.
export const ATTENDANCE_SAVE_BATCH_SIZE = 500;

export const saveAttendanceRecordsInBatches = async (records, { batchSize = ATTENDANCE_SAVE_BATCH_SIZE, onProgress, mode, reason, source, skipLocked } = {}) => {
  const total = records.length;
  const result = { saved: 0, skipped: 0, skippedDetails: [], records: [], overwritten: 0, skippedExisting: 0, recalculateRuns: [], lockedSkipped: [] };
  for (let i = 0; i < total; i += batchSize) {
    const batch = records.slice(i, i + batchSize);
    let res;
    try {
      res = await saveAttendanceRecords(batch, { mode, reason, source, skipLocked });
    } catch (err) {
      err.savedCount = result.saved;
      err.totalCount = total;
      throw err;
    }
    result.saved += res?.saved ?? 0;
    result.skipped += res?.skipped ?? 0;
    result.overwritten += res?.overwritten ?? 0;
    result.skippedExisting += res?.skippedExisting ?? 0;
    for (const run of res?.recalculateRuns || []) {
      if (!result.recalculateRuns.some((r) => r.runId === run.runId)) result.recalculateRuns.push(run);
    }
    if (Array.isArray(res?.skippedDetails)) result.skippedDetails.push(...res.skippedDetails);
    // One employee's locked days can span batches: add them up per employee and run.
    for (const row of res?.lockedSkipped || []) {
      const same = result.lockedSkipped.find((r) => r.employeeId === row.employeeId && r.runCode === row.runCode);
      if (same) {
        same.days += row.days;
        same.message = row.message.replace(/: \d+ days? not saved\./, `: ${same.days} day${same.days === 1 ? "" : "s"} not saved.`);
      } else result.lockedSkipped.push({ ...row });
    }
    if (Array.isArray(res?.records)) result.records.push(...res.records);
    onProgress?.(Math.min(i + batch.length, total), total);
  }
  return result;
};

// Human-readable reason for a failed attendance save — the server's own
// message when it sent one, otherwise a plain explanation of the HTTP status.
export const describeAttendanceSaveError = (err) => {
  const status = err?.status;
  if (status === 413) return "The upload is too large for the server to accept (HTTP 413). Try a smaller date range.";
  if (status === 504 || status === 502) return `The server took too long to respond (HTTP ${status}). Try a smaller date range.`;
  if (status === 403) return err?.message || "You don't have permission to save attendance (HTTP 403).";
  if (status === 0 || err?.name === "TypeError") return "Could not reach the server. Check your connection and try again.";
  return err?.message || "The server rejected the save.";
};

// Per-employee attendance coverage for a pay period — what the payroll run
// gate checks. employeeIds omitted = every Active employee.
export const getAttendanceReadiness = async (periodStart, periodEnd, employeeIds) => {
  return await api.post("/api/payroll/attendance/readiness", {
    periodStart,
    periodEnd,
    ...(employeeIds ? { employeeIds } : {}),
  });
};

// Clear attendance records from the backend (optionally scoped to a date range)
export const clearAttendanceRecords = async (startDate, endDate) => {
  const params = {};
  if (startDate) params.startDate = startDate;
  if (endDate) params.endDate = endDate;
  return await api.delete("/api/payroll/attendance", { params });
};

// Fetch saved attendance records (with compensation data)
export const getAttendanceRecords = async (params = {}) => {
  try {
    const res = await api.get("/api/payroll/attendance", { params });
    return Array.isArray(res) ? res : res?.data || res?.items || [];
  } catch {
    return [];
  }
};

// Paged attendance fetch. Hits /attendance/page, which returns an exact total
// plus a server-computed hasMore — the plain list endpoint cannot express
// either, which is why a client paging it has to keep re-fetching blindly.
export const getAttendanceRecordsPaginated = async (params = {}, limit = 100, offset = 0) => {
  try {
    const res = await api.get("/api/payroll/attendance/page", {
      params: { ...params, limit, offset },
    });
    const items = Array.isArray(res) ? res : res?.data || res?.items || [];
    return {
      items: Array.isArray(items) ? items : [],
      total: Number(res?.total ?? items?.length ?? 0) || 0,
      limit: Number(res?.limit ?? limit) || limit,
      offset: Number(res?.offset ?? offset) || 0,
      hasMore: Boolean(res?.hasMore),
      // Span of the whole filtered set, not of this page. The History tab
      // derives its working-days count from these, so dropping them made the
      // span read zero no matter what range was selected.
      firstDate: res?.firstDate ?? null,
      lastDate: res?.lastDate ?? null,
    };
  } catch {
    // A failed page must not look like "the end of the data", or the UI will
    // silently stop loading. Report it as an error and let the caller decide.
    return { items: [], total: 0, limit, offset, hasMore: false, firstDate: null, lastDate: null, error: true };
  }
};

// Per-employee attendance aggregates for a range, paged server-side. The
// Summary tab used to download every attendance row in range and count days
// in the browser; this does the counting in the database.
//
// `search` is forwarded so the server matches every employee in the
// organization, not only the ones on the page currently loaded in the browser.
// `totals` is the org-wide sum across the whole filtered set: the stat cards
// must not total just the loaded page, which under-reports as soon as there
// is a second page.
export const getAttendanceSummaryByEmployee = async (
  { startDate, endDate, search, country, limit = 100, offset = 0 } = {}
) => {
  try {
    // country: only employees whose effective country is this code (the
    // Attendance page's country filter); omitted = every employee.
    const res = await api.get("/api/payroll/attendance/summary/by-employee", {
      params: { startDate, endDate, search, country, limit, offset },
    });
    const items = Array.isArray(res) ? res : res?.data || res?.items || [];
    return {
      items: Array.isArray(items) ? items : [],
      total: Number(res?.total ?? items?.length ?? 0) || 0,
      limit: Number(res?.limit ?? limit) || limit,
      offset: Number(res?.offset ?? offset) || 0,
      hasMore: Boolean(res?.hasMore),
      totals: res?.totals ?? null,
    };
  } catch {
    return { items: [], total: 0, limit, offset, hasMore: false, totals: null, error: true };
  }
};

export const getAttendanceSummary = async () => {
  try {
    const res = await api.get("/api/payroll/attendance/summary");
    return res?.data || res || {};
  } catch {
    return {};
  }
};

// Fetch attendance history for a date range
export const getAttendanceHistory = async (startDate, endDate) => {
  try {
    const res = await api.get("/api/payroll/attendance", {
      params: { startDate, endDate },
    });
    const records = Array.isArray(res) ? res : res?.data || res?.items || [];
    return Array.isArray(records) ? records : [];
  } catch {
    return [];
  }
};

// Combines employee list with attendance + compensation data
export const getEmployeesWithAttendance = async (params = {}) => {
  try {
    const [employees, attendance] = await Promise.all([
      getEmployees(params),
      getAttendanceRecords(params),
    ]);
    const records = Array.isArray(attendance) ? attendance : [];

    const attendanceMap = {};
    const summaryMap = {};
    records.forEach((rec) => {
      const key = String(rec.employeeId || rec.id || "");
      if (!key) return;
      attendanceMap[key] = rec;
      if (!summaryMap[key]) summaryMap[key] = { present: 0, absent: 0, leave: 0, total: 0, totalHours: 0 };
      summaryMap[key].total++;
      if (rec.status === "present") summaryMap[key].present++;
      else if (rec.status === "absent") summaryMap[key].absent++;
      else if (rec.status === "leave") summaryMap[key].leave++;
      summaryMap[key].totalHours += parseFloat(rec.hours) || 0;
    });

    return (Array.isArray(employees) ? employees : []).map((emp) => {
      const key = String(emp.id || "");
      const att = attendanceMap[key] || null;
      const summary = summaryMap[key] || { present: 0, absent: 0, leave: 0, total: 0, totalHours: 0 };
      return {
        ...emp,
        attendance: att,
        attendanceStatus: att?.status || "unknown",
        attendanceSummary: summary,
        rewards: att?.rewards || 0,
        bonus: att?.bonus || 0,
        otherCompensation: att?.otherCompensation || 0,
      };
    });
  } catch {
    return [];
  }
};

export const getHolidays = async (params = {}) => {
  try {
    const res = await api.get("/api/payroll/holidays", { params });
    return Array.isArray(res) ? res : res?.data || res?.holidays || [];
  } catch {
    return [];
  }
};

export const getAttendanceSummaryForEmployees = async (employeeIds = []) => {
  try {
    const attendance = await getAttendanceRecords();
    const records = Array.isArray(attendance) ? attendance : [];
    const total = records.length || employeeIds.length;
    const present = records.filter((r) => r.status === "present").length;
    const absent = records.filter((r) => r.status === "absent").length;
    const leave = records.filter((r) => r.status === "leave").length;
    return { total, present, absent, leave, records };
  } catch {
    return { total: 0, present: 0, absent: 0, leave: 0, records: [] };
  }
};

// ──────────────────────────────────────────────
// Reports
// ──────────────────────────────────────────────

export const getPayrollReports = async (params = {}) => {
  try {
    const res = await api.get("/api/payroll/reports", { params });
    return Array.isArray(res) ? res : res?.data || res?.items || [];
  } catch {
    return [];
  }
};

// Leave Allocations (Paid / Unpaid)
export const saveLeaveRecords = async (records) => {
  return await api.post("/api/payroll/leaves/bulk", { records });
};

export const getLeaveRecords = async (params = {}) => {
  try {
    const res = await api.get("/api/payroll/leaves", { params });
    return Array.isArray(res) ? res : res?.data || res?.items || [];
  } catch {
    return [];
  }
};

export const resetLeaveAllocations = async () => {
  return await api.delete("/api/payroll/leaves/reset");
};

// ── Leave Requests (payroll's own leave request system) ──

export const getPayrollLeaveRequests = async (params = {}) => {
  try {
    const res = await api.get("/api/payroll/leave-requests", { params });
    return Array.isArray(res) ? res : res?.data || res?.items || [];
  } catch {
    return [];
  }
};

export const createPayrollLeaveRequest = async (payload) => {
  return await api.post("/api/payroll/leave-requests", payload);
};

export const reviewPayrollLeaveRequest = async (requestId, status) => {
  return await api.put(`/api/payroll/leave-requests/${requestId}/review`, { status });
};

export const downloadReport = async (id, format = "pdf") => {
  const token = getAccessToken();
  const res = await fetch(`${API_BASE_URL}/api/payroll/reports/${id}/download?format=${format}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) throw new Error("Failed to download report");
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `report-${id}.${format === "pdf" ? "pdf" : "csv"}`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 100);
};

// ── Payroll Policy Management ────────────────────────────
// Add this block to src/service/payrollService.js (append near the other
// section blocks — do not replace anything, this is purely additive).
// Uses the same `api` wrapper and try/throw convention as
// updateCompanyDetails() etc. elsewhere in this file.

export const getActivePolicy = async () => {
  return await api.get("/api/payroll/policy/active");
};

export const updatePolicy = async (policyId, payload) => {
  return await api.put(`/api/payroll/policy/${policyId}`, payload);
};

export const enablePolicyIntegration = async (policyId, category, providerKey) => {
  return await api.post(
    `/api/payroll/policy/${policyId}/integrations/${category}/${providerKey}/enable`,
    {}
  );
};

export const disablePolicyIntegration = async (policyId, category, providerKey) => {
  return await api.post(
    `/api/payroll/policy/${policyId}/integrations/${category}/${providerKey}/disable`,
    {}
  );
};

// Internal provider keys -> what Payroll Policy Management shows the user.
// Never render category/provider_key strings directly in the UI — always
// go through these maps, per the spec's "do not expose internal
// implementation names" requirement.
export const CALCULATION_MODE_LABELS = {
  simple: "Simple Payroll",
  standard: "Standard Payroll",
};

// Mirrors backend/app/modules/payroll/engine/standard.py's per-country
// employee-side contribution fields (_calc_india/_calc_us/_calc_uk/
// _calc_australia/_calc_germany/_calc_canada). Two field names per entry
// because the same logical amount comes back under different keys
// depending on the endpoint: `previewField` on the payroll-run preview
// response (monthlyPf, monthlySocialSecurity, …) and `payslipField` on a
// persisted PayslipItemResponse (pf, socialSecurity, …). Single source of
// truth for both, instead of assuming India's PF/ESI/PT for every country.
const CONTRIBUTION_COLUMNS_BY_COUNTRY = {
  IN: [
    { id: "pf", label: "PF", previewField: "monthlyPf", payslipField: "pf" },
    { id: "esi", label: "ESI", previewField: "monthlyEsi", payslipField: "esi" },
    { id: "pt", label: "PT", previewField: "monthlyPt", payslipField: "professionalTax" },
  ],
  US: [
    { id: "ss", label: "Social Security", previewField: "monthlySocialSecurity", payslipField: "socialSecurity" },
    { id: "medicare", label: "Medicare", previewField: "monthlyMedicare", payslipField: "medicare" },
  ],
  UK: [
    { id: "ni", label: "National Insurance", previewField: "monthlyNi", payslipField: "niEmployee" },
    // Was silently missing — an employee Workplace Pension % now genuinely
    // deducts money (see uk.py's employee_pension), but with no column
    // here it only showed up as an unexplained drop in Net Pay on the
    // "what you approve is exactly what gets persisted" review screen.
    { id: "workplace-pension", label: "Workplace Pension", previewField: "monthlyEmployeePension", payslipField: "employeePension" },
    // Same "silently missing" gap as Workplace Pension above — Student/
    // Postgraduate Loan genuinely reduces Net Pay but had no column here.
    { id: "student-loan", label: "Student Loan Deduction", previewField: "monthlyStudyLoanDeduction", payslipField: "studyLoanDeduction" },
    // Same gap, found 2026-09-09 gap-closure Phase 3 — a concurrent
    // Postgraduate Loan also reduces Net Pay and had no column here.
    { id: "postgrad-loan", label: "Postgraduate Loan Deduction", previewField: "monthlyPostgradLoanDeduction", payslipField: "postgradLoanDeduction" },
  ],
  AU: [
    // Medicare Levy proper is inside PAYG withholding (Schedules 1/5/6), so this separate column is the SURCHARGE only.
    { id: "medicare-levy", label: "Medicare Levy Surcharge", previewField: "monthlyMedicare", payslipField: "medicare" },
    // BUG 5: STSL (Schedule 8) and child support / garnishee reduce Net Pay but had no column, so they were lumped into
    // "Other deductions" (or invisible).
    { id: "stsl", label: "STSL", previewField: "monthlyStudyLoanDeduction", payslipField: "studyLoanDeduction" },
    { id: "au-statutory", label: "Child Support / Garnishee", previewField: "monthlyAuStatutoryDeductions", payslipField: "auStatutoryDeductionsTotal" },
  ],
  DE: [
    // Bug 21: the payslip's names. A row whose preview carries the four branches (deductionLines covering these two
    // fields) shows those columns instead - see reviewDeductions.js.
    { id: "pension", label: "Pension insurance (RV)", previewField: "monthlyPf", payslipField: "pf" },
    { id: "social", label: "Social Insurance (Health / Unemployment / Care)", previewField: "monthlyEsi", payslipField: "esi" },
  ],
  CA: [
    { id: "cpp", label: "CPP", previewField: "monthlySocialSecurity", payslipField: "socialSecurity" },
    { id: "ei", label: "EI", previewField: "monthlyEsi", payslipField: "esi" },
  ],
};

export function getContributionColumns(country) {
  // Deliberately NOT normalizeCountryCode() here — that helper maps
  // "uk" -> "GB" for currency/country-name purposes, but this map's own
  // key is "UK" (matching jurisdiction_country's stored value and
  // getPayrollLabels' identical plain-uppercase approach below). Running
  // "UK" through normalizeCountryCode silently returned "GB", missed
  // every key in CONTRIBUTION_COLUMNS_BY_COUNTRY, and dropped the
  // National Insurance column entirely for every UK org.
  const code = (country || "IN").toUpperCase();
  return CONTRIBUTION_COLUMNS_BY_COUNTRY[code] || [];
}

export const INTEGRATION_LABELS = {
  // attendance
  zoiko_time: "Zoiko Time",
  manual_attendance: "Manual Attendance",
  csv_import: "CSV Import",
  biometric: "Biometric",
  // banking
  manual_transfer: "Manual Bank Transfer",
  excel_export: "Excel Bank Export",
  csv_export: "CSV Bank Export",
  bank_api: "Bank API",
  // notifications
  email: "Email",
  sms: "SMS",
  whatsapp: "WhatsApp",
  slack: "Slack",
  teams: "Microsoft Teams",
};

export const EMPLOYEE_CATEGORY_LABELS = {
  full_time: "Full Time",
  part_time: "Part Time",
  intern: "Intern",
  contract: "Contract",
};

// ── Payroll Mail (SMTP send identity) ───────────────────────────────────

export const getEmailSettings = async () => {
  return await api.get("/api/payroll/mail/settings");
};

export const updateEmailSettings = async (payload) => {
  return await api.put("/api/payroll/mail/settings", payload);
};

// ── Send Template (custom fields, form templates, sending, review) ──────

export const getCustomFields = async () => {
  return await api.get("/api/payroll/employee-forms/custom-fields");
};

export const createCustomField = async (payload) => {
  return await api.post("/api/payroll/employee-forms/custom-fields", payload);
};

export const deleteCustomField = async (id) => {
  return await api.delete(`/api/payroll/employee-forms/custom-fields/${id}`);
};

export const getUpdateForms = async () => {
  return await api.get("/api/payroll/employee-forms/templates");
};

export const createUpdateForm = async (payload) => {
  return await api.post("/api/payroll/employee-forms/templates", payload);
};

export const sendUpdateForm = async (formId, employeeIds) => {
  return await api.post(`/api/payroll/employee-forms/templates/${formId}/send`, { employeeIds });
};

export const getFormSubmissions = async (status) => {
  return await api.get("/api/payroll/employee-forms/submissions", { params: status ? { status } : undefined });
};

export const approveFormSubmission = async (id, notes) => {
  return await api.post(`/api/payroll/employee-forms/submissions/${id}/approve`, { notes });
};

export const rejectFormSubmission = async (id, notes) => {
  return await api.post(`/api/payroll/employee-forms/submissions/${id}/reject`, { notes });
};

// Public, unauthenticated — reached via the emailed link, no token attached.
export const getPublicForm = async (token) => {
  return await api.get(`/api/payroll/public/employee-forms/${token}`, { auth: false });
};

export const submitPublicForm = async (token, values) => {
  return await api.post(`/api/payroll/public/employee-forms/${token}/submit`, { values }, { auth: false });
};

// ── Report Generation (template-driven) ──────────────────────────────
// Organization-side consumption of Super Admin-published Report Templates
// — the org only ever selects a jurisdiction/year/period/run/report and
// generates; it never authors template structure (that's superAdminService.js).

// Mirrors backend PAYROLL_STATUS_ORDER (models.py). The frontend's ONE copy:
// the payroll-run workflow UI (PayRollRuns/runWorkflow.js) imports it, and
// scripts/run-workflow-validation.mjs fails if it drifts from the backend.
export const PAYROLL_STATUS_ORDER = ["Draft", "Review", "Approved", "Authorized", "Paid", "Closed"];

export const isRunFinalized = (run) => PAYROLL_STATUS_ORDER.indexOf(run?.status) >= PAYROLL_STATUS_ORDER.indexOf("Approved");

export const getAvailableReports = async (params = {}) => {
  // { reportingYear } -> [{ reportType, name, country }] — real, backend-owned
  // list of reports with a Published/Active template for each of this org's
  // payroll countries for the year.
  try {
    const res = await api.get("/api/payroll/report-templates/available", { params });
    return Array.isArray(res) ? res : res?.data || res?.items || [];
  } catch {
    return [];
  }
};

export const getApplicableReportTemplate = async (params = {}) => {
  // { reportingYear, reportType, payrollRunId?, country? } — returns { template, validation }.
  // country picks which of the org's payroll countries the report is for
  // (backend defaults to the org's default country when omitted).
  // validation is only populated when payrollRunId is passed.
  return await api.get("/api/payroll/report-templates/applicable", { params });
};

// Per payroll country: every Published/Active statutory form Super Admin
// configured (payroll_report_templates), with reporting years, generator and
// Active filing-calendar due dates. Drives /payroll/reports' country tabs.
// -> { defaultCountry, countries: [{ country, forms: [{ reportType, name, templateKey,
//      description, regulatoryAuthority, documentScope, generator, years: [{ reportingYear,
//      templateId, version, status, state }], filingCalendar: [{ reportingYear, periodKey,
//      periodLabel, dueDate, paymentDueDate }] }] }] }
export const getReportCatalog = async () => {
  const res = await api.get("/api/payroll/report-templates/catalog");
  return { defaultCountry: res?.defaultCountry || null, countries: Array.isArray(res?.countries) ? res.countries : [] };
};

// Australia SuperStream contribution message for one finalized run.
export const generateAuSuperstream = async ({ reportTemplateId, payrollRunId }) => {
  return await api.post("/api/payroll/au/reports/superstream", {
    report_template_id: reportTemplateId,
    payroll_run_id: payrollRunId,
  });
};

// Australia STP Pay Event (year-to-date figures per payee) for one finalized run.
export const generateAuStp = async ({ reportTemplateId, payrollRunId }) => {
  return await api.post("/api/payroll/au/reports/stp", {
    report_template_id: reportTemplateId,
    payroll_run_id: payrollRunId,
  });
};

// Australia reports P2: BAS PAYG withholding (W1 / W2) for a month or quarter of a financial year.
export const generateAuBas = async ({ reportTemplateId, financialYear, cycle, period }) => {
  return await api.post("/api/payroll/au/reports/bas", {
    report_template_id: reportTemplateId,
    financial_year: financialYear,
    cycle,
    period,
  });
};

// Australia reports P3: Payday Super liability and SG charge exceptions for a month or quarter.
const auFinancialPeriod = (path) => async ({ reportTemplateId, financialYear, cycle, period }) =>
  await api.post(path, { report_template_id: reportTemplateId, financial_year: financialYear, cycle, period });
export const generateAuPaydaySuper = auFinancialPeriod("/api/payroll/au/reports/payday-super");
export const generateAuSgExceptions = auFinancialPeriod("/api/payroll/au/reports/sg-exceptions");

// Australia reports P4/P5: STP Update Event and Finalisation per financial year; income statement and TFN declaration
// per employee.
export const generateAuStpUpdate = async ({ reportTemplateId, financialYear, asAt }) =>
  await api.post("/api/payroll/au/reports/stp-update", { report_template_id: reportTemplateId, financial_year: financialYear, as_at: asAt || null });
export const generateAuStpFinalisation = async ({ reportTemplateId, financialYear }) =>
  await api.post("/api/payroll/au/reports/stp-finalisation", { report_template_id: reportTemplateId, financial_year: financialYear });
export const generateAuIncomeStatement = async ({ reportTemplateId, employeeId, taxYear }) =>
  await api.post("/api/payroll/au/reports/income-statement", { report_template_id: reportTemplateId, employee_id: employeeId, financial_year: taxYear });
export const generateAuTfnDeclaration = async ({ reportTemplateId, employeeId }) =>
  await api.post("/api/payroll/au/reports/tfn-declaration", { report_template_id: reportTemplateId, employee_id: employeeId });

export const generateReport = async (payload) => {
  // { reportTemplateId, payrollRunId, reportingPeriod? }
  return await api.post("/api/payroll/generated-reports", payload);
};

export const getGeneratedReports = async (params = {}) => {
  try {
    const res = await api.get("/api/payroll/generated-reports", { params });
    return Array.isArray(res) ? res : res?.data || res?.items || [];
  } catch {
    return [];
  }
};

export const getGeneratedReport = async (id) => {
  return await api.get(`/api/payroll/generated-reports/${id}`);
};

export const voidGeneratedReport = async (id, reason) => {
  return await api.post(`/api/payroll/generated-reports/${id}/void`, { reason });
};

// This org's upcoming Active statutory filing due dates — never
// hardcoded/guessed client-side, always whatever Super Admin has
// published for this org's jurisdiction.
export const getUpcomingFilingDates = async (limit = 10) => {
  try {
    const res = await api.get("/api/payroll/report-templates/filing-calendar", { params: { limit } });
    return Array.isArray(res) ? res : res?.data || res?.items || [];
  } catch {
    return [];
  }
};

// Single-employee certificate download (Form 130/P60-style PER_EMPLOYEE
// reports only) — same manual-fetch-blob-download pattern as downloadReport.
export const downloadReportCertificate = async (generatedReportId, employeeId, employeeName) => {
  const token = getAccessToken();
  const res = await fetch(
    `${API_BASE_URL}/api/payroll/generated-reports/${generatedReportId}/certificate/${employeeId}`,
    { headers: token ? { Authorization: `Bearer ${token}` } : {} },
  );
  if (!res.ok) throw new Error("Failed to download certificate");
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `certificate-${(employeeName || employeeId).toString().replace(/\s+/g, "_")}.pdf`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 100);
};

// All employees' certificates for a PER_EMPLOYEE generated report, as one ZIP.
// India Forms 122 / 123 / 124 / 130 / 138 as a form-style PDF, built by the
// backend from the stored report (the employee's full PAN is on this PDF only).
// UK P45 / P60 / P11D / P32 and Canada T4 / T4 Summary / RL-1 / ROE / PD7A use the same download through their own
// route (the full NI number / SIN is on this PDF only).
export const downloadIndiaFormPdf = async (generatedReportId, filename, region = "india") => {
  const token = getAccessToken();
  const res = await fetch(
    `${API_BASE_URL}/api/payroll/${region}/generated-reports/${generatedReportId}/form-pdf`,
    { headers: token ? { Authorization: `Bearer ${token}` } : {} },
  );
  if (!res.ok) {
    let message = "Failed to download the form PDF";
    try { message = (await res.json())?.detail || message; } catch { /* not JSON */ }
    throw new Error(message);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename || `${region}-form-${generatedReportId}.pdf`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 100);
};

export const downloadReportCertificatesZip = async (generatedReportId) => {
  const token = getAccessToken();
  const res = await fetch(
    `${API_BASE_URL}/api/payroll/generated-reports/${generatedReportId}/certificates.zip`,
    { headers: token ? { Authorization: `Bearer ${token}` } : {} },
  );
  if (!res.ok) throw new Error("Failed to download certificates");
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `certificates-${generatedReportId}.zip`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 100);
};

// ── India: Gratuity (ZP-TAX-IN-2026-27-001 §11, gap-closure Phase D) ─────
// calculate_india_employee_gratuity has always existed on the backend but
// had NO frontend anywhere — this is that missing call.
export const calculateIndiaGratuity = async (payload) => {
  return await api.post("/api/payroll/india/gratuity/calculate", {
    employee_id: payload.employeeId,
    eligibility_event: payload.eligibilityEvent,
    is_fixed_term: payload.isFixedTerm || false,
    date_of_leaving: payload.dateOfLeaving || null,
    last_drawn_monthly_wage: payload.lastDrawnMonthlyWage || null,
  });
};

// ── India: Form 122 salary TDS declaration (§6.2, gap-closure Phase E) ───
export const listIndiaSalaryTdsDeclarations = async (employeeId, taxYear) => {
  const params = new URLSearchParams();
  if (employeeId) params.set("employeeId", employeeId);
  if (taxYear) params.set("taxYear", taxYear);
  const query = params.toString() ? `?${params.toString()}` : "";
  return await api.get(`/api/payroll/india/salary-tds-declarations${query}`);
};

// Optional particulars for Forms 122 / 123 / 124 (snake_case keys). Blank
// entries are left out, so an older record simply has no value for them.
const indiaFormDetails = (details) => Object.fromEntries(
  Object.entries(details || {}).filter(([, v]) => v !== "" && v !== null && v !== undefined && v !== false),
);

export const createIndiaSalaryTdsDeclaration = async (payload) => {
  return await api.post("/api/payroll/india/salary-tds-declarations", {
    employee_id: payload.employeeId,
    tax_year: payload.taxYear,
    prior_employer_salary: payload.priorEmployerSalary || 0,
    prior_employer_tds_deducted: payload.priorEmployerTdsDeducted || 0,
    other_income: payload.otherIncome || 0,
    house_property_loss: payload.housePropertyLoss || 0,
    ...indiaFormDetails(payload.details),
  });
};

export const submitIndiaSalaryTdsDeclaration = async (id) => {
  return await api.put(`/api/payroll/india/salary-tds-declarations/${id}/submit`);
};

export const approveIndiaSalaryTdsDeclaration = async (id) => {
  return await api.put(`/api/payroll/india/salary-tds-declarations/${id}/approve`);
};

// ── India: Form 124 salary TDS claims (§6.2, gap-closure Phase E) ────────
export const listIndiaSalaryTdsClaims = async (employeeId, taxYear) => {
  const params = new URLSearchParams();
  if (employeeId) params.set("employeeId", employeeId);
  if (taxYear) params.set("taxYear", taxYear);
  const query = params.toString() ? `?${params.toString()}` : "";
  return await api.get(`/api/payroll/india/salary-tds-claims${query}`);
};

export const createIndiaSalaryTdsClaim = async (payload) => {
  return await api.post("/api/payroll/india/salary-tds-claims", {
    employee_id: payload.employeeId,
    tax_year: payload.taxYear,
    claim_type: payload.claimType,
    claimed_amount: payload.claimedAmount,
    evidence_reference: payload.evidenceReference || null,
    ...indiaFormDetails(payload.details),
  });
};

export const submitIndiaSalaryTdsClaim = async (id) => {
  return await api.put(`/api/payroll/india/salary-tds-claims/${id}/submit`);
};

// approvedAmount: what the reviewer accepted from the evidence; omitted = the whole claimed amount.
export const approveIndiaSalaryTdsClaim = async (id, approvedAmount) => {
  const body = approvedAmount === undefined || approvedAmount === null || approvedAmount === ""
    ? {} : { approved_amount: approvedAmount };
  return await api.put(`/api/payroll/india/salary-tds-claims/${id}/approve`, body);
};

export const rejectIndiaSalaryTdsClaim = async (id, reason) => {
  return await api.put(`/api/payroll/india/salary-tds-claims/${id}/reject`, { reason });
};

// ── India: Form 123 employee benefit valuation (§6.2/§7, gap-closure ─────
// Phase E) — Zoiko does NOT compute perquisite valuation formulas (the
// statutory pack gives none); the org enters its own already-determined
// taxable value here.
export const listIndiaEmployeeBenefitValuations = async (employeeId, taxYear) => {
  const params = new URLSearchParams();
  if (employeeId) params.set("employeeId", employeeId);
  if (taxYear) params.set("taxYear", taxYear);
  const query = params.toString() ? `?${params.toString()}` : "";
  return await api.get(`/api/payroll/india/employee-benefit-valuations${query}`);
};

export const createIndiaEmployeeBenefitValuation = async (payload) => {
  return await api.post("/api/payroll/india/employee-benefit-valuations", {
    employee_id: payload.employeeId,
    tax_year: payload.taxYear,
    benefit_type: payload.benefitType,
    taxable_value: payload.taxableValue,
    description: payload.description || null,
    exempt_value: payload.exemptValue === "" || payload.exemptValue == null ? null : payload.exemptValue,
    valuation_date: payload.valuationDate || null,
    ...indiaFormDetails(payload.details),
  });
};

export const issueIndiaEmployeeBenefitValuation = async (id) => {
  return await api.put(`/api/payroll/india/employee-benefit-valuations/${id}/issue`);
};

// ── India: Forms 122 / 124 / 123 import from a sheet (2026-12-21) ────────
// payload: { declarations, claims, benefits } rows from indiaStatutoryImport.js. dryRun = check only, nothing saved.
export const importIndiaStatutoryRecords = async (payload, dryRun = true) => {
  return await api.post("/api/payroll/india/statutory-records/import", payload, { params: { dry_run: dryRun } });
};

// India employees (ID, name, joining date, regime, PAN on file yes/no) and their 122 / 124 / 123 records for a tax year.
export const getIndiaStatutoryRecordsOverview = async (taxYear) => {
  return await api.get("/api/payroll/india/statutory-records/overview", { params: { taxYear } });
};

// "Save and approve": submit + approve the imported 122 / 124 records and issue the 123 ones, by id.
export const approveIndiaStatutoryRecords = async ({ declarationIds = [], claimIds = [], benefitIds = [] }) => {
  return await api.post("/api/payroll/india/statutory-records/approve", {
    declaration_ids: declarationIds, claim_ids: claimIds, benefit_ids: benefitIds,
  });
};

// ── India: Form 130/138/123 generation (gap-closure Phase E) — these are
// NOT run-scoped like the generic generateReport() above, so they use
// their own dedicated endpoints, same as UK's P45/P60/EPS.
// Form 130 is one certificate per employee and tax year ("2026-27").
export const generateIndiaForm130 = async (payload) => {
  return await api.post("/api/payroll/india/reports/form130", {
    report_template_id: payload.reportTemplateId,
    employee_id: payload.employeeId,
    tax_year: payload.taxYear || null,
    as_of_date: payload.asOfDate || null,
  });
};

// ── India: salary TDS deposit ledger (rule 218) — deducted, deposited and
// outstanding per month; challans are recorded or reversed, never edited.
export const getIndiaTdsLedger = async (taxYear) => {
  return await api.get(`/api/payroll/india/tds-ledger?taxYear=${encodeURIComponent(taxYear)}`);
};

export const buildIndiaTdsLiability = async (year, month) => {
  return await api.post("/api/payroll/india/tds-ledger/build", { year, month });
};

export const recordIndiaTdsChallan = async (liabilityId, payload) => {
  return await api.post(`/api/payroll/india/tds-ledger/${liabilityId}/challans`, {
    bsr_code: payload.bsrCode,
    challan_serial: payload.challanSerial,
    deposit_date: payload.depositDate,
    tax_amount: payload.taxAmount,
    surcharge: payload.surcharge || 0,
    cess: payload.cess || 0,
    interest: payload.interest || 0,
    fee: payload.fee || 0,
  });
};

export const reverseIndiaTdsChallan = async (challanId, reason) => {
  return await api.post(`/api/payroll/india/tds-ledger/challans/${challanId}/reverse`, { reason });
};

export const generateIndiaForm138 = async (payload) => {
  return await api.post("/api/payroll/india/reports/form138", {
    report_template_id: payload.reportTemplateId,
    reporting_year: payload.reportingYear,
    period_key: payload.periodKey,
  });
};

// ── India: Form 138 filing record — the receipt / token number the employer
// received for each quarter's statement. Recorded or reversed, never edited.
export const listIndiaForm138Filings = async (taxYear) => {
  return await api.get(`/api/payroll/india/form138-filings?taxYear=${encodeURIComponent(taxYear)}`);
};

export const recordIndiaForm138Filing = async (payload) => {
  return await api.post("/api/payroll/india/form138-filings", {
    tax_year: payload.taxYear,
    quarter: payload.quarter,
    statement_type: payload.statementType || "REGULAR",
    receipt_no: payload.receiptNo,
    filing_date: payload.filingDate,
  });
};

export const reverseIndiaForm138Filing = async (filingId, reason) => {
  return await api.post(`/api/payroll/india/form138-filings/${filingId}/reverse`, { reason });
};

// UK / Canada statutory records (previous employment, P11D benefit, ROE details,
// CRA remittance payment) — recorded only, reversed rather than edited.
export const listStatutoryRecords = async ({ recordType, periodKey, employeeId } = {}) => {
  const params = new URLSearchParams({ recordType });
  if (periodKey) params.set("periodKey", periodKey);
  if (employeeId) params.set("employeeId", String(employeeId));
  return await api.get(`/api/payroll/statutory-records?${params.toString()}`);
};

export const recordStatutoryRecord = async ({ recordType, periodKey, employeeId, data }) => {
  return await api.post("/api/payroll/statutory-records", {
    record_type: recordType,
    period_key: periodKey,
    ...(employeeId ? { employee_id: Number(employeeId) } : {}),
    data: data || {},
  });
};

export const reverseStatutoryRecord = async (recordId, reason) => {
  return await api.post(`/api/payroll/statutory-records/${recordId}/reverse`, { reason });
};

export const generateIndiaForm123 = async (payload) => {
  return await api.post("/api/payroll/india/reports/form123", {
    report_template_id: payload.reportTemplateId,
    employee_id: payload.employeeId,
    tax_year: payload.taxYear,
  });
};

// Caribbean reports 2 P4 (2026-12-28): Jamaica SO1, SO2, NHT, HEART, NIS history and C7.
const jmMonth = (path) => async (payload) =>
  await api.post(`/api/payroll/jamaica/reports/${path}`, {
    report_template_id: payload.reportTemplateId, year: payload.year, month: payload.month,
  });
const jmYear = (path) => async (payload) =>
  await api.post(`/api/payroll/jamaica/reports/${path}`, { report_template_id: payload.reportTemplateId, year: payload.year });
export const generateJmS01 = jmMonth("s01");
export const generateJmNht = jmMonth("nht");
export const generateJmHeart = jmMonth("heart");
export const generateJmS02 = jmYear("s02");
export const generateJmNisHistory = jmYear("nis-history");
export const generateJmC7 = async ({ reportTemplateId, employeeId, taxYear }) =>
  await api.post("/api/payroll/jamaica/reports/c7", {
    report_template_id: reportTemplateId, employee_id: employeeId, financial_year: taxYear,
  });
// Caribbean reports 2 P5 (2026-12-28): Guyana Form 5 and the NIS F200F2 / F200F6 / F200F3, one month each.
const gyMonth = (path) => async ({ reportTemplateId, year, month }) =>
  await api.post(`/api/payroll/guyana/reports/${path}`, { report_template_id: reportTemplateId, year, month });
export const generateGyForm5 = gyMonth("form5");
export const generateGyNisSchedule = gyMonth("nis-schedule");
export const generateGyNisF200f6 = gyMonth("nis-f200f6");
export const generateGyNisF200f3 = gyMonth("nis-f200f3");
export const generateGyForm2 = async (payload) => {
  return await api.post("/api/payroll/guyana/reports/form2", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
  });
};

export const generatePr499r1a = async (payload) =>
  await api.post("/api/payroll/pr/reports/499r1a", {
    report_template_id: payload.reportTemplateId, year: payload.year, month: payload.month,
  });
export const generatePr499r1b = async (payload) => {
  return await api.post("/api/payroll/pr/reports/499r1b", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    quarter: payload.quarter,
  });
};

export const generatePr941 = async (payload) => {
  return await api.post("/api/payroll/pr/reports/941", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    quarter: payload.quarter,
  });
};

export const generatePrDtrhQuarterly = async (payload) => {
  return await api.post("/api/payroll/pr/reports/dtrh-quarterly", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    quarter: payload.quarter,
  });
};

export const generatePr940 = async (payload) => {
  return await api.post("/api/payroll/pr/reports/940", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
  });
};

export const generatePr499r3 = async (payload) => {
  return await api.post("/api/payroll/pr/reports/499r3", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
  });
};

export const generatePrW3pr = async (payload) => {
  return await api.post("/api/payroll/pr/reports/w3pr", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
  });
};

export const generatePrW2pr = async (payload) => {
  return await api.post("/api/payroll/pr/reports/w2pr", {
    report_template_id: payload.reportTemplateId,
    employee_id: payload.employeeId,
    tax_year: payload.taxYear,
  });
};

export const generatePrWithholdingCertificate = async (payload) => {
  return await api.post("/api/payroll/pr/reports/withholding-certificate", {
    report_template_id: payload.reportTemplateId,
    employee_id: payload.employeeId,
  });
};

export const generateBsC10 = async (payload) => {
  return await api.post("/api/payroll/bahamas/reports/c10", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

// Caribbean reports P5 (2026-12-27): Cayman Islands pension and health reports, one per month.
export const generateKyPensionSubmission = async (payload) =>
  await api.post("/api/payroll/ky/reports/pension-submission", {
    report_template_id: payload.reportTemplateId, year: payload.year, month: payload.month,
  });
export const generateKyPensionEvents = async (payload) =>
  await api.post("/api/payroll/ky/reports/pension-events", {
    report_template_id: payload.reportTemplateId, year: payload.year, month: payload.month,
  });
export const generateKyPensionRecon = async (payload) =>
  await api.post("/api/payroll/ky/reports/pension-recon", {
    report_template_id: payload.reportTemplateId, year: payload.year, month: payload.month,
  });
export const generateKyHealthRegister = async (payload) =>
  await api.post("/api/payroll/ky/reports/health-register", {
    report_template_id: payload.reportTemplateId, year: payload.year, month: payload.month,
  });
export const generateKyHealthPremium = async (payload) =>
  await api.post("/api/payroll/ky/reports/health-premium", {
    report_template_id: payload.reportTemplateId, year: payload.year, month: payload.month,
  });

// Caribbean reports P4 (2026-12-27): NIB payment and arrears per month; annual NIB statement per employee and year.
export const generateBsNibArrears = async (payload) => {
  return await api.post("/api/payroll/bahamas/reports/nib-arrears", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

// Bahamas (2026-12-30): payroll wage register and final pay report per month.
export const generateBsWageRegister = async ({ reportTemplateId, year, month }) =>
  await api.post("/api/payroll/bahamas/reports/wage-register", {
    report_template_id: reportTemplateId, year, month,
  });

export const generateTtTd4 = async ({ reportTemplateId, employeeId, taxYear }) =>
  await api.post("/api/payroll/tt/reports/td4", {
    report_template_id: reportTemplateId, employee_id: employeeId, financial_year: taxYear,
  });
export const generateBsNibAnnualStatement = async ({ reportTemplateId, employeeId, taxYear }) =>
  await api.post("/api/payroll/bahamas/reports/nib-annual-statement", {
    report_template_id: reportTemplateId, employee_id: employeeId, financial_year: taxYear,
  });

export const generateBsNibPaymentEvidence = async (payload) => {
  return await api.post("/api/payroll/bahamas/reports/nib-payment-evidence", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

// Dominican Republic monthly forms (Bugs 15/16): one employer-wide document per calendar month.
export const generateDoIr3 = async (payload) => {
  return await api.post("/api/payroll/do/reports/ir3", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

export const generateDoIr4 = async (payload) => {
  return await api.post("/api/payroll/do/reports/ir4", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

export const generateDoTssSuir = async (payload) => {
  return await api.post("/api/payroll/do/reports/tss-suir", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

export const generateDoTssPayment = async (payload) => {
  return await api.post("/api/payroll/do/reports/tss-payment", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

export const generateDoTssNovelties = async (payload) => {
  return await api.post("/api/payroll/do/reports/tss-novelties", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

// Caribbean reports P2 (2026-12-27): IR-17 per month, IR-13 annual declaration per calendar year.
export const generateDoIr17 = async (payload) => {
  return await api.post("/api/payroll/do/reports/ir17", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

export const generateDoIr13Annual = async (payload) => {
  return await api.post("/api/payroll/do/reports/ir13-annual", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
  });
};

export const generateDoInfotep = async (payload) => {
  return await api.post("/api/payroll/do/reports/infotep", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

// Trinidad and Tobago (Bugs 17/18): monthly return, NIBTT data and NIS remittance per month; annual return per year.
export const generateTtMonthlyReturn = async (payload) => {
  return await api.post("/api/payroll/tt/reports/monthly-return", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

export const generateTtNibttData = async (payload) => {
  return await api.post("/api/payroll/tt/reports/nibtt-data", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

export const generateTtNisRemittance = async (payload) => {
  return await api.post("/api/payroll/tt/reports/nis-remittance", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

export const generateTtPayeAnnualReturn = async (payload) => {
  return await api.post("/api/payroll/tt/reports/paye-annual-return", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
  });
};

// United Kingdom (Bugs 19/20): P45 / P60 per employee, EPS and the PAYE / NIC payment per tax month, statutory pay
// records per tax year.
export const generateUkEmployeeReport = async (payload) => {
  return await api.post("/api/payroll/uk/reports/employee", {
    report_template_id: payload.reportTemplateId,
    employee_id: payload.employeeId,
    as_of_date: payload.asOfDate,
  });
};

export const generateUkEps = async (payload) => {
  return await api.post("/api/payroll/uk/reports/eps", {
    report_template_id: payload.reportTemplateId,
    tax_year: payload.taxYear,
    period_key: payload.periodKey,
    employer_has_claimed_allowance: Boolean(payload.employerHasClaimedAllowance),
    no_employees_paid: Boolean(payload.noEmployeesPaid),
    final_submission: Boolean(payload.finalSubmission),
    ...(payload.totalStatutoryPayRecovered !== "" && payload.totalStatutoryPayRecovered != null
      ? { total_statutory_pay_recovered: payload.totalStatutoryPayRecovered } : {}),
    ...(payload.cisDeductionsSuffered !== "" && payload.cisDeductionsSuffered != null
      ? { cis_deductions_suffered: payload.cisDeductionsSuffered } : {}),
  });
};

export const generateUkPayePayment = async (payload) => {
  return await api.post("/api/payroll/uk/reports/paye-payment", {
    report_template_id: payload.reportTemplateId,
    tax_year: payload.taxYear,
    tax_month: payload.taxMonth,
  });
};

export const generateUkStatutoryPayRecords = async (payload) => {
  return await api.post("/api/payroll/uk/reports/statutory-pay-records", {
    report_template_id: payload.reportTemplateId,
    tax_year: payload.taxYear,
  });
};

// UK / Canada reports Phase 4: P32 and P11D / P11D(b) per tax year, the Canada T4 Summary per calendar year.
export const generateUkP32 = async (payload) => {
  return await api.post("/api/payroll/uk/reports/p32", {
    report_template_id: payload.reportTemplateId,
    tax_year: payload.taxYear,
  });
};

export const generateUkP11d = async (payload) => {
  return await api.post("/api/payroll/uk/reports/p11d", {
    report_template_id: payload.reportTemplateId,
    tax_year: payload.taxYear,
  });
};

export const generateCaT4Summary = async (payload) => {
  return await api.post("/api/payroll/canada/reports/t4-summary", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
  });
};

// Canada specimen pack (2026-12-22): Revenu Québec return per month; RL-1 Summary, CPP / EI reconciliation, T4A and
// T4A Summary per calendar year.
const caYearReport = (path) => async (payload) => await api.post(`/api/payroll/canada/reports/${path}`, {
  report_template_id: payload.reportTemplateId,
  year: payload.year,
});
export const generateCaRqReturn = async (payload) => {
  return await api.post("/api/payroll/canada/reports/rq-return", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};
export const generateCaRl1Summary = caYearReport("rl1-summary");
export const generateCaCppEiReconciliation = caYearReport("cpp-ei-reconciliation");
export const generateCaT4a = caYearReport("t4a");
export const generateCaT4aSummary = caYearReport("t4a-summary");

// France (Bugs 24/25): the PAS statement per month, the certificat de travail per employee who has left.
export const generateFrPasStatement = async (payload) => {
  return await api.post("/api/payroll/france/reports/pas-statement", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

export const generateFrCertificatTravail = async (payload) => {
  return await api.post("/api/payroll/france/reports/certificat-de-travail", {
    report_template_id: payload.reportTemplateId,
    employee_id: payload.employeeId,
  });
};

// Netherlands (Bug 26): the Model opgaaf statement per employee (the loonaangifte / jaaropgaaf come from the NL filing module).
export const generateNlModelOpgaaf = async (payload) => {
  return await api.post("/api/payroll/netherlands/reports/model-opgaaf", {
    report_template_id: payload.reportTemplateId,
    employee_id: payload.employeeId,
  });
};

// Barbados (Bugs 28/29): monthly TAMIS PAYE / NIS forms per month, annual return per year, NIS certificate per employee.
export const generateBbTamisMonthlyPaye = async (payload) => {
  return await api.post("/api/payroll/barbados/reports/tamis-monthly-paye", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

export const generateBbNisEarningsSchedule = async (payload) => {
  return await api.post("/api/payroll/barbados/reports/nis-earnings-schedule", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

export const generateBbNisPaymentRecord = async (payload) => {
  return await api.post("/api/payroll/barbados/reports/nis-payment-record", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

export const generateBbAnnualPayeReturn = async (payload) => {
  return await api.post("/api/payroll/barbados/reports/annual-paye-return", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
  });
};

// Caribbean reports P3 (2026-12-27): A47:001 Employee Declaration per employee.
export const generateBbA47001 = async (payload) => {
  return await api.post("/api/payroll/barbados/reports/a47-001", {
    report_template_id: payload.reportTemplateId,
    employee_id: payload.employeeId,
  });
};

export const generateBbNisTerminationCertificate = async (payload) => {
  return await api.post("/api/payroll/barbados/reports/nis-termination-certificate", {
    report_template_id: payload.reportTemplateId,
    employee_id: payload.employeeId,
  });
};

// Ireland (Bugs 30/31): Revenue monthly statement, monthly return and payment record per month; RPN record per employee.
export const generateIeRevenueStatement = async (payload) => {
  return await api.post("/api/payroll/ireland/reports/revenue-statement", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

export const generateIeMonthlyReturn = async (payload) => {
  return await api.post("/api/payroll/ireland/reports/monthly-return", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

export const generateIeLiabilityPaymentRecord = async (payload) => {
  return await api.post("/api/payroll/ireland/reports/liability-payment-record", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

// NZ / IE / HK / AE forms P2 (2027-01-01): Ireland PSR, PRSI reconciliation and pension record per month; EDS per employee.
const ieMonth = (path) => async (payload) =>
  await api.post(`/api/payroll/ireland/reports/${path}`, {
    report_template_id: payload.reportTemplateId, year: payload.year, month: payload.month,
  });
export const generateIePayrollSubmission = ieMonth("payroll-submission");
export const generateIePrsiReconciliation = ieMonth("prsi-reconciliation");
export const generateIePensionRecord = ieMonth("pension-record");
export const generateIeEds = async ({ reportTemplateId, employeeId, taxYear }) =>
  await api.post("/api/payroll/ireland/reports/eds", {
    report_template_id: reportTemplateId, employee_id: employeeId, financial_year: taxYear,
  });
// NZ / IE / HK / AE forms P3 (2027-01-01): New Zealand forms per month, ACC earnings per tax year, IR346K per employee.
const nzMonth = (path) => async (payload) =>
  await api.post(`/api/payroll/new-zealand/reports/${path}`, {
    report_template_id: payload.reportTemplateId, year: payload.year, month: payload.month,
  });
export const generateNzEmploymentInformation = nzMonth("employment-information");
export const generateNzIr348 = nzMonth("ir348");
export const generateNzIr349 = nzMonth("ir349");
export const generateNzKiwiSaverReconciliation = nzMonth("kiwisaver-reconciliation");
export const generateNzAccEarnings = async (payload) =>
  await api.post("/api/payroll/new-zealand/reports/acc-earnings", {
    report_template_id: payload.reportTemplateId, year: payload.year,
  });
export const generateNzIr346k = async ({ reportTemplateId, employeeId }) =>
  await api.post("/api/payroll/new-zealand/reports/ir346k", {
    report_template_id: reportTemplateId, employee_id: employeeId,
  });
// NZ / IE / HK / AE forms P5 (2027-01-01): UAE pension contributions and health insurance register per month.
const aeMonth = (path) => async (payload) =>
  await api.post(`/api/payroll/uae/reports/${path}`, {
    report_template_id: payload.reportTemplateId, year: payload.year, month: payload.month,
  });
export const generateAeGpssaPension = aeMonth("gpssa-pension");
export const generateAeHealthRegister = aeMonth("health-register");
export const generateIeRpnRecord = async (payload) => {
  return await api.post("/api/payroll/ireland/reports/rpn-record", {
    report_template_id: payload.reportTemplateId,
    employee_id: payload.employeeId,
  });
};

// Sweden (Bug 34): AGI main statement and pension premiums per month, SLP reconciliation per year.
export const generateSeAgiMain = async (payload) => {
  return await api.post("/api/payroll/sweden/reports/agi-main", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

export const generateSePensionPremium = async (payload) => {
  return await api.post("/api/payroll/sweden/reports/pension-premium", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

export const generateSeSlpAnnual = async (payload) => {
  return await api.post("/api/payroll/sweden/reports/slp-annual", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
  });
};

// Singapore (Bug 35): IR8A Appendix 8A (benefits-in-kind) per income year.
export const generateSgAppendix8a = async (payload) => {
  return await api.post("/api/payroll/singapore/reports/appendix-8a", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
  });
};

// Japan (Bug 39): an employee's tax declaration record (dependents, spouse, insurance premiums, housing loan) for a tax year.
export const generateSaWpsWageFile = async (payload) => {
  return await api.post("/api/payroll/saudi-arabia/reports/wps-wage-file", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

export const generateSaGosiRegister = async (payload) => {
  return await api.post("/api/payroll/saudi-arabia/reports/gosi-register", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

export const generateSaGosiJoinerLeaver = async (payload) => {
  return await api.post("/api/payroll/saudi-arabia/reports/gosi-joiner-leaver", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

export const generateSaGosiWageAmendment = async (payload) => {
  return await api.post("/api/payroll/saudi-arabia/reports/gosi-wage-amendment", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

export const generateSaFinalSettlementStatement = async (payload) => {
  return await api.post("/api/payroll/saudi-arabia/reports/final-settlement-statement", {
    report_template_id: payload.reportTemplateId,
    employee_id: payload.employeeId,
  });
};

export const generateChQstDeclaration = async (payload) => {
  return await api.post("/api/payroll/switzerland/reports/qst-declaration", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

export const generateChAhvFakAnnual = async (payload) => {
  return await api.post("/api/payroll/switzerland/reports/ahv-fak-annual", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
  });
};

export const generateChUvgKtgAnnual = async (payload) => {
  return await api.post("/api/payroll/switzerland/reports/uvg-ktg-annual", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
  });
};

export const generateJpDeclarationRecord = async (payload) => {
  return await api.post("/api/payroll/japan/reports/declaration-record", {
    report_template_id: payload.reportTemplateId,
    employee_id: payload.employeeId,
    tax_year: Number(payload.taxYear),
  });
};

export const generateCaEmployeeForm = async (payload) => {
  return await api.post("/api/payroll/canada/reports/employee-form", {
    report_template_id: payload.reportTemplateId,
    employee_id: payload.employeeId,
  });
};

export const generateIndiaForm122 = async (payload) => {
  return await api.post("/api/payroll/india/reports/form122", {
    report_template_id: payload.reportTemplateId,
    employee_id: payload.employeeId,
    tax_year: payload.taxYear,
  });
};

export const generateIndiaForm124 = async (payload) => {
  return await api.post("/api/payroll/india/reports/form124", {
    report_template_id: payload.reportTemplateId,
    employee_id: payload.employeeId,
    tax_year: payload.taxYear,
  });
};

// ── US: Form W-2 (Production-Readiness Plan Phase 5) ───────────────────
// Same shape as India's Form 123 above (report_template_id/employee_id/
// tax_year) — a calendar-year "2026", not India's fiscal-year "2026-27".
export const generateUsW2 = async (payload) => {
  return await api.post("/api/payroll/us/reports/w2", {
    report_template_id: payload.reportTemplateId,
    employee_id: payload.employeeId,
    tax_year: payload.taxYear,
  });
};

// US reports P5: W-2c and the W-4 record per employee and year; W-3 and W-3c per year.
export const generateUsW2c = async ({ reportTemplateId, employeeId, taxYear }) =>
  await api.post("/api/payroll/us/reports/w2c", { report_template_id: reportTemplateId, employee_id: employeeId, tax_year: taxYear });
export const generateUsW4Record = async ({ reportTemplateId, employeeId, taxYear }) =>
  await api.post("/api/payroll/us/reports/w4-record", { report_template_id: reportTemplateId, employee_id: employeeId, tax_year: taxYear });
export const generateUsW3 = async ({ reportTemplateId, year }) =>
  await api.post("/api/payroll/us/reports/w3", { report_template_id: reportTemplateId, year });
export const generateUsW3c = async ({ reportTemplateId, year }) =>
  await api.post("/api/payroll/us/reports/w3c", { report_template_id: reportTemplateId, year });

// ── US: Form 941/940 (Production-Readiness Plan Phase 5) ───────────────
// Aggregate, employer-level — no employeeId, same footing as CA's PD7A.
export const generateUs941 = async (payload) => {
  return await api.post("/api/payroll/us/reports/941", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    quarter: payload.quarter,
  });
};

// US reports P2 (2026-12-24): Schedule B (Form 941) per quarter; the Forms 944 / 943 applicability test per year.
export const generateUs941ScheduleB = async (payload) => {
  return await api.post("/api/payroll/us/reports/941-schedule-b", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    quarter: payload.quarter,
  });
};

export const generateUsStateWhReturn = async (payload) => {
  return await api.post("/api/payroll/us/reports/state-withholding-return", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    quarter: payload.quarter,
  });
};

export const generateUsStateWhAnnual = async (payload) => {
  return await api.post("/api/payroll/us/reports/state-withholding-annual", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
  });
};

export const generateUsLocalEitReturn = async (payload) => {
  return await api.post("/api/payroll/us/reports/local-eit-return", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    quarter: payload.quarter,
  });
};

export const generateUsLocalEitAnnual = async (payload) => {
  return await api.post("/api/payroll/us/reports/local-eit-annual", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
  });
};

export const generateUs944943Check = async (payload) => {
  return await api.post("/api/payroll/us/reports/944-943-check", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
  });
};

export const generateUs940 = async (payload) => {
  return await api.post("/api/payroll/us/reports/940", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
  });
};

// ── US: New Hire Reporting (Production-Readiness Plan Phase 5) ─────────
// Compliance tracking (due-date + mark-filed), not report generation —
// a Pending row is auto-created for every new US employee server-side.
export const getUsNewHireReports = async (status) => {
  return await api.get("/api/payroll/us/new-hire-reports", { params: status ? { status } : {} });
};

export const createUsNewHireReport = async (payload) => {
  return await api.post("/api/payroll/us/new-hire-reports", {
    employeeId: payload.employeeId,
    hireDate: payload.hireDate || null,
    workState: payload.workState || null,
    dueDateDays: payload.dueDateDays || null,
  });
};

export const markUsNewHireReportFiled = async (reportId, payload = {}) => {
  return await api.post(`/api/payroll/us/new-hire-reports/${reportId}/mark-filed`, {
    filedDate: payload.filedDate || null,
    notes: payload.notes || null,
  });
};

// ── Canada: T4/RL-1/ROE (per-employee) + PD7A (per-period) generation ──
// (ZP-TAX-CA-2026-001, forms/reports gap-closure). T4/RL-1/ROE share the
// same shape as India's Form 130 above (report_template_id/employee_id/
// as_of_date) — same widened backend endpoint family, just Canada's own
// paths.
export const generateCaT4 = async (payload) => {
  return await api.post("/api/payroll/canada/reports/t4", {
    report_template_id: payload.reportTemplateId,
    employee_id: payload.employeeId,
    as_of_date: payload.asOfDate,
  });
};

export const generateCaRl1 = async (payload) => {
  return await api.post("/api/payroll/canada/reports/rl1", {
    report_template_id: payload.reportTemplateId,
    employee_id: payload.employeeId,
    as_of_date: payload.asOfDate,
  });
};

export const generateCaRoe = async (payload) => {
  return await api.post("/api/payroll/canada/reports/roe", {
    report_template_id: payload.reportTemplateId,
    employee_id: payload.employeeId,
    as_of_date: payload.asOfDate,
  });
};

export const generateCaPd7a = async (payload) => {
  return await api.post("/api/payroll/canada/reports/pd7a", {
    report_template_id: payload.reportTemplateId,
    period_start: payload.periodStart,
    period_end: payload.periodEnd,
  });
};

// Canada bonus/retroactive-pay/vacation-not-taken/accumulated-overtime
// special-payment method (§19) — a standalone calculator, same footing
// as calculateIndiaGratuity, not a payroll-run deduction.
export const calculateCaSpecialPayment = async (payload) => {
  return await api.post("/api/payroll/canada/special-payment/calculate", {
    employee_id: payload.employeeId,
    regular_annual_pay: payload.regularAnnualPay,
    special_payment_amount: payload.specialPaymentAmount,
    payroll_date: payload.payrollDate || null,
  });
};

// US supplemental wages flat-rate method (ZP-TAX-US-2026-001 §3.1, IRS
// Pub. 15) — a standalone calculator, same footing as
// calculateCaSpecialPayment: 22% flat, mandatory 37% on cumulative
// calendar-year supplemental wages above $1,000,000.
export const calculateUsSupplementalWages = async (payload) => {
  return await api.post("/api/payroll/us/supplemental-wages/calculate", {
    employee_id: payload.employeeId,
    supplemental_wage_amount: payload.supplementalWageAmount,
    cytd_supplemental_wages_before: payload.cytdSupplementalWagesBefore || 0,
  });
};

// US federal deposit/filing calendar (ZP-TAX-US-2026-001 §3.5) — org-
// scoped (no employee), a standalone calculator: depositor status,
// deposit due date, $100,000 next-day rule, $500 FUTA deposit trigger,
// Form W-2/W-3 January 31 deadline.
export const calculateUsFederalDepositSchedule = async (payload) => {
  return await api.post("/api/payroll/us/federal-deposit-schedule/calculate", {
    lookback_period_liability: payload.lookbackPeriodLiability,
    payroll_date: payload.payrollDate,
    accumulated_undeposited_liability: payload.accumulatedUndepositedLiability || null,
    quarterly_futa_liability: payload.quarterlyFutaLiability || null,
  });
};

// Canada retiring allowance/severance lump-sum withholding (§19) — rate-
// table lookup, resolves to 0%/unconfigured until Tax Ops enters real
// CRA-sourced bands via Super Admin.
export const calculateCaRetiringAllowance = async (payload) => {
  return await api.post("/api/payroll/canada/retiring-allowance/calculate", {
    employee_id: payload.employeeId,
    amount: payload.amount,
    payroll_date: payload.payrollDate || null,
  });
};

// Canada TD1X commission formula (§18/§19) — recommended per-period
// withholding for a commission employee with TD1X estimates on file.
export const calculateCaTd1xCommission = async (payload) => {
  return await api.post("/api/payroll/canada/td1x-commission/calculate", {
    employee_id: payload.employeeId,
    payroll_date: payload.payrollDate || null,
    pay_periods_per_year: payload.payPeriodsPerYear || 12,
  });
};

// Quebec WSDRF shortfall (§13/§15) — annual reconciliation, employer-
// level, not tied to a single employee or payroll run.
export const calculateCaWsdrf = async (payload) => {
  return await api.post("/api/payroll/canada/wsdrf/calculate", {
    period_start: payload.periodStart,
    period_end: payload.periodEnd,
    training_expenditure_override: payload.trainingExpenditureOverride || null,
  });
};

// ————— France (ZP-FR-ENG-001, 2026-09-24) ————
// Org-facing surface: the employer opens its France DSN, follows the four
// lifecycle signals (FR-032) and drives its own idempotent outbox
// (FR-033). Authority data — PAS rates, establishment AT/MP rate packs,
// governed effectif, employer profile — is Super Admin-owned and lives in
// superAdminService (compliance/france/*), exactly as the backend splits
// them.
export const createFranceDsnSubmission = async (payload) => {
  return await api.post("/api/payroll/france/dsn-submissions", payload);
};

export const listFranceDsnSubmissionsForOrg = async (params = {}) => {
  return await api.get("/api/payroll/france/dsn-submissions", { params });
};

export const transitionFranceDsnSubmission = async (submissionId, payload) => {
  return await api.put(`/api/payroll/france/dsn-submissions/${submissionId}/status`, payload);
};

export const createFranceDsnOutboxItem = async (payload) => {
  return await api.post("/api/payroll/france/dsn-outbox", payload);
};

export const transitionFranceDsnOutboxItem = async (itemId, status, lastError) => {
  return await api.put(`/api/payroll/france/dsn-outbox/${itemId}/status`, undefined, {
    params: { status, last_error: lastError || null },
  });
};

// Italy (ZP-IT-ENG-001 §17) — this organization's employer profile. The
// readiness status in the response is recomputed server-side, never sent.
export const getItalyEmployerProfile = async () => {
  return await api.get("/api/payroll/italy/employer-profile");
};

export const saveItalyEmployerProfile = async (payload) => {
  return await api.put("/api/payroll/italy/employer-profile", payload);
};

// What is missing before payroll can run for one country and period (read only). Employee findings drive the
// "Missing payroll data" badge on the Employees page.
export const getPayrollReadiness = async ({ country, periodStart, periodEnd, payDate }) => {
  return await api.get("/api/payroll/readiness", {
    params: { country, period_start: periodStart, period_end: periodEnd, pay_date: payDate || undefined },
  });
};

export const getFranceReadinessForOrg = async (forPeriod) => {
  return await api.get("/api/payroll/france/readiness", {
    params: { for_period: forPeriod || undefined },
  });
};

// ── Switzerland (ZP-CH-PAYROLL-001) — this organization's CH data ─────────
// Every CH WRITE needs an Idempotency-Key header (switzerland_http.py refuses
// writes without one) — baked into these wrappers so callers never worry; a
// retry with the same key replays the stored response instead of writing
// twice. Readiness everywhere is recomputed server-side, never client-sent.
function chIdempotencyKey() {
  return typeof crypto !== "undefined" && crypto.randomUUID
    ? crypto.randomUUID()
    : `ch-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

const chWriteHeaders = () => ({ "Idempotency-Key": chIdempotencyKey() });

// Employer profile (ChEntityProfileUpsert: uid, seatCanton,
// cantonRegistrations, compensationOfficeSchemeId, fakSchemeId, effectiveFrom,
// reason). Returns { current, readinessNow, versions }.
export const getSwissEntityProfile = async (on) => {
  try {
    return await api.get("/api/payroll/switzerland/entity-profile", { params: on ? { on } : {} });
  } catch (err) {
    throw err;
  }
};

export const saveSwissEntityProfile = async (payload) => {
  try {
    return await api.put("/api/payroll/switzerland/entity-profile", payload, { headers: chWriteHeaders() });
  } catch (err) {
    throw err;
  }
};

// Employer scheme profiles + the platform catalog (org's own rows first).
export const listSwissSchemes = async (params = {}) => {
  try {
    return await api.get("/api/payroll/switzerland/schemes", { params });
  } catch (err) {
    throw err;
  }
};

export const getSwissScheme = async (schemeId) => {
  try {
    return await api.get(`/api/payroll/switzerland/schemes/${schemeId}`);
  } catch (err) {
    throw err;
  }
};

export const createSwissScheme = async (payload) => {
  try {
    return await api.post("/api/payroll/switzerland/schemes", payload, { headers: chWriteHeaders() });
  } catch (err) {
    throw err;
  }
};

export const updateSwissScheme = async (schemeId, payload) => {
  try {
    return await api.put(`/api/payroll/switzerland/schemes/${schemeId}`, payload, { headers: chWriteHeaders() });
  } catch (err) {
    throw err;
  }
};

export const deleteSwissScheme = async (schemeId) => {
  try {
    return await api.delete(`/api/payroll/switzerland/schemes/${schemeId}`, { headers: chWriteHeaders() });
  } catch (err) {
    throw err;
  }
};

export const approveSwissScheme = async (schemeId, reason) => {
  try {
    return await api.post(`/api/payroll/switzerland/schemes/${schemeId}/approve`, { reason: reason || null }, { headers: chWriteHeaders() });
  } catch (err) {
    throw err;
  }
};

export const activateSwissScheme = async (schemeId, reason) => {
  try {
    return await api.post(`/api/payroll/switzerland/schemes/${schemeId}/activate`, { reason: reason || null }, { headers: chWriteHeaders() });
  } catch (err) {
    throw err;
  }
};

// Read-only, ADVISORY QST check (ChQstResolveRequest) — the profile's
// human-recorded ch_qst_subject stays authoritative.
export const resolveSwissQst = async (payload) => {
  try {
    return await api.post("/api/payroll/switzerland/qst/resolve", payload);
  } catch (err) {
    throw err;
  }
};

// Read-only: CH packs / QST tariff / LIVE schemes / Approved classification /
// Active wage floors in force on a date (canton defaults to the seat canton).
export const getSwissRulesEffective = async (on, canton) => {
  try {
    return await api.get("/api/payroll/switzerland/rules/effective", {
      params: { on: on || undefined, canton: canton || undefined },
    });
  } catch (err) {
    throw err;
  }
};

// Family-allowance entitlements (REQUESTED / APPROVED).
export const listSwissFamilyAllowances = async (params = {}) => {
  try {
    return await api.get("/api/payroll/switzerland/family-allowances", { params });
  } catch (err) {
    throw err;
  }
};

export const getSwissFamilyAllowance = async (entitlementId) => {
  try {
    return await api.get(`/api/payroll/switzerland/family-allowances/${entitlementId}`);
  } catch (err) {
    throw err;
  }
};

export const createSwissFamilyAllowance = async (payload) => {
  try {
    return await api.post("/api/payroll/switzerland/family-allowances", payload, { headers: chWriteHeaders() });
  } catch (err) {
    throw err;
  }
};

export const updateSwissFamilyAllowance = async (entitlementId, payload) => {
  try {
    return await api.put(`/api/payroll/switzerland/family-allowances/${entitlementId}`, payload, { headers: chWriteHeaders() });
  } catch (err) {
    throw err;
  }
};

export const deleteSwissFamilyAllowance = async (entitlementId) => {
  try {
    return await api.delete(`/api/payroll/switzerland/family-allowances/${entitlementId}`, { headers: chWriteHeaders() });
  } catch (err) {
    throw err;
  }
};

export const approveSwissFamilyAllowance = async (entitlementId, reason) => {
  try {
    return await api.post(`/api/payroll/switzerland/family-allowances/${entitlementId}/approve`, { reason: reason || null }, { headers: chWriteHeaders() });
  } catch (err) {
    throw err;
  }
};

// Absence-benefit events (maternity, accident, sickness, ...).
export const listSwissAbsenceEvents = async (params = {}) => {
  try {
    return await api.get("/api/payroll/switzerland/absence-events", { params });
  } catch (err) {
    throw err;
  }
};

export const getSwissAbsenceEvent = async (eventId) => {
  try {
    return await api.get(`/api/payroll/switzerland/absence-events/${eventId}`);
  } catch (err) {
    throw err;
  }
};

export const createSwissAbsenceEvent = async (payload) => {
  try {
    return await api.post("/api/payroll/switzerland/absence-events", payload, { headers: chWriteHeaders() });
  } catch (err) {
    throw err;
  }
};

export const updateSwissAbsenceEvent = async (eventId, payload) => {
  try {
    return await api.put(`/api/payroll/switzerland/absence-events/${eventId}`, payload, { headers: chWriteHeaders() });
  } catch (err) {
    throw err;
  }
};

export const deleteSwissAbsenceEvent = async (eventId) => {
  try {
    return await api.delete(`/api/payroll/switzerland/absence-events/${eventId}`, { headers: chWriteHeaders() });
  } catch (err) {
    throw err;
  }
};

// Append-only payslip corrections (Step 13) — the original payer record is
// never modified; the correction books the per-obligation delta.
export const createSwissCorrection = async (payload) => {
  try {
    return await api.post("/api/payroll/switzerland/corrections", payload, { headers: chWriteHeaders() });
  } catch (err) {
    throw err;
  }
};

export const listSwissCorrections = async (payslipId) => {
  try {
    return await api.get(`/api/payroll/switzerland/payslips/${payslipId}/corrections`);
  } catch (err) {
    throw err;
  }
};

// Lohnausweis (Step 14): { employeeId, year, templateId? } generates the
// certificate; only committed payslips feed it.
export const generateSwissLohnausweis = async (payload) => {
  try {
    return await api.post("/api/payroll/switzerland/lohnausweis/generate", payload, { headers: chWriteHeaders() });
  } catch (err) {
    throw err;
  }
};

export const listSwissLohnausweis = async (params = {}) => {
  try {
    return await api.get("/api/payroll/switzerland/lohnausweis/certificates", { params });
  } catch (err) {
    throw err;
  }
};

export const getSwissLohnausweisCertificate = async (reportId) => {
  try {
    return await api.get(`/api/payroll/switzerland/lohnausweis/${reportId}/certificate`);
  } catch (err) {
    throw err;
  }
};

// ELM submissions: build envelopes (idempotent, from committed payslips only
// — never a network call), list them, and record the authority RECEIVE/REJECT.
export const buildSwissElmSubmissions = async (payload) => {
  try {
    return await api.post("/api/payroll/switzerland/elm/submissions", payload, { headers: chWriteHeaders() });
  } catch (err) {
    throw err;
  }
};

export const listSwissElmSubmissions = async (params = {}) => {
  try {
    return await api.get("/api/payroll/switzerland/elm/submissions", { params });
  } catch (err) {
    throw err;
  }
};

export const transitionSwissElmSubmission = async (submissionId, payload) => {
  try {
    return await api.post(`/api/payroll/switzerland/elm/submissions/${submissionId}/transition`, payload, { headers: chWriteHeaders() });
  } catch (err) {
    throw err;
  }
};

export const transmitSwissElmSubmission = async (submissionId) => {
  try {
    return await api.post(`/api/payroll/switzerland/elm/submissions/${submissionId}/transmit`, undefined, { headers: chWriteHeaders() });
  } catch (err) {
    throw err;
  }
};
// ── Singapore IR21 tax clearance (hold / clearance / release) ──────────
// Tenant-scoped on the server (the caller's own organization only);
// lifting a hold needs a distinct approver, enforced server-side.
export const listSgIr21Cases = async (params = {}) => {
  const res = await api.get("/api/payroll/singapore/ir21-cases", { params });
  return Array.isArray(res) ? res : res?.data || [];
};

export const createSgIr21Case = async (payload) =>
  // { employeeId, triggerType, triggerDate, awareDate }
  api.post("/api/payroll/singapore/ir21-cases", payload);

export const transitionSgIr21Case = async (caseId, payload) =>
  // { status, filedDate?, filingReference?, directiveDate?, directiveReference?, directiveTaxAmount?, exemptionCategory?, reason? }
  api.post(`/api/payroll/singapore/ir21-cases/${caseId}/transition`, payload);

// ── Singapore Phase 5 — readiness, preflight, CPF EZPay, Compliance Centre ──
// Every figure and status is computed by the server; these calls only fetch
// or submit an operator's decision.
export const getSgEmployerReadiness = async () => api.get("/api/payroll/singapore/readiness");

export const getSgComplianceCentre = async () => api.get("/api/payroll/singapore/compliance-centre");

export const getSgRunPreflight = async (runId) => api.get(`/api/payroll/singapore/runs/${runId}/preflight`);

export const getSgAisReadiness = async (year) => api.get("/api/payroll/singapore/ais-readiness", { params: { year } });

export const listSgPwmClassifications = async () => {
  const res = await api.get("/api/payroll/singapore/pwm-classifications");
  return Array.isArray(res) ? res : res?.data || [];
};

export const recordSgCessation = async (employeeId, dateOfLeaving) =>
  api.post(`/api/payroll/singapore/employees/${employeeId}/cessation`, { dateOfLeaving });

export const listSgCpfEzpay = async () => {
  const res = await api.get("/api/payroll/generated-reports", { params: { reportType: "SG_CPF_EZPAY" } });
  return Array.isArray(res) ? res : res?.data || [];
};

export const prepareSgCpfEzpay = async ({ year, month, adviceCode = "01" }) => {
  const applicable = await api.get("/api/payroll/report-templates/applicable", {
    params: { reportingYear: String(year), reportType: "SG_CPF_EZPAY" },
  });
  const templateId = applicable?.template?.id ?? applicable?.templateId ?? applicable?.id;
  if (!templateId) throw new Error("No Active CPF EZPay template for this year.");
  return api.post("/api/payroll/singapore/reports/cpf-ezpay", { reportTemplateId: templateId, year, month, adviceCode });
};

// Singapore Phase 5.7 — internal compliance reports (PWM / LQS per CPF wage
// month, IR21 register per year) generated server-side from the existing
// evaluators. Resolves the Active template like prepareSgCpfEzpay; these
// routes take snake_case bodies (GY/JM monthly/annual request schemas).
const SG_COMPLIANCE_REPORTS = {
  SG_PWM_COMPLIANCE: "pwm-compliance",
  SG_LQS_COMPLIANCE: "lqs-compliance",
  SG_IR21_REGISTER: "ir21-register",
};

export const generateSgComplianceReport = async (reportType, { year, month }) => {
  const applicable = await api.get("/api/payroll/report-templates/applicable", {
    params: { reportingYear: String(year), reportType },
  });
  const templateId = applicable?.template?.id ?? applicable?.templateId ?? applicable?.id;
  if (!templateId) throw new Error(`No Active ${reportType} template for ${year}.`);
  const body = reportType === "SG_IR21_REGISTER"
    ? { report_template_id: templateId, year }
    : { report_template_id: templateId, year, month };
  return api.post(`/api/payroll/singapore/reports/${SG_COMPLIANCE_REPORTS[reportType]}`, body);
};

export const transitionSgCpfEzpay = async (reportId, payload) =>
  // { status: APPROVED | SUBMITTED | ACCEPTED | REJECTED | UNKNOWN, reference?, note? }
  api.post(`/api/payroll/singapore/reports/cpf-ezpay/${reportId}/transition`, payload);

export const downloadSgCpfEzpayFile = async (reportId) => {
  const token = getAccessToken();
  const res = await fetch(`${API_BASE_URL}/api/payroll/singapore/reports/cpf-ezpay/${reportId}/file`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) {
    let detail = "The CPF EZPay file could not be downloaded.";
    try { detail = (await res.json())?.detail || detail; } catch { /* non-JSON error body */ }
    throw new Error(detail);
  }
  const blob = await res.blob();
  const match = (res.headers.get("Content-Disposition") || "").match(/filename="?([^"]+)"?/);
  const filename = match ? match[1] : `cpf-ezpay-${reportId}.DTL`;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 100);
  return { filename };
};

// ── Singapore Phase 5.1 — corrections, salary deductions, DR freeze ─────
export const correctSgPayslip = async (payslipId, reason) =>
  api.post(`/api/payroll/singapore/payslips/${payslipId}/corrections`, { reason });

export const listSgPayslipCorrections = async (payslipId) =>
  api.get(`/api/payroll/singapore/payslips/${payslipId}/corrections`);

export const createSgSalaryDeduction = async (employeeId, payload) =>
  // { category, startDate, endDate?, evidenceRef, evidenceDate, amount? | ratePct?, totalToCollect?, priority? }
  api.post(`/api/payroll/singapore/employees/${employeeId}/deductions`, payload);

export const listSgSalaryDeductions = async (employeeId) =>
  api.get(`/api/payroll/singapore/employees/${employeeId}/deductions`);

export const freezeSgAfterRestore = async (restorePoint, restoreDate) =>
  api.post("/api/payroll/singapore/disaster-recovery/freeze", { restorePoint, restoreDate: restoreDate || null });

// Singapore SG-047 — release a post-restore bank-export hold after the bank reconciliation.
export const releaseSgBankExportHold = async (runId, reference) =>
  api.post(`/api/payroll/singapore/disaster-recovery/bank-hold/${runId}/release`, { reference });

// Singapore SG-023 — IR8A extracts and their controlled manual-submission record (API DIRECT SUBMISSION: NOT READY).
export const listSgIr8a = async () => {
  const res = await api.get("/api/payroll/singapore/reports/ir8a");
  return Array.isArray(res) ? res : res?.data || [];
};
export const transitionSgIr8a = async (reportId, { status, reference, note }) =>
  api.post(`/api/payroll/singapore/reports/ir8a/${reportId}/transition`, { status, reference, note });
// Prepare an EXPORT_READY IR8A extract for one income year from the Active SG_IR8A template.
export const generateSgIr8a = async (year) => {
  const applicable = await api.get("/api/payroll/report-templates/applicable", {
    params: { reportingYear: String(year), reportType: "SG_IR8A" },
  });
  const templateId = applicable?.template?.id ?? applicable?.templateId ?? applicable?.id;
  if (!templateId) throw new Error(`No Active IR8A template for ${year}.`);
  return api.post("/api/payroll/singapore/reports/ir8a", { report_template_id: templateId, year });
};
// Phase 6.8 (G3) — Revision (full values) / Amendment (differences) of an IRAS-acknowledged extract.
export const createSgIr8aModification = async (reportId, { method, reason }) =>
  api.post(`/api/payroll/singapore/reports/ir8a/${reportId}/modifications`, { method, reason });

// ── Hong Kong (ZP-HK-ENG-001) — tenant workflows ───────────────────────
// Every rule (MPF, IR56G hold, IRD, eMPF, entitlements, SP/LSP, four-eyes)
// is enforced server-side; these calls only fetch or submit operator input.
const HK = "/api/payroll/hong-kong";
const SA = "/api/payroll/saudi-arabia";
export const recordHkWorkHours = (employeeId, payload) => api.post(`${HK}/employees/${employeeId}/work-hours`, payload);
export const getHkContinuousContract = (employeeId, asOf) =>
  api.get(`${HK}/employees/${employeeId}/continuous-contract`, { params: { as_of: asOf } });
export const listHkTaxClearanceCases = async () => {
  const res = await api.get(`${HK}/tax-clearance`);
  return Array.isArray(res) ? res : res?.data || [];
};
export const identifyHkDeparture = (payload) => api.post(`${HK}/tax-clearance`, payload);
export const recordHkIr56gFiled = (holdId, payload) => api.post(`${HK}/tax-clearance/${holdId}/filed`, payload);
export const requestHkHoldRelease = (holdId, payload) => api.post(`${HK}/tax-clearance/${holdId}/release-request`, payload);
export const approveHkHoldRelease = (holdId) => api.post(`${HK}/tax-clearance/${holdId}/release-approve`, {});
export const changeHkDeparture = (holdId, payload) => api.post(`${HK}/tax-clearance/${holdId}/change`, payload);
export const closeHkHold = (holdId) => api.post(`${HK}/tax-clearance/${holdId}/close`, {});
export const listHkIrdCases = async (yearOfAssessment) => {
  const res = await api.get(`${HK}/ird/cases`, { params: yearOfAssessment ? { year_of_assessment: yearOfAssessment } : {} });
  return Array.isArray(res) ? res : res?.data || [];
};
export const createHkIrdEventCases = (employeeId) => api.post(`${HK}/ird/employees/${employeeId}/event-cases`, {});
export const generateHkAnnualReturn = (yearOfAssessment) => api.post(`${HK}/ird/annual-return`, { yearOfAssessment });
export const transitionHkIrdCase = (caseId, payload) => api.post(`${HK}/ird/cases/${caseId}/transition`, payload);
export const amendHkIrdCase = (caseId, reason) => api.post(`${HK}/ird/cases/${caseId}/amend`, { reason });
export const getHkIrdCaseHistory = async (caseId) => {
  const res = await api.get(`${HK}/ird/cases/${caseId}/history`);
  return Array.isArray(res) ? res : res?.data || [];
};
export const calculateHkAverageWage = (employeeId, payload) => api.post(`${HK}/employees/${employeeId}/average-wage`, payload);
export const calculateHkEntitlement = (employeeId, payload) => api.post(`${HK}/employees/${employeeId}/entitlements`, payload);
export const calculateHkTermination = (employeeId, payload) => api.post(`${HK}/employees/${employeeId}/termination`, payload);
export const approveHkTermination = (resultId) => api.post(`${HK}/termination/${resultId}/approve`, {});
export const listHkEmpfSubmissions = async () => {
  const res = await api.get(`${HK}/empf/submissions`);
  return Array.isArray(res) ? res : res?.data || [];
};
export const prepareHkEmpfSubmission = (contributionPeriod) => api.post(`${HK}/empf/submissions`, { contributionPeriod });
export const transitionHkEmpfSubmission = (id, payload) => api.post(`${HK}/empf/submissions/${id}/transition`, payload);
export const estimateHkSalariesTax = (payload) => api.post(`${HK}/salaries-tax/estimate`, payload);
export const getHkRunPreflight = (runId) => api.get(`${HK}/runs/${runId}/preflight`);
export const getHkTestDataPlan = () => api.get(`${HK}/test-data/plan`);
export const createHkTestProfiles = () => api.post(`${HK}/test-data/profiles`, {});
export const getSaRunPreflight = (runId) => api.get(`${SA}/runs/${runId}/preflight`);
export const getSaRunFingerprint = (runId) => api.get(`${SA}/runs/${runId}/fingerprint`);
export const createSaCorrection = (payslipId, payload) => api.post(`${SA}/payslips/${payslipId}/correction`, payload);
export const listSaCorrections = (payslipId, organizationId) => api.get(`${SA}/payslips/${payslipId}/corrections`, { params: { organizationId } });
// Every SA correction delta in the caller's organisation (no payslip needed).
export const listSaOrgCorrections = () => api.get(`${SA}/corrections`);
export const getHkEmployerReadiness = () => api.get(`${HK}/readiness`);
export const getSaEmployerReadiness = () => api.get(`${SA}/readiness`);
export const previewSaudiArabiaCalculation = (payload) => api.post(`${SA}/calculation-preview`, payload);

// SA ledger operations (org-scoped)
export const listSaGosiLiabilities = (organizationId) => api.get(`${SA}/gosi-liabilities`, { params: { organizationId } });
export const buildSaGosiLiability = (runId) => api.post(`${SA}/runs/${runId}/gosi-liability`, {});
export const listSaEosLedger = (organizationId, employeeId) => api.get(`${SA}/eos-ledger`, { params: employeeId ? { organizationId, employeeId } : { organizationId } });
export const accrueSaEos = (runId) => api.post(`${SA}/runs/${runId}/eos-accrual`, {});
export const listSaFinalSettlements = (organizationId, employeeId) => api.get(`${SA}/final-settlements`, { params: employeeId ? { organizationId, employeeId } : { organizationId } });
export const createSaFinalSettlement = (payload) => api.post(`${SA}/final-settlements`, payload);
export const approveSaFinalSettlement = (settlementId) => api.post(`${SA}/final-settlements/${settlementId}/approve`, {});
export const paySaFinalSettlement = (settlementId, paymentReference) => api.post(`${SA}/final-settlements/${settlementId}/pay`, { paymentReference });
export const listSaWpsFiles = (organizationId) => api.get(`${SA}/wps-files`, { params: { organizationId } });
export const buildSaWpsFile = (runId) => api.post(`${SA}/runs/${runId}/wps-file`, {});
export const listSaWpsObservations = (organizationId, wpsFileId) => api.get(`${SA}/wps-files/${wpsFileId}/observations`, { params: { organizationId } });
export const acceptSaWpsFile = (wpsFileId) => api.post(`${SA}/wps-files/${wpsFileId}/accepted`, {});
export const rejectSaWpsFile = (wpsFileId, reason) => api.post(`${SA}/wps-files/${wpsFileId}/rejected`, { reason });

export const recordHkEmployeeCopy = (caseId, evidenceRef) => api.post(`${HK}/ird/cases/${caseId}/employee-copy`, { evidenceRef });
// HK statutory reports (GeneratedReport from an Active template). Bodies are
// snake_case exactly as the server's request schemas declare them.
export const generateHkBir56a = (reportTemplateId, yearOfAssessment) =>
  api.post(`${HK}/reports/bir56a`, { report_template_id: reportTemplateId, year_of_assessment: yearOfAssessment });
export const generateHkIr56b = (reportTemplateId, employeeId, yearOfAssessment) =>
  api.post(`${HK}/reports/ir56b`, { report_template_id: reportTemplateId, employee_id: employeeId, year_of_assessment: yearOfAssessment });
// NZ / IE / HK / AE forms P4 (2027-01-01): IR56M per year of assessment; MPF enrolment and termination per month.
export const generateHkIr56m = (reportTemplateId, yearOfAssessment) =>
  api.post(`${HK}/reports/ir56m`, { report_template_id: reportTemplateId, year_of_assessment: yearOfAssessment });
export const generateHkMpfEnrolment = ({ reportTemplateId, year, month }) =>
  api.post(`${HK}/reports/mpf-enrolment`, { report_template_id: reportTemplateId, year, month });
export const generateHkMpfTermination = ({ reportTemplateId, year, month }) =>
  api.post(`${HK}/reports/mpf-termination`, { report_template_id: reportTemplateId, year, month });
export const generateHkIr56Notification = (reportTemplateId, caseId) =>
  api.post(`${HK}/reports/ir56-notification`, { report_template_id: reportTemplateId, case_id: caseId });
export const generateHkEmpfRemittance = (reportTemplateId, submissionId) =>
  api.post(`${HK}/reports/empf-remittance`, { report_template_id: reportTemplateId, submission_id: submissionId });
export const generateHkMpfContributionRecord = (reportTemplateId, employeeId, contributionPeriod) =>
  api.post(`${HK}/reports/mpf-contribution-record`, { report_template_id: reportTemplateId, employee_id: employeeId, contribution_period: contributionPeriod });
export const generateHkTerminationStatement = (reportTemplateId, terminationResultId) =>
  api.post(`${HK}/reports/termination-statement`, { report_template_id: reportTemplateId, termination_result_id: terminationResultId });
// D-14 linked corrections of committed HK payroll (maker requests, a different checker approves).
export const requestHkCorrection = (payslipId, reason) => api.post(`${HK}/payslips/${payslipId}/corrections`, { reason });
export const listHkCorrections = async (employeeId) => {
  const res = await api.get(`${HK}/corrections`, { params: employeeId ? { employee_id: employeeId } : {} });
  return Array.isArray(res) ? res : res?.data || [];
};
export const listHkTerminationResults = async (employeeId) => {
  const res = await api.get(`${HK}/termination-results`, { params: employeeId ? { employee_id: employeeId } : {} });
  return Array.isArray(res) ? res : res?.data || [];
};
export const listHkAverageWageSnapshots = async (employeeId) => {
  const res = await api.get(`${HK}/employees/${employeeId}/average-wage-snapshots`);
  return Array.isArray(res) ? res : res?.data || [];
};
export const requestHkAverageWageOverride = (snapshotId, payload) => api.post(`${HK}/average-wage/${snapshotId}/override-request`, payload);
export const approveHkAverageWageOverride = (snapshotId) => api.post(`${HK}/average-wage/${snapshotId}/override-approve`, {});
export const approveHkCorrection = (correctionId) => api.post(`${HK}/corrections/${correctionId}/approve`, {});
export const rejectHkCorrection = (correctionId, reason) => api.post(`${HK}/corrections/${correctionId}/reject`, { reason });
// MPF member account: masked by default; full value only with HK_MPF_ACCOUNT_REVEAL (audited).
export const revealHkMpfAccount = (employeeId, purpose) => api.post(`${HK}/employees/${employeeId}/mpf-member-account`, { purpose });
export const getHkEmpfFilingView = (submissionId, purpose) => api.post(`${HK}/empf/submissions/${submissionId}/filing-view`, { purpose });
export const listHkMpfRevealHolders = async () => {
  const res = await api.get(`${HK}/permissions/mpf-account-reveal`);
  return Array.isArray(res) ? res : res?.data || [];
};
export const grantHkMpfReveal = (userId, reason) => api.post(`${HK}/permissions/mpf-account-reveal`, { userId, reason });
export const revokeHkMpfReveal = (userId, reason) => api.post(`${HK}/permissions/mpf-account-reveal/${userId}/revoke`, { reason });
// D-19 legal holds and the HK statutory-data access log.
export const listHkLegalHolds = async () => {
  const res = await api.get(`${HK}/legal-holds`);
  return Array.isArray(res) ? res : res?.data || [];
};
export const placeHkLegalHold = (payload) => api.post(`${HK}/legal-holds`, payload);
export const releaseHkLegalHold = (holdId, reason) => api.post(`${HK}/legal-holds/${holdId}/release`, { reason });
export const listHkAccessEvents = async (employeeId) => {
  const res = await api.get(`${HK}/access-events`, { params: employeeId ? { employee_id: employeeId } : {} });
  return Array.isArray(res) ? res : res?.data || [];
};

// ── Netherlands (ZP-NL-ENG-001) — organisation API (/api/payroll/netherlands) ──
// Always the caller's own organisation (the server never takes an org id
// here). No tax-credit amount, AWf class or premium rate is ever sent: the
// server derives every statutory figure. Filing / Digipoort / authority
// payments stay locked server-side until gate G3.
const NL = "/api/payroll/netherlands";
const nlList = async (promise) => {
  const res = await promise;
  return Array.isArray(res) ? res : res?.data || [];
};
export const getNlEmployerProfile = () => api.get(`${NL}/employer-profile`);
export const createNlEmployerProfile = (payload) => api.post(`${NL}/employer-profile`, payload);
export const getNlReadiness = () => api.get(`${NL}/readiness`);
export const listNlCaos = () => nlList(api.get(`${NL}/caos`));
export const listNlPensionSchemes = () => nlList(api.get(`${NL}/pension-schemes`));
export const listNlAbsencePayPolicies = () => nlList(api.get(`${NL}/absence-pay-policies`));
export const createNlAbsencePayPolicy = (payload) => api.post(`${NL}/absence-pay-policies`, payload);
export const getNlEmployeeRecord = (employeeId) => api.get(`${NL}/employees/${employeeId}`);
export const createNlIncomeRelationship = (employeeId, payload) => api.post(`${NL}/employees/${employeeId}/income-relationships`, payload);
export const closeNlIncomeRelationship = (ikvId, payload) => api.put(`${NL}/income-relationships/${ikvId}/close`, payload);
export const createNlTaxCreditInstruction = (employeeId, payload) => api.post(`${NL}/employees/${employeeId}/tax-credit-instructions`, payload);
export const createNlContractVersion = (employeeId, payload) => api.post(`${NL}/employees/${employeeId}/contracts`, payload);
export const addNlCompanyCar = (employeeId, payload) => api.post(`${NL}/employees/${employeeId}/company-cars`, payload);
export const recordNlSicknessEvent = (employeeId, payload) => api.post(`${NL}/employees/${employeeId}/sickness-events`, payload);
export const closeNlSicknessEvent = (eventId, payload) => api.put(`${NL}/sickness-events/${eventId}/close`, payload);
export const prepareNlTerminationSettlement = (employeeId, payload) => api.post(`${NL}/employees/${employeeId}/termination-settlements`, payload);
export const approveNlTerminationSettlement = (settlementId) => api.put(`${NL}/termination-settlements/${settlementId}/approve`, {});
export const getNlRunPreflight = (runId) => api.get(`${NL}/runs/${runId}/preflight`);
export const getNlRunFingerprint = (runId) => api.get(`${NL}/runs/${runId}/fingerprint`);

// Brazil (ZP-BR-ENG-001 Phase 6)
const BR = "/api/payroll/brazil";
export const getBrRunPreflight = (runId) => api.get(`${BR}/runs/${runId}/preflight`);
export const getBrRunFingerprint = (runId) => api.get(`${BR}/runs/${runId}/fingerprint`);

export const listNlReturns = (taxYear) => nlList(api.get(`${NL}/loonaangifte`, { params: taxYear ? { tax_year: taxYear } : {} }));
export const getNlReturn = (returnId) => api.get(`${NL}/loonaangifte/${returnId}`);
export const buildNlReturn = (payload) => api.post(`${NL}/loonaangifte/build`, payload);
export const reconcileNlReturn = (returnId) => api.put(`${NL}/loonaangifte/${returnId}/reconcile`, {});
export const listNlAnnualStatements = (params = {}) => nlList(api.get(`${NL}/annual-statements`, { params }));
export const generateNlAnnualStatement = (payload) => api.post(`${NL}/annual-statements/generate`, payload);
export const issueNlAnnualStatement = (statementId) => api.put(`${NL}/annual-statements/${statementId}/issue`, {});
export const listNlPaymentBatches = () => nlList(api.get(`${NL}/payment-batches`));
export const getNlPaymentBatch = (batchId) => api.get(`${NL}/payment-batches/${batchId}`);
export const createNlSalaryBatch = (runId, payload = {}) => api.post(`${NL}/runs/${runId}/salary-batch`, payload);
export const previewNlSalaryBatch = (runId) => api.get(`${NL}/runs/${runId}/salary-batch/preview`);
export const downloadNlPaymentBatchFile = async (batchId) => {
  const token = getAccessToken();
  const res = await fetch(`${API_BASE_URL}${NL}/payment-batches/${batchId}/file`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) {
    const detail = await res.json().then((b) => b?.detail).catch(() => null);
    throw new Error(typeof detail === "string" ? detail : "Could not download the payment file.");
  }
  const blob = await res.blob();
  const match = (res.headers.get("Content-Disposition") || "").match(/filename="?([^"]+)"?/);
  const filename = match ? match[1] : `pain001_${batchId}.xml`;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 100);
  return { filename, size: blob.size };
};
export const submitNlPaymentBatch = (batchId) => api.post(`${NL}/payment-batches/${batchId}/submit`, {});
export const recordNlPaymentBankResult = (batchId, outcome) =>
  api.post(`${NL}/payment-batches/${batchId}/bank-result`, { outcome });
export const reconcileNlPaymentBatch = (batchId, bankReference) =>
  api.post(`${NL}/payment-batches/${batchId}/reconcile`, { bank_reference: bankReference });
export const getNlWkr = (taxYear) => api.get(`${NL}/wkr`, { params: { tax_year: taxYear } });

// ── Mexico (ZP-MX-ENG-001) — organisation API (/api/payroll/mexico), Phase 3 ──
// Employer onboarding (spec §11, panels A–H) for YOUR organisation only.
// No statutory value is ever sent (floors, premium range and period come
// from governed content). Credentials are gcp-sm:// references only — never
// a key, password or certificate private part. Readiness always takes an
// explicit date (`on`); the server date is never used.
const MX = "/api/payroll/mexico";
const mxList = async (promise) => {
  const res = await promise;
  return Array.isArray(res) ? res : res?.data || [];
};
export const listMxEmployers = () => mxList(api.get(`${MX}/employers`));
export const getMxEmployer = (employerId) => api.get(`${MX}/employers/${employerId}`);
export const createMxEmployer = (payload) => api.post(`${MX}/employers`, payload);
export const createMxEmployerVersion = (employerId, payload) => api.post(`${MX}/employers/${employerId}/versions`, payload);
export const createMxEstablishment = (employerId, payload) => api.post(`${MX}/employers/${employerId}/establishments`, payload);
export const deactivateMxEstablishment = (id) => api.put(`${MX}/establishments/${id}/deactivate`, {});
export const createMxImssRegistration = (employerId, payload) => api.post(`${MX}/employers/${employerId}/imss-registrations`, payload);
export const setMxInfonavitModel = (registrationId, model) =>
  api.put(`${MX}/imss-registrations/${registrationId}/infonavit`, { infonavitOperatingModel: model });
export const closeMxImssRegistration = (id, effectiveTo) => api.put(`${MX}/imss-registrations/${id}/close`, { effectiveTo });
export const createMxRiskPremium = (registrationId, payload) =>
  api.post(`${MX}/imss-registrations/${registrationId}/risk-premiums`, payload);
export const approveMxRiskPremium = (premiumId) => api.put(`${MX}/risk-premiums/${premiumId}/approve`, {});
export const createMxIsnRegistration = (employerId, payload) => api.post(`${MX}/employers/${employerId}/isn-registrations`, payload);
export const closeMxIsnRegistration = (id, effectiveTo) => api.put(`${MX}/isn-registrations/${id}/close`, { effectiveTo });
export const createMxLaborPolicy = (employerId, payload) => api.post(`${MX}/employers/${employerId}/labor-policies`, payload);
export const activateMxLaborPolicy = (policyId) => api.put(`${MX}/labor-policies/${policyId}/activate`, {});
export const getMxFloorCheck = (policyId, on) => api.get(`${MX}/labor-policies/${policyId}/floor-check`, { params: { on } });
export const listMxCollectiveAgreements = () => mxList(api.get(`${MX}/collective-agreements`));
export const createMxCredential = (employerId, payload) => api.post(`${MX}/employers/${employerId}/credentials`, payload);
export const revokeMxCredential = (credentialId) => api.put(`${MX}/credentials/${credentialId}/revoke`, {});
export const getMxReadinessOn = (on) => api.get(`${MX}/readiness`, { params: { on } });
// Phase 4b — employees. The profile itself is saved through createEmployeeStatutoryProfile (shared route).
export const getMxEmployeeRecord = (employeeId) => api.get(`${MX}/employees/${employeeId}`);
export const getMxEmployeeReadiness = (employeeId, on) => api.get(`${MX}/employees/${employeeId}/readiness`, { params: { on } });
export const recordMxInfonavitNotice = (employeeId, payload) => api.post(`${MX}/employees/${employeeId}/infonavit-notices`, payload);
// Phase 6 — payroll runs (generation / approval stay on the shared run routes).
export const getMxRunPreflight = (runId) => api.get(`${MX}/runs/${runId}/preflight`);
export const acknowledgeMxPreflight = (runId, exceptionId, note) =>
  api.post(`${MX}/runs/${runId}/preflight/${exceptionId}/acknowledge`, { note });
export const getMxRunStatus = (runId) => api.get(`${MX}/runs/${runId}/status`);
export const resetMxRun = (runId, reason) => api.post(`${MX}/runs/${runId}/reset`, { reason });
export const listMxHours = (employeeId) => api.get(`${MX}/employees/${employeeId}/hours`);
export const recordMxHours = (employeeId, payload) => api.post(`${MX}/employees/${employeeId}/hours`, payload);
export const approveMxHours = (hoursId) => api.post(`${MX}/hours/${hoursId}/approve`, {});
export const recordMxOpeningBalance = (employeeId, payload) => api.post(`${MX}/employees/${employeeId}/opening-balances`, payload);
export const approveMxOpeningBalance = (rowId) => api.post(`${MX}/opening-balances/${rowId}/approve`, {});
// Phase 7 — CFDI 4.0 + Nómina 1.2 lifecycle (generation refused until S28/S30/S4, Secret Manager and a PAC exist).
export const getMxRunCfdi = (runId) => api.get(`${MX}/runs/${runId}/cfdi`);
export const generateMxCfdi = (runId) => api.post(`${MX}/runs/${runId}/cfdi/generate`, {});
// Phase 11c: validate-only preview — never signs, stores or returns the XML.
export const validateMxCfdi = (runId) => api.post(`${MX}/runs/${runId}/cfdi/validate`, {});
export const processMxCfdiOutbox = () => api.post(`${MX}/cfdi/outbox/process`, {});
// Final mile X8: the restore step of MEXICO_UNKNOWN_STATE_RUNBOOK.md (every in-flight CFDI → UNKNOWN, MX-062).
export const reconcileMxCfdiAfterRestore = () => api.post(`${MX}/cfdi/reconcile`, {});
export const getMxCfdiDocument = (docId) => api.get(`${MX}/cfdi/documents/${docId}`);
export const queryMxCfdiStatus = (docId) => api.post(`${MX}/cfdi/documents/${docId}/status-query`, {});
export const confirmMxCfdiRetry = (docId, reason) => api.post(`${MX}/cfdi/documents/${docId}/confirm-retry`, { reason });
export const cancelMxCfdi = (docId, reasonCode, replacementUuid) =>
  api.post(`${MX}/cfdi/documents/${docId}/cancel`, { reasonCode, replacementUuid: replacementUuid || null });
export const listMxCfdiCancelReasons = () => api.get(`${MX}/cfdi/cancellation-reasons`);
// Phase 8 — authorities (file-export mode: Zoiko never transmits; outcomes are recorded).
export const getMxAuthoritiesSummary = () => api.get(`${MX}/authorities/summary`);
export const accrueMxLiabilities = () => api.post(`${MX}/authorities/accrue`, {});
export const listMxLiabilities = () => api.get(`${MX}/authorities/liabilities`);
export const getMxLiability = (id) => api.get(`${MX}/authorities/liabilities/${id}`);
export const fileMxLiability = (id, reference) => api.post(`${MX}/authorities/liabilities/${id}/file`, { reference });
export const payMxLiability = (id, reference) => api.post(`${MX}/authorities/liabilities/${id}/pay`, { reference });
export const reconcileMxLiability = (id) => api.post(`${MX}/authorities/liabilities/${id}/reconcile`, {});
export const listMxMovements = () => api.get(`${MX}/authorities/movements`);
export const generateMxMovements = () => api.post(`${MX}/authorities/movements/generate`, {});
export const recordMxMovementOutcome = (id, payload) => api.post(`${MX}/authorities/movements/${id}/outcome`, payload);
export const withdrawMxMovement = (id, reason) => api.post(`${MX}/authorities/movements/${id}/withdraw`, { reason });
export const regenerateMxMovement = (id) => api.post(`${MX}/authorities/movements/${id}/regenerate`, {});
export const listMxSuaPeriods = () => api.get(`${MX}/authorities/sua-periods`);
export const openMxSuaPeriod = (registrationId, periodKey) => api.post(`${MX}/authorities/sua-periods`, { registrationId, periodKey });
export const getMxSuaPeriod = (id) => api.get(`${MX}/authorities/sua-periods/${id}`);
export const enterMxSuaFigures = (id, rows, suaVersion) => api.post(`${MX}/authorities/sua-periods/${id}/figures`, { rows, suaVersion });
export const explainMxSuaDifference = (id, code, explanation) => api.post(`${MX}/authorities/sua-differences/${id}/explain`, { code, explanation });
export const approveMxSuaDifference = (id) => api.post(`${MX}/authorities/sua-differences/${id}/approve`, {});
export const reconcileMxSuaPeriod = (id) => api.post(`${MX}/authorities/sua-periods/${id}/reconcile`, {});
export const recordMxSuaPayment = (id, reference, captureLine) => api.post(`${MX}/authorities/sua-periods/${id}/payment`, { reference, captureLine });
export const listMxIsnReturns = () => api.get(`${MX}/authorities/isn-returns`);
export const draftMxIsnReturn = (stateCode, periodKey) => api.post(`${MX}/authorities/isn-returns`, { stateCode, periodKey });
export const getMxIsnReturn = (id) => api.get(`${MX}/authorities/isn-returns/${id}`);
export const fileMxIsnReturn = (id, reference) => api.post(`${MX}/authorities/isn-returns/${id}/file`, { reference });
export const recordMxIsnOutcome = (id, outcome) => api.post(`${MX}/authorities/isn-returns/${id}/outcome`, { outcome });
// Phase 9a — correction runs of committed payslips.
export const getMxRunCorrections = (runId) => api.get(`${MX}/runs/${runId}/corrections`);
export const openMxRunCorrection = (runId, itemIds, reason) => api.post(`${MX}/runs/${runId}/corrections`, { itemIds, reason });
export const voidMxRunCorrection = (runId, reason) => api.post(`${MX}/corrections/${runId}/void`, { reason });
// Phase 9b — vacation records / ledger and the aguinaldo run.
export const getMxVacationLedger = (employeeId) => api.get(`${MX}/employees/${employeeId}/vacation`);
export const recordMxVacation = (employeeId, payload) => api.post(`${MX}/employees/${employeeId}/vacation`, payload);
export const approveMxVacation = (recordId) => api.post(`${MX}/vacation/${recordId}/approve`, {});
export const withdrawMxVacation = (recordId, reason) => api.post(`${MX}/vacation/${recordId}/withdraw`, { reason });
export const openMxAguinaldoRun = (year, payDate) => api.post(`${MX}/aguinaldo-runs`, { year, payDate });
export const getMxTerminationReasons = () => api.get(`${MX}/termination-reasons`);
export const listMxTerminations = (employeeId) => api.get(`${MX}/employees/${employeeId}/terminations`);
export const recordMxTermination = (employeeId, payload) => api.post(`${MX}/employees/${employeeId}/terminations`, payload);
export const approveMxTermination = (terminationId) => api.post(`${MX}/terminations/${terminationId}/approve`, {});
export const cancelMxTermination = (terminationId, reason) => api.post(`${MX}/terminations/${terminationId}/cancel`, { reason });
export const openMxFiniquitoRun = (terminationId, payDate) => api.post(`${MX}/terminations/${terminationId}/finiquito-run`, { payDate });
export const getMxPtuExclusionReasons = () => api.get(`${MX}/ptu/exclusion-reasons`);
export const listMxPtuCycles = () => api.get(`${MX}/ptu/cycles`);
export const createMxPtuCycle = (payload) => api.post(`${MX}/ptu/cycles`, payload);
export const approveMxPtuAmount = (cycleId) => api.post(`${MX}/ptu/cycles/${cycleId}/approve-amount`, {});
export const recordMxPtuExclusion = (cycleId, payload) => api.post(`${MX}/ptu/cycles/${cycleId}/exclusions`, payload);
export const approveMxPtuExclusion = (cycleId, employeeId) => api.post(`${MX}/ptu/cycles/${cycleId}/exclusions/${employeeId}/approve`, {});
export const allocateMxPtu = (cycleId) => api.post(`${MX}/ptu/cycles/${cycleId}/allocate`, {});
export const approveMxPtuAllocation = (cycleId) => api.post(`${MX}/ptu/cycles/${cycleId}/approve-allocation`, {});
export const openMxPtuRun = (cycleId, payDate) => api.post(`${MX}/ptu/cycles/${cycleId}/ptu-run`, { payDate });
export const cancelMxPtuCycle = (cycleId, reason) => api.post(`${MX}/ptu/cycles/${cycleId}/cancel`, { reason });
export const getMxEmployeePtu = (employeeId) => api.get(`${MX}/employees/${employeeId}/ptu`);
export const getMxAnnualExclusionReasons = () => api.get(`${MX}/annual-adjustments/exclusion-reasons`);
export const listMxAnnualAdjustments = () => api.get(`${MX}/annual-adjustments`);
export const computeMxAnnualAdjustment = (payload) => api.post(`${MX}/annual-adjustments/compute`, payload);
export const approveMxAnnualAdjustment = (payload) => api.post(`${MX}/annual-adjustments/approve`, payload);
export const applyMxAnnualAdjustment = (payload) => api.post(`${MX}/annual-adjustments/apply`, payload);
export const recordMxAnnualExclusion = (rowId, payload) => api.post(`${MX}/annual-adjustments/${rowId}/exclusion`, payload);
export const approveMxAnnualExclusion = (rowId) => api.post(`${MX}/annual-adjustments/${rowId}/exclusion/approve`, {});
export const getMxEmployeeAnnualAdjustments = (employeeId) => api.get(`${MX}/employees/${employeeId}/annual-adjustments`);
export const listMxPaymentBatches = (runId) => api.get(`${MX}/payments/batches`, { params: runId ? { run_id: runId } : {} });
export const createMxPaymentBatch = (runId) => api.post(`${MX}/runs/${runId}/payment-batch`, {});
export const releaseMxPaymentBatch = (batchId) => api.post(`${MX}/payments/batches/${batchId}/release`, {});
export const cancelMxPaymentBatch = (batchId, reason) => api.post(`${MX}/payments/batches/${batchId}/cancel`, { reason });
export const recordMxPaymentOutcome = (itemId, payload) => api.post(`${MX}/payments/items/${itemId}/outcome`, payload);
export const reissueMxPayments = (batchId) => api.post(`${MX}/payments/batches/${batchId}/reissue`, {});

// The payment worklist (Phase 10a D2): built on request and handed straight to
// the browser — never stored by Zoiko. It is NOT a bank file (no layout saved).
export async function exportMxPaymentWorklist(batchId) {
  const res = await fetch(`${API_BASE_URL}${MX}/payments/batches/${batchId}/worklist`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${getAccessToken()}` },
    body: "{}",
  });
  if (!res.ok) {
    let message = "The worklist export was refused.";
    try { const j = await res.json(); message = j.message || j.detail || message; } catch { /* not JSON */ }
    throw new Error(message);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `zoiko-mx-payment-worklist-batch-${batchId}.csv`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 100);
  return batchId;
}

// Mexico payroll journal (Phase 10b, D6): the employer's account mapping
// (versioned, four-eyes) and the journal of a committed run. The export is a
// CSV handed to the browser — nothing is posted to any ledger.
export const listMxJournalMappings = () => api.get(`${MX}/journal/mappings`);
// Phase 10e: is this organisation a non-binding Mexico pilot? (its banner)
export const getMxPilotStatus = () => api.get(`${MX}/pilot-status`);
// Phase 10f (option B): the tenant-run master-data transfer pilot -> live organisation.
const MXT = "/api/payroll/mexico-transfer";
export const getMxTransferStatus = () => api.get(`${MXT}/status`);
export const proposeMxRelease = (payload) => api.post(`${MXT}/releases`, payload);
export const releaseMxRelease = (id) => api.post(`${MXT}/releases/${id}/release`, {});
export const revokeMxRelease = (id, reason) => api.post(`${MXT}/releases/${id}/revoke`, { reason });
export const previewMxImport = (releaseId) => api.get(`${MXT}/releases/${releaseId}/preview`);
export const proposeMxImport = (releaseId, payload) => api.post(`${MXT}/releases/${releaseId}/import`, payload);
export const approveMxImport = (id) => api.post(`${MXT}/imports/${id}/approve`, {});
export const cancelMxImport = (id, reason) => api.post(`${MXT}/imports/${id}/cancel`, { reason });
export const createMxJournalMapping = (payload) => api.post(`${MX}/journal/mappings`, payload);
export const approveMxJournalMapping = (id) => api.post(`${MX}/journal/mappings/${id}/approve`, {});
export const withdrawMxJournalMapping = (id) => api.post(`${MX}/journal/mappings/${id}/withdraw`, {});
export const getMxRunJournal = (runId) => api.get(`${MX}/runs/${runId}/journal`);
export const voidMxJournalExport = (id, reason) => api.post(`${MX}/journal/exports/${id}/void`, { reason });
// Mexico parallel payroll (final mile X4, spec §22 G8): a legacy cycle's results
// (CSV text, read in the browser, never stored) against a committed run.
export const listMxParallelImports = (runId) => api.get(`${MX}/parallel/imports${runId ? `?run_id=${runId}` : ""}`);
export const createMxParallelImport = (payload) => api.post(`${MX}/parallel/imports`, payload);
export const getMxParallelImport = (id) => api.get(`${MX}/parallel/imports/${id}`);
export const withdrawMxParallelImport = (id) => api.post(`${MX}/parallel/imports/${id}/withdraw`, {});
export const explainMxParallelDifference = (id, reason) => api.post(`${MX}/parallel/differences/${id}/explain`, { reason });
export const acceptMxParallelDifference = (id) => api.post(`${MX}/parallel/differences/${id}/accept`, {});

export async function exportMxRunJournal(runId) {
  const res = await fetch(`${API_BASE_URL}${MX}/runs/${runId}/journal/export`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${getAccessToken()}` },
    body: "{}",
  });
  if (!res.ok) {
    let message = "The journal export was refused.";
    try { const j = await res.json(); message = j.message || j.detail || message; } catch { /* not JSON */ }
    throw new Error(message);
  }
  const disposition = res.headers.get("Content-Disposition") || "";
  const name = (disposition.match(/filename="([^"]+)"/) || [])[1] || `zoiko-mx-journal-run-${runId}.csv`;
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 100);
  return runId;
}
// kind: movements | liabilities | isn-returns | sua-periods
export const markMxAuthorityUnknown = (kind, id, note) => api.post(`${MX}/authorities/${kind}/${id}/unknown`, { note });
export const checkMxAuthorityStatus = (kind, id, found, reference) =>
  api.post(`${MX}/authorities/${kind}/${id}/status-check`, { found, reference: reference || null });
export const confirmMxAuthorityRetry = (kind, id, reason) => api.post(`${MX}/authorities/${kind}/${id}/confirm-retry`, { reason });

// The IMSS worklist (D12): built on request and handed straight to the browser
// as a download — never stored by Zoiko. It is NOT an IDSE file (layout X1).
export async function exportMxMovementWorklist(movementIds) {
  const res = await fetch(`${API_BASE_URL}${MX}/authorities/movements/export`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${getAccessToken()}` },
    body: JSON.stringify({ movementIds: movementIds || null }),
  });
  if (!res.ok) {
    let message = "The worklist export was refused.";
    try { const j = await res.json(); message = j.message || j.detail || message; } catch { /* not JSON */ }
    throw new Error(message);
  }
  // The batch reference is the CSV's first row; the header is readable only same-origin.
  const batch = res.headers.get("X-Zoiko-Batch") || `mx-imss-${new Date().toISOString().slice(0, 10)}`;
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${batch}-worklist.csv`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 100);
  return batch;
}

// The PUBLIC .cer is sent as the raw request body (the server reads it in
// memory with a 16 KB cap; multipart would spool to a temp file there).
export async function uploadMxCertificate(credentialId, file) {
  const res = await fetch(`${API_BASE_URL}${MX}/credentials/${credentialId}/certificate`, {
    method: "POST",
    headers: { "Content-Type": "application/octet-stream", Authorization: `Bearer ${getAccessToken()}` },
    body: await file.arrayBuffer(),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data?.message || data?.detail || "The certificate was refused.");
  return data;
}

// ── Brazil (ZP-BR-ENG-001) — organisation API (/api/payroll/brazil), Phase 3 ──
// Employer onboarding for YOUR organisation only: legal employers (CNPJ-root
// version chains), establishments, RAT/FAP per year, CPRB option per year,
// credential references (gcp-sm:// only — never a key, password or the A1
// PKCS#12 bundle) and readiness on an explicit date (`on`).
const BR_ORG = "/api/payroll/brazil";
const brList = async (promise) => {
  const res = await promise;
  return Array.isArray(res) ? res : res?.data || [];
};
export const listBrEmployers = () => brList(api.get(`${BR_ORG}/employers`));
export const getBrEmployer = (employerId) => api.get(`${BR_ORG}/employers/${employerId}`);
export const createBrEmployer = (payload) => api.post(`${BR_ORG}/employers`, payload);
export const createBrEmployerVersion = (employerId, payload) => api.post(`${BR_ORG}/employers/${employerId}/versions`, payload);
export const createBrEstablishment = (employerId, payload) => api.post(`${BR_ORG}/employers/${employerId}/establishments`, payload);
export const deactivateBrEstablishment = (id, activeTo) => api.put(`${BR_ORG}/establishments/${id}/deactivate`, { activeTo });
export const createBrRiskAssignment = (establishmentId, payload) =>
  api.post(`${BR_ORG}/establishments/${establishmentId}/risk-assignments`, payload);
export const activateBrRiskAssignment = (riskId) => api.put(`${BR_ORG}/risk-assignments/${riskId}/activate`, {});
export const createBrCprbOption = (employerId, payload) => api.post(`${BR_ORG}/employers/${employerId}/cprb-options`, payload);
export const createBrCredential = (employerId, payload) => api.post(`${BR_ORG}/employers/${employerId}/credentials`, payload);
export const revokeBrCredential = (credentialId) => api.put(`${BR_ORG}/credentials/${credentialId}/revoke`, {});
export const getBrReadinessOn = (on) => api.get(`${BR_ORG}/readiness`, { params: { on } });

// Phase 4b — employees. The profile itself is saved through
// createEmployeeStatutoryProfile (shared route); these read the employee's
// Brazilian record and readiness, and write the child records.
export const getBrEmployeeRecord = (employeeId) => api.get(`${BR_ORG}/employees/${employeeId}`);
export const getBrEmployeeReadiness = (employeeId, on) =>
  api.get(`${BR_ORG}/employees/${employeeId}/readiness`, { params: { on } });
export const recordBrConcurrentInss = (employeeId, payload) =>
  api.post(`${BR_ORG}/employees/${employeeId}/concurrent-inss-declarations`, payload);
export const recordBrAlimonyOrder = (employeeId, payload) =>
  api.post(`${BR_ORG}/employees/${employeeId}/alimony-orders`, payload);
export const closeBrAlimonyOrder = (orderId, payload) =>
  api.put(`${BR_ORG}/alimony-orders/${orderId}/close`, payload);
export const recordBrValeTransporte = (employeeId, payload) =>
  api.post(`${BR_ORG}/employees/${employeeId}/vale-transporte-elections`, payload);

// The PUBLIC .cer is sent as the raw request body (in memory, 16 KB cap).
export async function uploadBrCertificate(credentialId, file) {
  const res = await fetch(`${API_BASE_URL}${BR_ORG}/credentials/${credentialId}/certificate`, {
    method: "POST",
    headers: { "Content-Type": "application/octet-stream", Authorization: `Bearer ${getAccessToken()}` },
    body: await file.arrayBuffer(),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data?.message || data?.detail || "The certificate was refused.");
  return data;
}

// ── South Africa (ZP-ZA-ENG-001; "ZA" — "SA" above is Saudi Arabia) ────────
// Tenant routes in tenant_statutory_router.py. Every rule (four-eyes approval,
// evidence) is enforced
// server-side; these calls only fetch or submit operator input. Rows come back
// with snake_case keys, exactly as the router serialises them.
const ZA = "/api/payroll/south-africa";
export const normaliseZaBasic = (apply = false) => api.post(`${ZA}/employees/normalise-basic`, { apply });
const zaList = (res) => (Array.isArray(res) ? res : res?.data || []);
export const listZaEmployerRegistrations = async () => zaList(await api.get(`${ZA}/employer-registrations`));
export const createZaEmployerRegistration = (payload) => api.post(`${ZA}/employer-registrations`, payload);
// confirmed=true is the Org Admin's explicit "approve it myself" for a record they entered; the server decides whether it is allowed.
export const approveZaEmployerRegistration = (registrationId, confirmed = false) =>
  api.post(`${ZA}/employer-registrations/${registrationId}/approve`, { confirmed });
export const listZaDirectives = async (employeeId) => zaList(await api.get(`${ZA}/employees/${employeeId}/directives`));
export const captureZaDirective = (employeeId, payload) => api.post(`${ZA}/employees/${employeeId}/directives`, payload);
export const approveZaDirective = (directiveId, confirmed = false) => api.post(`${ZA}/directives/${directiveId}/approve`, { confirmed });
export const revokeZaDirective = (directiveId) => api.post(`${ZA}/directives/${directiveId}/revoke`, {});
export const listZaEtiLedger = async (employeeId) =>
  zaList(await api.get(`${ZA}/eti-ledger`, { params: employeeId ? { employee_id: employeeId } : {} }));
// Phase 8 — SARS filing and reconciliation (export-and-evidence, ZA-002).
export const previewZaEmp201 = (periodKey) => api.get(`${ZA}/emp201/${periodKey}`);
export const recordZaEmp201 = (periodKey) => api.post(`${ZA}/emp201/${periodKey}`, {});
export const previewZaReconciliation = (period) => api.get(`${ZA}/reconciliation/${period}`);
export const recordZaReconciliation = (period) => api.post(`${ZA}/reconciliation/${period}`, {});
export const listZaVariances = async (period) => zaList(await api.get(`${ZA}/reconciliation/${period}/variances`));
export const proposeZaVariance = (period, payload) => api.post(`${ZA}/reconciliation/${period}/variances`, payload);
export const approveZaVariance = (varianceId) => api.post(`${ZA}/variances/${varianceId}/approve`, {});
export const previewZaCertificates = (period) => api.get(`${ZA}/certificates/${period}`);
export const listZaArtifacts = async (artifactType) =>
  zaList(await api.get(`${ZA}/artifacts`, { params: artifactType ? { artifact_type: artifactType } : {} }));
export const approveZaArtifact = (artifactId) => api.post(`${ZA}/artifacts/${artifactId}/approve`, {});
export const submitZaArtifact = (artifactId, channel) => api.post(`${ZA}/artifacts/${artifactId}/submit`, { channel });
export const recordZaArtifactReceipt = (artifactId, payload) => api.post(`${ZA}/artifacts/${artifactId}/receipt`, payload);
export const listZaSarsPayments = async () => zaList(await api.get(`${ZA}/sars-payments`));
export const recordZaSarsPayment = (payload) => api.post(`${ZA}/sars-payments`, payload);
export const reverseZaSarsPayment = (paymentId) => api.post(`${ZA}/sars-payments/${paymentId}/reverse`, {});
export const getZaCoidaEvidence = (assessmentYear) => api.get(`${ZA}/coida-evidence/${assessmentYear}`);
// Phase 9 — four-eyes exceptions, overrides, deductions, corrections, journal.
// Every four-eyes rule (preparer != approver, maker != approver) is enforced
// server-side; these calls only submit the operator's decision.
export const listZaRunExceptions = async (runId) => zaList(await api.get(`${ZA}/runs/${runId}/exceptions`));
export const approveZaRunException = (runId, key, note) =>
  api.post(`${ZA}/runs/${runId}/exceptions/approve`, { key, note });
export const listZaOverrides = async (runId) => zaList(await api.get(`${ZA}/runs/${runId}/overrides`));
export const proposeZaOverride = (runId, payload) => api.post(`${ZA}/runs/${runId}/overrides`, payload);
export const approveZaOverride = (overrideId) => api.post(`${ZA}/overrides/${overrideId}/approve`, {});
export const withdrawZaOverride = (overrideId) => api.post(`${ZA}/overrides/${overrideId}/withdraw`, {});
export const listZaDeductionOrders = async (employeeId) =>
  zaList(await api.get(`${ZA}/employees/${employeeId}/deduction-orders`));
export const recordZaDeductionOrder = (employeeId, payload) =>
  api.post(`${ZA}/employees/${employeeId}/deduction-orders`, payload);
export const createZaCorrection = (payslipId, payload) => api.post(`${ZA}/payslips/${payslipId}/corrections`, payload);
export const getZaRunJournal = (runId) => api.get(`${ZA}/runs/${runId}/journal`);
// Test-organization filler (server refuses any organization not marked as a test org).
export const getZaTestDataPlan = () => api.get(`${ZA}/test-data/plan`);
export const createZaTestProfiles = () => api.post(`${ZA}/test-data/profiles`, {});
// Phase 10 — G6 parallel payroll cycles against an incumbent payroll. Four-eyes
// (importer != acceptor, explainer != acceptor) is enforced server-side.
export const listZaParallelImports = async (runId) =>
  zaList(await api.get(`${ZA}/parallel-imports`, { params: runId ? { run_id: runId } : {} }));
export const importZaParallel = (payload) => api.post(`${ZA}/parallel-imports`, payload);
export const getZaParallelImport = (importId) => api.get(`${ZA}/parallel-imports/${importId}`);
export const acceptZaParallelImport = (importId) => api.post(`${ZA}/parallel-imports/${importId}/accept`, {});
export const withdrawZaParallelImport = (importId) => api.post(`${ZA}/parallel-imports/${importId}/withdraw`, {});
export const explainZaParallelDifference = (diffId, reason) =>
  api.post(`${ZA}/parallel-differences/${diffId}/explain`, { reason });
export const acceptZaParallelDifference = (diffId) => api.post(`${ZA}/parallel-differences/${diffId}/accept`, {});

// Japan (ZP-JP-ENG-001) — routes in backend/app/modules/payroll/japan_org_router.py,
// mounted under /api/payroll/japan. Every route acts on the caller's own
// organisation and answers 404 unless its payroll jurisdiction is Japan.
// Four-eyes rules (creator != approver, requester != revealer's approver) are
// enforced server-side; these calls only submit the operator's decision.
// Payload keys are the backend's snake_case field names.
const JP = "/api/payroll/japan";
const jpList = (res) => (Array.isArray(res) ? res : res?.data || []);
const jpOne = (res) => res?.data ?? res;
export const getJpSummary = async () => jpOne(await api.get(`${JP}/summary`));
export const listJpEmployerRegistrations = async () => jpList(await api.get(`${JP}/employer`));
export const createJpEmployerRegistration = (payload) => api.post(`${JP}/employer`, payload);
export const approveJpEmployerRegistration = (id, confirmed = false) => api.post(`${JP}/employer/${id}/approve`, { confirmed });
export const listJpWorkConditions = async () => jpList(await api.get(`${JP}/work-conditions`));
export const createJpWorkConditions = (payload) => api.post(`${JP}/work-conditions`, payload);
export const approveJpWorkConditions = (id, confirmed = false) => api.post(`${JP}/work-conditions/${id}/approve`, { confirmed });
export const listJpBonusReports = async (status) =>
  jpList(await api.get(`${JP}/bonus-reports`, { params: status ? { status } : {} }));
export const getJpEmployeeSummary = async (employeeId) =>
  jpOne(await api.get(`${JP}/employees/${employeeId}/summary`));
export const listJpTaxProfiles = async (employeeId) =>
  jpList(await api.get(`${JP}/employees/${employeeId}/tax-profiles`));
export const createJpTaxProfile = (employeeId, payload) =>
  api.post(`${JP}/employees/${employeeId}/tax-profiles`, payload);
export const approveJpTaxProfile = (id, confirmed = false) => api.post(`${JP}/tax-profiles/${id}/approve`, { confirmed });
export const diagnoseJpTaxProfiles = async (payDate) => jpOne(await api.get(`${JP}/worker-tax-profiles/diagnosis`, { params: { payDate } }));
export const discardJpDraft = (kind, id) => api.delete(`${JP}/drafts/${kind}/${id}`);
export const listJpSocialInsurance = async (employeeId) =>
  jpList(await api.get(`${JP}/employees/${employeeId}/social-insurance`));
export const createJpSocialInsurance = (employeeId, payload) =>
  api.post(`${JP}/employees/${employeeId}/social-insurance`, payload);
export const approveJpSocialInsurance = (id, confirmed = false) => api.post(`${JP}/social-insurance/${id}/approve`, { confirmed });
export const listJpSocialInsuranceEvents = async (employeeId) =>
  jpList(await api.get(`${JP}/employees/${employeeId}/social-insurance-events`));
export const createJpSocialInsuranceEvent = (employeeId, payload) =>
  api.post(`${JP}/employees/${employeeId}/social-insurance-events`, payload);
export const approveJpSocialInsuranceEvent = (id) => api.post(`${JP}/social-insurance-events/${id}/approve`, {});
export const applyJpSocialInsuranceEvent = (id) => api.post(`${JP}/social-insurance-events/${id}/apply`, {});
export const listJpEmploymentInsurance = async (employeeId) =>
  jpList(await api.get(`${JP}/employees/${employeeId}/employment-insurance`));
export const createJpEmploymentInsurance = (employeeId, payload) =>
  api.post(`${JP}/employees/${employeeId}/employment-insurance`, payload);
export const approveJpEmploymentInsurance = (id, confirmed = false) => api.post(`${JP}/employment-insurance/${id}/approve`, { confirmed });
export const listJpResidentTaxNotices = async (employeeId) =>
  jpList(await api.get(`${JP}/employees/${employeeId}/resident-tax-notices`));
export const createJpResidentTaxNotice = (employeeId, payload) =>
  api.post(`${JP}/employees/${employeeId}/resident-tax-notices`, payload);
export const approveJpResidentTaxNotice = (id, confirmed = false) => api.post(`${JP}/resident-tax-notices/${id}/approve`, { confirmed });
export const listJpAttendanceApprovals = async (employeeId) =>
  jpList(await api.get(`${JP}/employees/${employeeId}/attendance-approvals`));
export const requestJpAttendanceApproval = (employeeId, payload) =>
  api.post(`${JP}/employees/${employeeId}/attendance-approvals`, payload);
export const approveJpAttendanceApproval = (id) => api.post(`${JP}/attendance-approvals/${id}/approve`, {});
// Japan test-organization filler (organizations flagged as test organizations only; any other organization is refused with 403).
export const getJpTestDataPlan = async () => jpOne(await api.get(`${JP}/test-data/plan`));
export const createJpTestDrafts = async () => jpOne(await api.post(`${JP}/test-data/drafts`, {}));
export const approveAllJpTestRecords = async (confirmed) => jpOne(await api.post(`${JP}/test-data/approve-all`, { confirmed }));

export const getJpRunPreflight = async (runId) => jpOne(await api.get(`${JP}/runs/${runId}/preflight`));
export const listJpMyNumbers = async (employeeId) =>
  jpList(await api.get(`${JP}/my-numbers`, { params: employeeId ? { employee_id: employeeId } : {} }));
export const createJpMyNumber = (employeeId, payload) =>
  api.post(`${JP}/employees/${employeeId}/my-number`, payload);
export const requestJpMyNumberReveal = (vaultId, reason) =>
  api.post(`${JP}/my-numbers/${vaultId}/reveal-request`, { reason });
export const approveJpMyNumberReveal = (vaultId) => api.post(`${JP}/my-numbers/${vaultId}/reveal-approve`, {});
export const revealJpMyNumber = async (vaultId) => jpOne(await api.post(`${JP}/my-numbers/${vaultId}/reveal`, {}));
// Japan Phase 8 — run exceptions, corrections, journal, year-end adjustment,
// remittance obligations and filing previews (JSON only until G5).
export const listJpRunExceptions = async (runId) => jpList(await api.get(`${JP}/runs/${runId}/exceptions`));
export const approveJpRunException = (runId, key, note) =>
  api.post(`${JP}/runs/${runId}/exceptions/approve`, { key, note });
export const createJpCorrection = (payslipId, payload) => api.post(`${JP}/payslips/${payslipId}/corrections`, payload);
export const getJpRunJournal = async (runId, accounts) =>
  jpOne(await api.post(`${JP}/runs/${runId}/journal`, { accounts }));
export const listJpYeaDeclarations = async (employeeId, taxYear) =>
  jpList(await api.get(`${JP}/employees/${employeeId}/year-end/declarations`, { params: taxYear ? { tax_year: taxYear } : {} }));
export const createJpYeaDeclaration = (employeeId, payload) =>
  api.post(`${JP}/employees/${employeeId}/year-end/declarations`, payload);
export const approveJpYeaDeclaration = (id) => api.post(`${JP}/year-end/declarations/${id}/approve`, {});
export const listJpYeaCases = async (taxYear) => jpList(await api.get(`${JP}/year-end/${taxYear}/cases`));
export const openJpYeaCase = (employeeId, taxYear) => api.post(`${JP}/employees/${employeeId}/year-end/${taxYear}/cases`, {});
export const calculateJpYeaCase = (id) => api.post(`${JP}/year-end/cases/${id}/calculate`, {});
export const reviewJpYeaCase = (id) => api.post(`${JP}/year-end/cases/${id}/review`, {});
export const applyJpYeaCase = (id, runId) => api.post(`${JP}/year-end/cases/${id}/apply`, { runId });
export const voidJpYeaCase = (id) => api.post(`${JP}/year-end/cases/${id}/void`, {});
export const listJpObligations = async (status) =>
  jpList(await api.get(`${JP}/obligations`, { params: status ? { status } : {} }));
export const approveJpObligation = (id) => api.post(`${JP}/obligations/${id}/approve`, {});
export const submitJpObligation = (id, channel) => api.post(`${JP}/obligations/${id}/submit`, { channel });
export const recordJpObligationReceipt = (id, accepted, receiptRef) =>
  api.post(`${JP}/obligations/${id}/receipt`, { accepted, receiptRef });
export const getJpWithholdingCertificate = async (caseId) =>
  jpOne(await api.get(`${JP}/filings/withholding-certificate/${caseId}`));
export const getJpSalaryPaymentReports = async (taxYear) =>
  jpOne(await api.get(`${JP}/filings/salary-payment-reports/${taxYear}`));
export const getJpBonusReport = async (paidOn) => jpOne(await api.get(`${JP}/filings/bonus-report/${paidOn}`));
export const getJpAnnualDetermination = async (year) => jpOne(await api.get(`${JP}/filings/annual-determination/${year}`));
// Japan Phase 9 — release gates and parallel cycles (G7).
export const listJpParallelImports = async () => jpList(await api.get(`${JP}/parallel-imports`));
export const createJpParallelImport = (payload) => api.post(`${JP}/parallel-imports`, payload);
export const getJpParallelImport = async (id) => jpOne(await api.get(`${JP}/parallel-imports/${id}`));
export const acceptJpParallelImport = (id) => api.post(`${JP}/parallel-imports/${id}/accept`, {});
export const withdrawJpParallelImport = (id) => api.post(`${JP}/parallel-imports/${id}/withdraw`, {});
export const explainJpParallelDifference = (id, reason) =>
  api.post(`${JP}/parallel-differences/${id}/explain`, { reason });
export const acceptJpParallelDifference = (id) => api.post(`${JP}/parallel-differences/${id}/accept`, {});

// New Zealand (ZP-NZ-ENG-001) — routes in backend/app/modules/payroll/nz_org_router.py,
// mounted under /api/payroll/new-zealand. Every route acts on the caller's own
// organisation and answers 404 unless its payroll jurisdiction is New Zealand.
// Writes carry a `reason` (NZ-024); four-eyes approvals are enforced
// server-side. The IRD number is only ever sent on create; responses are
// masked except the single-use reveal. Payload keys are the backend's
// snake_case field names.
const NZ = "/api/payroll/new-zealand";
const nzList = (res) => (Array.isArray(res) ? res : res?.data || []);
const nzOne = (res) => res?.data ?? res;
export const getNzSummary = async () => nzOne(await api.get(`${NZ}/summary`));
export const listNzEmployerProfiles = async () => nzList(await api.get(`${NZ}/employer-profiles`));
export const createNzEmployerProfile = (body) => api.post(`${NZ}/employer-profiles`, body);
export const approveNzEmployerProfile = (id) => api.post(`${NZ}/employer-profiles/${id}/approve`, {});
export const verifyNzEmployerProfile = (id, outcome, reason) =>
  api.post(`${NZ}/employer-profiles/${id}/verify`, { outcome, reason });
export const setNzEmployerIrdNumber = (id, irdNumber) =>
  api.post(`${NZ}/employer-profiles/${id}/ird-number`, { irdNumber });
export const listNzTaxProfiles = async (employeeId) => nzList(await api.get(`${NZ}/employees/${employeeId}/tax-profiles`));
export const createNzTaxProfile = (employeeId, body) => api.post(`${NZ}/employees/${employeeId}/tax-profiles`, body);
export const approveNzTaxProfile = (id) => api.post(`${NZ}/tax-profiles/${id}/approve`, {});
export const listNzKiwiSaver = async (employeeId) => nzList(await api.get(`${NZ}/employees/${employeeId}/kiwisaver`));
export const createNzKiwiSaver = (employeeId, body) => api.post(`${NZ}/employees/${employeeId}/kiwisaver`, body);
export const approveNzKiwiSaver = (id) => api.post(`${NZ}/kiwisaver/${id}/approve`, {});
export const listNzWorkPatterns = async (employeeId) => nzList(await api.get(`${NZ}/employees/${employeeId}/work-patterns`));
export const createNzWorkPattern = (employeeId, body) => api.post(`${NZ}/employees/${employeeId}/work-patterns`, body);
export const approveNzWorkPattern = (id) => api.post(`${NZ}/work-patterns/${id}/approve`, {});
export const listNzNotices = async (employeeId) =>
  nzList(await api.get(`${NZ}/employees/${employeeId}/authority-deductions`));
export const importNzNotice = (employeeId, file, meta) => {
  const form = new FormData();
  form.append("file", file);
  form.append("meta", JSON.stringify(meta));
  return api.post(`${NZ}/employees/${employeeId}/authority-deductions`, form);
};
export const approveNzNotice = (id) => api.post(`${NZ}/authority-deductions/${id}/approve`, {});
export const revokeNzNotice = (id, reason) => api.post(`${NZ}/authority-deductions/${id}/revoke`, { reason });
export const listNzOpeningBalances = async (employeeId) =>
  nzList(await api.get(`${NZ}/employees/${employeeId}/opening-balances`));
export const requestNzOpeningBalance = (employeeId, body) =>
  api.post(`${NZ}/employees/${employeeId}/opening-balances`, body);
export const approveNzOpeningBalance = (requestId) => api.post(`${NZ}/opening-balances/${requestId}/approve`, {});
export const getNzIrdNumber = async (employeeId) => nzOne(await api.get(`${NZ}/employees/${employeeId}/ird-number`));
export const setNzIrdNumber = (employeeId, irdNumber) =>
  api.post(`${NZ}/employees/${employeeId}/ird-number`, { irdNumber });
export const deleteNzIrdNumber = (vaultId, reason) => api.post(`${NZ}/ird-numbers/${vaultId}/delete`, { reason });
export const requestNzIrdReveal = (vaultId, reason) =>
  api.post(`${NZ}/ird-numbers/${vaultId}/reveal-requests`, { reason });
export const approveNzIrdReveal = (vaultId) => api.post(`${NZ}/ird-numbers/${vaultId}/reveal-approvals`, {});
export const revealNzIrdNumber = async (vaultId) => nzOne(await api.post(`${NZ}/ird-numbers/${vaultId}/reveal`, {}));
export const getNzRunPreflight = async (runId) => nzOne(await api.get(`${NZ}/runs/${runId}/preflight`));
export const getNzRunFingerprint = async (runId) => nzOne(await api.get(`${NZ}/runs/${runId}/fingerprint`));
export const getNzEmployeeSummary = async (employeeId) => nzOne(await api.get(`${NZ}/employees/${employeeId}/summary`));
// Holidays Act (P5)
export const listNzEmployments = async (employeeId) => nzList(await api.get(`${NZ}/employees/${employeeId}/employments`));
export const createNzEmployment = (employeeId, body) => api.post(`${NZ}/employees/${employeeId}/employments`, body);
export const approveNzEmployment = (id) => api.post(`${NZ}/employments/${id}/approve`, {});
export const endNzEmployment = (id, body) => api.post(`${NZ}/employments/${id}/end`, body);
export const vestNzEntitlements = (body) => api.post(`${NZ}/leave/vest`, body);
export const getNzLeaveEntitlements = async (employeeId) =>
  nzOne(await api.get(`${NZ}/employees/${employeeId}/leave-entitlements`));
export const listNzLeaveEvents = async (employeeId) => nzList(await api.get(`${NZ}/employees/${employeeId}/leave-events`));
export const cancelNzLeaveEvent = (id, reason) => api.post(`${NZ}/leave-events/${id}/cancel`, { reason });
export const proposeNzPublicHolidays = (body) => api.post(`${NZ}/public-holidays/propose`, body);
export const listNzPublicHolidayDecisions = async (employeeId) =>
  nzList(await api.get(`${NZ}/employees/${employeeId}/public-holiday-decisions`));
export const updateNzPublicHolidayDecision = (id, body) => api.put(`${NZ}/public-holiday-decisions/${id}`, body);
export const approveNzPublicHolidayDecision = (id) => api.post(`${NZ}/public-holiday-decisions/${id}/approve`, {});
export const listNzGrossEarnings = async (employeeId) =>
  nzList(await api.get(`${NZ}/employees/${employeeId}/gross-earnings`));
export const listNzFamilyViolenceHolders = async () => nzList(await api.get(`${NZ}/permissions/family-violence`));
export const grantNzFamilyViolenceView = (userId, reason) =>
  api.post(`${NZ}/permissions/family-violence`, { userId, reason });
export const revokeNzFamilyViolenceView = (userId, reason) =>
  api.delete(`${NZ}/permissions/family-violence/${userId}`, { params: { reason } });
// Leave pay, final pay and non-standard payments (P6)
export const calculateNzLeavePay = (eventId, agreement) =>
  api.post(`${NZ}/leave-events/${eventId}/calculate-pay`, agreement ? { agreement } : {});
export const calculateNzPublicHolidayPay = (decisionId, agreement) =>
  api.post(`${NZ}/public-holiday-decisions/${decisionId}/calculate-pay`, agreement ? { agreement } : {});
export const listNzLeavePayCalculations = async (employeeId) =>
  nzList(await api.get(`${NZ}/employees/${employeeId}/leave-pay-calculations`));
export const listNzCashUps = async (employeeId) => nzList(await api.get(`${NZ}/employees/${employeeId}/cash-ups`));
export const requestNzCashUp = (employeeId, body) => api.post(`${NZ}/employees/${employeeId}/cash-ups`, body);
export const approveNzCashUp = (id, agreement) =>
  api.post(`${NZ}/cash-ups/${id}/approve`, agreement ? { agreement } : {});
export const rejectNzCashUp = (id, reason) => api.post(`${NZ}/cash-ups/${id}/reject`, { reason });
export const listNzFinalPayCases = async (employeeId) =>
  nzList(await api.get(`${NZ}/employees/${employeeId}/final-pay-cases`));
export const openNzFinalPayCase = (employeeId, body) => api.post(`${NZ}/employees/${employeeId}/final-pay-cases`, body);
export const getNzFinalPayCase = async (id) => nzOne(await api.get(`${NZ}/final-pay-cases/${id}`));
export const calculateNzFinalPay = (id, agreement) =>
  api.post(`${NZ}/final-pay-cases/${id}/calculate`, agreement ? { agreement } : {});
export const approveNzFinalPay = (id) => api.post(`${NZ}/final-pay-cases/${id}/approve`, {});
export const cancelNzFinalPay = (id, reason) => api.post(`${NZ}/final-pay-cases/${id}/cancel`, { reason });
export const createNzSpecialRun = (body) => api.post(`${NZ}/runs/special`, body);
export const listNzCorrections = async (employeeId) =>
  nzList(await api.get(`${NZ}/corrections`, { params: employeeId ? { employee_id: employeeId } : undefined }));
export const createNzCorrection = (itemId, body) => api.post(`${NZ}/payslips/${itemId}/corrections`, body);
export const approveNzCorrection = (id) => api.post(`${NZ}/corrections/${id}/approve`, {});
export const applyNzCorrection = (id, payDate) => api.post(`${NZ}/corrections/${id}/apply`, { payDate });
export const voidNzCorrection = (id, reason) => api.post(`${NZ}/corrections/${id}/void`, { reason });
export const rehireNz = (employeeId, body) => api.post(`${NZ}/employees/${employeeId}/rehire`, body);
// Payday filing, remittance, run exceptions and the journal (P8). Submission
// is refused server-side until gate G3 certifies the filing schema; only the
// masked JSON preview exists until then.
export const listNzFilings = async (params) => nzList(await api.get(`${NZ}/filings`, { params }));
export const getNzFiling = async (id) => nzOne(await api.get(`${NZ}/filings/${id}`));
export const approveNzFiling = (id) => api.post(`${NZ}/filings/${id}/approve`, {});
export const submitNzFiling = (id) => api.post(`${NZ}/filings/${id}/submit`, {});
export const recordNzFilingResponse = (id, body) => api.post(`${NZ}/filings/${id}/response`, body);
export const listNzRemittances = async (periodStart) =>
  nzList(await api.get(`${NZ}/remittances`, { params: periodStart ? { periodStart } : undefined }));
export const getNzRemittance = async (id) => nzOne(await api.get(`${NZ}/remittances/${id}`));
export const recordNzSettlement = (remittanceId, body) => api.post(`${NZ}/remittances/${remittanceId}/settlements`, body);
export const matchNzSettlement = (id) => api.post(`${NZ}/settlements/${id}/match`, {});
export const reverseNzSettlement = (id, reason) => api.post(`${NZ}/settlements/${id}/reverse`, { reason });
export const listNzRunExceptions = async (runId) => nzList(await api.get(`${NZ}/runs/${runId}/exceptions`));
export const requestNzRunException = (runId, body) => api.post(`${NZ}/runs/${runId}/exceptions`, body);
export const approveNzRunException = (id) => api.post(`${NZ}/run-exceptions/${id}/approve`, {});
export const rejectNzRunException = (id, reason) => api.post(`${NZ}/run-exceptions/${id}/reject`, { reason });
export const getNzRunJournal = async (runId) => nzOne(await api.get(`${NZ}/runs/${runId}/journal`));
export const getNzRunFilingStatus = async (runId) => nzOne(await api.get(`${NZ}/runs/${runId}/filing-status`));
export const rebuildNzRunFiling = async (runId) => nzOne(await api.post(`${NZ}/runs/${runId}/rebuild-filing`));
export const setNzJournalAccounts = (profileId, accounts, reason) =>
  api.put(`${NZ}/employer-profiles/${profileId}/journal-accounts`, { accounts, reason });
// Release gates and parallel cycles (P9). Parallel files carry no identifier:
// the server refuses any IRD-number or bank-account column or value.
export const listNzParallelImports = async () => nzList(await api.get(`${NZ}/parallel-imports`));
export const createNzParallelImport = (body) => api.post(`${NZ}/parallel-imports`, body);
export const getNzParallelImport = async (id) => nzOne(await api.get(`${NZ}/parallel-imports/${id}`));
export const acceptNzParallelImport = (id) => api.post(`${NZ}/parallel-imports/${id}/accept`, {});
export const withdrawNzParallelImport = (id, reason) => api.post(`${NZ}/parallel-imports/${id}/withdraw`, { reason });
export const explainNzParallelDifference = (id, reason) =>
  api.post(`${NZ}/parallel-differences/${id}/explain`, { reason });
export const acceptNzParallelDifference = (id) => api.post(`${NZ}/parallel-differences/${id}/accept`, {});

// ── Mexico — Recibo de nómina v2.0 (docs/mexico/MEXICO_RECIBO_REPORT.md) ──
// The masked recibo view (the same data the PDF draws), the DUPLICADO PDF and
// the pay-history extract. All tenant-scoped on the server.
export const getMxRecibo = (payslipId) => api.get(`/api/payroll/mexico/payslips/${payslipId}/recibo`);
export const getMxPayHistory = (employeeId, start, end) =>
  api.get(`/api/payroll/mexico/employees/${employeeId}/pay-history`, { params: { start, end } });

const mxPdf = async (path, filename) => {
  const token = getAccessToken();
  const res = await fetch(`${API_BASE_URL}${path}`, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
  if (!res.ok) throw new Error("Failed to download the document");
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 100);
};
// Belgium (ZP-BE-ENG-001 Block A4) — routes in backend/app/modules/payroll/be_org_router.py,
// mounted under /api/payroll/belgium. Every route acts on the caller's own
// organisation and answers 404 unless its payroll jurisdiction is Belgium. Versioned writes carry a `reason`;
// four-eyes approvals and the single-use identifier reveal are enforced
// server-side. NISS / BIS / the ONSS number are only ever sent on create;
// responses are masked except the reveal. Payload keys are the backend's
// snake_case field names. Nothing here calculates payroll.
const BE = "/api/payroll/belgium";
const beList = (res) => (Array.isArray(res) ? res : res?.data || []);
const beOne = (res) => res?.data ?? res;
export const getBeOptions = async () => beOne(await api.get(`${BE}/options`));
export const listBeJointCommitteesForOrg = async () => beList(await api.get(`${BE}/joint-committees`));
export const listBeRegistrations = async () => beList(await api.get(`${BE}/employer-registrations`));
export const createBeRegistration = (body) => api.post(`${BE}/employer-registrations`, body);
export const approveBeRegistration = (id) => api.post(`${BE}/employer-registrations/${id}/approve`, {});
export const verifyBeRegistration = (id, outcome, reason) =>
  api.post(`${BE}/employer-registrations/${id}/verify`, { outcome, reason });
export const setBeEmployerOnss = (id, onssNumber) =>
  api.post(`${BE}/employer-registrations/${id}/onss-number`, { onssNumber });
export const listBeUnits = async () => beList(await api.get(`${BE}/establishment-units`));
export const createBeUnit = (body) => api.post(`${BE}/establishment-units`, body);
export const approveBeUnit = (id) => api.post(`${BE}/establishment-units/${id}/approve`, {});
export const listBeWorkerProfiles = async (employeeId) =>
  beList(await api.get(`${BE}/employees/${employeeId}/worker-profiles`));
export const createBeWorkerProfile = (employeeId, body) => api.post(`${BE}/employees/${employeeId}/worker-profiles`, body);
export const approveBeWorkerProfile = (id) => api.post(`${BE}/worker-profiles/${id}/approve`, {});
export const listBeSchedules = async (employeeId) => beList(await api.get(`${BE}/employees/${employeeId}/work-schedules`));
export const createBeSchedule = (employeeId, body) => api.post(`${BE}/employees/${employeeId}/work-schedules`, body);
export const approveBeSchedule = (id) => api.post(`${BE}/work-schedules/${id}/approve`, {});
export const listBeClassifications = async (employeeId) =>
  beList(await api.get(`${BE}/employees/${employeeId}/classifications`));
export const createBeClassification = (employeeId, body) =>
  api.post(`${BE}/employees/${employeeId}/classifications`, body);
export const approveBeClassification = (id) => api.post(`${BE}/classifications/${id}/approve`, {});
export const listBeDeclarations = async (employeeId) => beList(await api.get(`${BE}/employees/${employeeId}/declarations`));
export const createBeDeclaration = (employeeId, body) => api.post(`${BE}/employees/${employeeId}/declarations`, body);
export const approveBeDeclaration = (id) => api.post(`${BE}/declarations/${id}/approve`, {});
export const withdrawBeDeclaration = (id, reason, effectiveTo) =>
  api.post(`${BE}/declarations/${id}/withdraw`, { reason, effectiveTo });
export const listBeIdentifiers = async (employeeId) => beList(await api.get(`${BE}/employees/${employeeId}/identifiers`));
export const createBeIdentifier = (employeeId, identifierType, value) =>
  api.post(`${BE}/employees/${employeeId}/identifiers`, { identifierType, value });
export const requestBeIdentifierReveal = (vaultId, reason) =>
  api.post(`${BE}/identifiers/${vaultId}/reveal-request`, { reason });
export const approveBeIdentifierReveal = (vaultId) => api.post(`${BE}/identifiers/${vaultId}/reveal-approve`, {});
export const revealBeIdentifier = async (vaultId) => beOne(await api.post(`${BE}/identifiers/${vaultId}/reveal`, {}));
export const deleteBeIdentifier = (vaultId, reason) => api.post(`${BE}/identifiers/${vaultId}/delete`, { reason });
export const getBeEmployeeSummary = async (employeeId) => beOne(await api.get(`${BE}/employees/${employeeId}/summary`));
export const listBeAbsenceEpisodes = async (employeeId) =>
  beList(await api.get(`${BE}/employees/${employeeId}/absence-episodes`));
export const createBeAbsenceEpisode = (employeeId, body) => api.post(`${BE}/employees/${employeeId}/absence-episodes`, body);
export const approveBeAbsenceEpisode = (id) => api.post(`${BE}/absence-episodes/${id}/approve`, {});
export const cancelBeAbsenceEpisode = (id, reason) => api.post(`${BE}/absence-episodes/${id}/cancel`, { reason });
export const listBeHolidayCertificates = async (employeeId) =>
  beList(await api.get(`${BE}/employees/${employeeId}/holiday-certificates`));
export const createBeHolidayCertificate = (employeeId, body) =>
  api.post(`${BE}/employees/${employeeId}/holiday-certificates`, body);
export const approveBeHolidayCertificate = (id) => api.post(`${BE}/holiday-certificates/${id}/approve`, {});
export const listBeComponentMappings = async () => beList(await api.get(`${BE}/component-mappings`));
export const createBeComponentMapping = (body) => api.post(`${BE}/component-mappings`, body);
export const approveBeComponentMapping = (id) => api.post(`${BE}/component-mappings/${id}/approve`, {});
export const listBeSubstituteDays = async (year) => beList(await api.get(`${BE}/substitute-days`, { params: { year } }));
export const createBeSubstituteDay = (body) => api.post(`${BE}/substitute-days`, body);
export const getBeRunPreflight = async (runId) => beOne(await api.get(`${BE}/runs/${runId}/preflight`));
export const acknowledgeBeRunException = (runId, body) => api.post(`${BE}/runs/${runId}/exceptions/acknowledge`, body);
// Block J3: several exceptions of one run in one batched write — body { items: [{ employeeId, code }], reason }.
export const acknowledgeBeRunExceptions = (runId, body) =>
  api.post(`${BE}/runs/${runId}/exceptions/acknowledge-bulk`, body);
export const createBeCorrection = (payslipItemId, body) => api.post(`${BE}/payslips/${payslipItemId}/corrections`, body);
export const getBePaymentPreview = async (runId) => beOne(await api.get(`${BE}/runs/${runId}/payment-preview`));
export const listBePaymentBatches = async (runId) => beList(await api.get(`${BE}/payment-batches`, { params: { runId } }));
export const createBePaymentBatch = (runId, body) => api.post(`${BE}/runs/${runId}/payment-batches`, body);
export const approveBePaymentBatch = (batchId) => api.post(`${BE}/payment-batches/${batchId}/approve`, {});
export const submitBePaymentBatch = (batchId) => api.post(`${BE}/payment-batches/${batchId}/submit`, {});
export const recordBePaymentBankResult = (batchId, outcome) =>
  api.post(`${BE}/payment-batches/${batchId}/bank-result`, { outcome });
export const reconcileBePaymentBatch = (batchId) => api.post(`${BE}/payment-batches/${batchId}/reconcile`, {});
export const downloadBePaymentFile = async (batchId) => {
  const token = getAccessToken();
  const res = await fetch(`${API_BASE_URL}${BE}/payment-batches/${batchId}/file`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) throw new Error("The payment file is released only after a second person approves the batch.");
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `be-payment-${batchId}.xml`;
  a.click();
  URL.revokeObjectURL(url);
};
export const resolveBeClassification = async (employeeId, payDate, extra = {}) =>
  beOne(await api.post(`${BE}/classification/resolve`, { employeeId, payDate, ...extra }));
// Block C1 — filings (Dimona, DmfA, FinProf, Belcotax), obligations, calendar,
// exception queue. Builders are idempotent server-side; transmission is refused
// until gate G3 (D9): submissions and responses are recorded by hand.
export const listBeFilings = async (params = {}) => beList(await api.get(`${BE}/filings`, { params }));
export const getBeFiling = async (id) => beOne(await api.get(`${BE}/filings/${id}`));
export const getBeEmployeeCopy = async (id) => beOne(await api.get(`${BE}/filings/${id}/employee-copy`));
export const buildBeDimonaEvents = (employeeId, body = {}) => api.post(`${BE}/dimona/events`, { employeeId, ...body });
export const buildBeDmfa = (quarter, legalEntityId = null) =>
  api.post(`${BE}/dmfa/quarters/${encodeURIComponent(quarter)}/build`, { legalEntityId });
export const buildBeWithholding = (period, legalEntityId = null) =>
  api.post(`${BE}/withholding-obligations/${encodeURIComponent(period)}/build`, { legalEntityId });
export const buildBeBelcotax = (incomeYear, legalEntityId = null) =>
  api.post(`${BE}/belcotax/${incomeYear}/build`, { legalEntityId });
export const validateBeFiling = (id, submissionDate) => api.post(`${BE}/filings/${id}/validate`, { submissionDate });
export const approveBeFiling = (id) => api.post(`${BE}/filings/${id}/approve`, {});
export const transmitBeFiling = (id) => api.post(`${BE}/filings/${id}/transmit`, {});
export const recordBeFilingSubmission = (id, body) => api.post(`${BE}/filings/${id}/submission`, body);
export const recordBeFilingResponse = (id, body) => api.post(`${BE}/filings/${id}/response`, body);
export const cancelBeFiling = (id, reason) => api.post(`${BE}/filings/${id}/cancel`, { reason });
export const listBeObligations = async (openOnly = false) =>
  beList(await api.get(`${BE}/obligations`, { params: { open_only: openOnly } }));
export const recordBeOnssAdvance = (body) => api.post(`${BE}/obligations/onss-advances`, body);
export const recordBeObligationPayment = (id, body) => api.post(`${BE}/obligations/${id}/payments`, body);
export const reconcileBeObligation = (id) => api.post(`${BE}/obligations/${id}/reconcile`, {});
export const listBeVariances = async () => beList(await api.get(`${BE}/variances`));
export const resolveBeVariance = (id, resolution) => api.post(`${BE}/variances/${id}/resolve`, { resolution });
export const listBeFilingCalendar = async (year) => beList(await api.get(`${BE}/filing-calendar`, { params: { year } }));
export const listBeFilingExceptions = async () => beList(await api.get(`${BE}/filing-exceptions`));
// Block C2 — parallel cycles (gate G4); no identifier may appear in the file.
export const listBeParallelImports = async () => beList(await api.get(`${BE}/parallel-imports`));
export const createBeParallelImport = (body) => api.post(`${BE}/parallel-imports`, body);
export const getBeParallelImport = async (id) => beOne(await api.get(`${BE}/parallel-imports/${id}`));
export const acceptBeParallelImport = (id) => api.post(`${BE}/parallel-imports/${id}/accept`, {});
export const withdrawBeParallelImport = (id, reason) => api.post(`${BE}/parallel-imports/${id}/withdraw`, { reason });
export const explainBeParallelDifference = (id, reason) =>
  api.post(`${BE}/parallel-differences/${id}/explain`, { reason });
export const acceptBeParallelDifference = (id) => api.post(`${BE}/parallel-differences/${id}/accept`, {});

// Poland (ZP-PL-ENG-001) — routes in backend/app/modules/payroll/pl_org_router.py,
// mounted under /api/payroll/poland. Every route acts on the caller's own
// organisation and answers 404 unless its payroll jurisdiction is Poland.
// Versioned writes carry a `reason`; four-eyes approvals and the single-use
// identifier reveal are enforced server-side. PESEL / NIP / NRS are only ever
// sent on create; responses are masked except the reveal. Payload keys are the
// backend's snake_case field names.
const PL = "/api/payroll/poland";
const plList = (res) => (Array.isArray(res) ? res : res?.data || []);
const plOne = (res) => res?.data ?? res;
export const getPlSummary = async () => plOne(await api.get(`${PL}/summary`));
export const listPlRegistrations = async () => plList(await api.get(`${PL}/employer-registrations`));
export const createPlRegistration = (body) => api.post(`${PL}/employer-registrations`, body);
export const approvePlRegistration = (id) => api.post(`${PL}/employer-registrations/${id}/approve`, {});
export const verifyPlRegistration = (id, outcome, reason) =>
  api.post(`${PL}/employer-registrations/${id}/verify`, { outcome, reason });
export const setPlEmployerNrs = (id, nrs) => api.post(`${PL}/employer-registrations/${id}/nrs`, { nrs });
export const listPlWorkerProfiles = async (employeeId) =>
  plList(await api.get(`${PL}/employees/${employeeId}/worker-profiles`));
export const createPlWorkerProfile = (employeeId, body) => api.post(`${PL}/employees/${employeeId}/worker-profiles`, body);
export const approvePlWorkerProfile = (id) => api.post(`${PL}/worker-profiles/${id}/approve`, {});
export const listPlStatements = async (employeeId) => plList(await api.get(`${PL}/employees/${employeeId}/statements`));
export const createPlStatement = (employeeId, body) => api.post(`${PL}/employees/${employeeId}/statements`, body);
export const approvePlStatement = (id) => api.post(`${PL}/statements/${id}/approve`, {});
export const withdrawPlStatement = (id, reason, effectiveTo) =>
  api.post(`${PL}/statements/${id}/withdraw`, { reason, effectiveTo });
export const listPlPpk = async (employeeId) => plList(await api.get(`${PL}/employees/${employeeId}/ppk`));
export const createPlPpk = (employeeId, body) => api.post(`${PL}/employees/${employeeId}/ppk`, body);
export const approvePlPpk = (id) => api.post(`${PL}/ppk/${id}/approve`, {});
export const listPlPpkReenrolmentDue = async (on) => plList(await api.get(`${PL}/ppk/reenrolment-due`, { params: { on } }));
export const listPlEpisodes = async (employeeId) =>
  plList(await api.get(`${PL}/employees/${employeeId}/incapacity-episodes`));
export const createPlEpisode = (employeeId, body) => api.post(`${PL}/employees/${employeeId}/incapacity-episodes`, body);
export const approvePlEpisode = (id) => api.post(`${PL}/incapacity-episodes/${id}/approve`, {});
export const cancelPlEpisode = (id, reason) => api.post(`${PL}/incapacity-episodes/${id}/cancel`, { reason });
export const listPlIdentifiers = async (employeeId) => plList(await api.get(`${PL}/employees/${employeeId}/identifiers`));
export const createPlIdentifier = (employeeId, identifierType, value) =>
  api.post(`${PL}/employees/${employeeId}/identifiers`, { identifierType, value });
export const requestPlIdentifierReveal = (vaultId, reason) =>
  api.post(`${PL}/identifiers/${vaultId}/reveal-request`, { reason });
export const approvePlIdentifierReveal = (vaultId) => api.post(`${PL}/identifiers/${vaultId}/reveal-approve`, {});
export const revealPlIdentifier = async (vaultId) => plOne(await api.post(`${PL}/identifiers/${vaultId}/reveal`, {}));
export const deletePlIdentifier = (vaultId, reason) => api.post(`${PL}/identifiers/${vaultId}/delete`, { reason });
export const getPlAnnualCap = async (employeeId, year) =>
  plOne(await api.get(`${PL}/employees/${employeeId}/annual-cap`, { params: { year } }));
export const getPlLeaveEntitlement = async (employeeId, asOf) =>
  plOne(await api.get(`${PL}/employees/${employeeId}/leave-entitlement`, { params: { asOf } }));
export const getPlRunPreflight = async (runId) => plList(await api.get(`${PL}/runs/${runId}/preflight`));
// Poland Phase 8 — filing payloads (no live transport, PL-021), settlements, journal.
export const listPlFilings = async (params = {}) => plList(await api.get(`${PL}/filings`, { params }));
export const getPlFiling = async (id) => plOne(await api.get(`${PL}/filings/${id}`));
export const rebuildPlRunFilings = async (runId) => plList(await api.post(`${PL}/filings/rebuild/${runId}`, {}));
export const buildPlAnnualFilings = async (year, legalEntityId) =>
  plList(await api.post(`${PL}/filings/annual`, { year, legalEntityId }));
export const buildPlRegistrationFiling = (body) => api.post(`${PL}/filings/registration`, body);
export const approvePlFiling = (id) => api.post(`${PL}/filings/${id}/approve`, {});
export const recordPlFilingSubmission = (id, submissionRef) => api.post(`${PL}/filings/${id}/submission`, { submissionRef });
export const recordPlFilingResponse = (id, body) => api.post(`${PL}/filings/${id}/response`, body);
export const listPlSettlements = async (params = {}) => plList(await api.get(`${PL}/settlements`, { params }));
export const recordPlSettlementPayment = (id, body) => api.post(`${PL}/settlements/${id}/payments`, body);
export const reconcilePlSettlement = async (id) => plOne(await api.post(`${PL}/settlements/${id}/reconcile`, {}));
export const listPlVariances = async (params = {}) => plList(await api.get(`${PL}/variances`, { params }));
export const resolvePlVariance = (id, reason) => api.post(`${PL}/variances/${id}/resolve`, { reason });
export const getPlRunJournal = async (runId) => plOne(await api.get(`${PL}/runs/${runId}/journal`));
// Poland Phase 9 — parallel payroll cycles (gate G6, AC-PL-03).
export const listPlParallelImports = async () => plList(await api.get(`${PL}/parallel-imports`));
export const createPlParallelImport = (body) => api.post(`${PL}/parallel-imports`, body);
export const getPlParallelImport = async (id) => plOne(await api.get(`${PL}/parallel-imports/${id}`));
export const acceptPlParallelImport = (id) => api.post(`${PL}/parallel-imports/${id}/accept`, {});
export const withdrawPlParallelImport = (id, reason) => api.post(`${PL}/parallel-imports/${id}/withdraw`, { reason });
export const explainPlParallelDifference = (id, reason) =>
  api.post(`${PL}/parallel-differences/${id}/explain`, { reason });
export const acceptPlParallelDifference = (id) => api.post(`${PL}/parallel-differences/${id}/accept`, {});

export const downloadMxReciboDuplicate = (payslipId) =>
  mxPdf(`/api/payroll/mexico/payslips/${payslipId}/recibo/duplicate`, `recibo-${payslipId}-duplicado.pdf`);
export const downloadMxPayHistory = (employeeId, start, end) =>
  mxPdf(`/api/payroll/mexico/employees/${employeeId}/pay-history?start=${encodeURIComponent(start)}&end=${encodeURIComponent(end)}&format=pdf`,
    `historial-${employeeId}.pdf`);

// ── Malaysia (ZP-MY-ENG-001 Phase 8b) — organisation statutory setup ──────
// Every route lives in my_org_router (/api/payroll/malaysia); 404 unless the
// organisation's payroll jurisdiction is Malaysia. Versioned records are captured as
// DRAFT and count only after a second user approves them; identifiers go to
// the encrypted vault and come back masked.
const MYP = "/api/payroll/malaysia";
const myList = (res) => (Array.isArray(res) ? res : res?.data || []);
const myOne = (res) => res?.data ?? res;
export const getMySummary = async () => myOne(await api.get(`${MYP}/summary`));
export const listMyRegistrations = async () => myList(await api.get(`${MYP}/employer-registrations`));
export const createMyRegistration = (body) => api.post(`${MYP}/employer-registrations`, body);
export const approveMyRegistration = (id) => api.post(`${MYP}/employer-registrations/${id}/approve`, {});
export const verifyMyRegistration = (id, outcome, reason) =>
  api.post(`${MYP}/employer-registrations/${id}/verify`, { outcome, reason });
export const listMyWorkerProfiles = async (employeeId) =>
  myList(await api.get(`${MYP}/employees/${employeeId}/worker-profiles`));
export const createMyWorkerProfile = (employeeId, body) => api.post(`${MYP}/employees/${employeeId}/worker-profiles`, body);
export const approveMyWorkerProfile = (id) => api.post(`${MYP}/worker-profiles/${id}/approve`, {});
export const listMyAssignments = async (employeeId) =>
  myList(await api.get(`${MYP}/employees/${employeeId}/work-assignments`));
export const createMyAssignment = (employeeId, body) => api.post(`${MYP}/employees/${employeeId}/work-assignments`, body);
export const approveMyAssignment = (id) => api.post(`${MYP}/work-assignments/${id}/approve`, {});
export const listMyDeclarations = async (employeeId) =>
  myList(await api.get(`${MYP}/employees/${employeeId}/declarations`));
export const createMyDeclaration = (employeeId, body) => api.post(`${MYP}/employees/${employeeId}/declarations`, body);
export const approveMyDeclaration = (id) => api.post(`${MYP}/declarations/${id}/approve`, {});
export const withdrawMyDeclaration = (id, reason, effectiveTo) =>
  api.post(`${MYP}/declarations/${id}/withdraw`, { reason, effectiveTo });
export const listMyIdentifiers = async (employeeId) => myList(await api.get(`${MYP}/employees/${employeeId}/identifiers`));
export const createMyIdentifier = (employeeId, identifierType, value) =>
  api.post(`${MYP}/employees/${employeeId}/identifiers`, { identifierType, value });
export const requestMyIdentifierReveal = (vaultId, reason) =>
  api.post(`${MYP}/identifiers/${vaultId}/reveal-request`, { reason });
export const approveMyIdentifierReveal = (vaultId) => api.post(`${MYP}/identifiers/${vaultId}/reveal-approve`, {});
export const revealMyIdentifier = async (vaultId) => myOne(await api.post(`${MYP}/identifiers/${vaultId}/reveal`, {}));
export const deleteMyIdentifier = (vaultId, reason) => api.post(`${MYP}/identifiers/${vaultId}/delete`, { reason });
export const getMyLeaveEntitlement = async (employeeId, asOf) =>
  myOne(await api.get(`${MYP}/employees/${employeeId}/leave-entitlement`, { params: { asOf } }));
export const getMyHolidays = async (employeeId, year) =>
  myOne(await api.get(`${MYP}/employees/${employeeId}/holidays`, { params: { year } }));
export const listMyEmployerEvents = async (employeeId) =>
  myList(await api.get(`${MYP}/employees/${employeeId}/employer-events`));
export const createMyEmployerEvent = (employeeId, body) => api.post(`${MYP}/employees/${employeeId}/employer-events`, body);
export const submitMyEmployerEvent = (id, submittedOn, receiptRef, evidenceRef) =>
  api.post(`${MYP}/employer-events/${id}/submitted`, { submittedOn, receiptRef, evidenceRef });
export const cancelMyEmployerEvent = (id, reason) => api.post(`${MYP}/employer-events/${id}/cancel`, { reason });
export const openMyClearanceHold = (eventId, openedOn, reason) =>
  api.post(`${MYP}/employer-events/${eventId}/clearance-hold`, { openedOn, reason });
export const requestMyHoldRelease = (holdId, releaseReference, evidenceRef) =>
  api.post(`${MYP}/clearance-holds/${holdId}/release-request`, { releaseReference, evidenceRef });
export const approveMyHoldRelease = (holdId) => api.post(`${MYP}/clearance-holds/${holdId}/release-approve`, {});
export const getMyEmployeeSummary = async (employeeId) => myOne(await api.get(`${MYP}/employees/${employeeId}/summary`));
export const getMyRunPreflight = async (runId) => myList(await api.get(`${MYP}/runs/${runId}/preflight`));
// Phase 9 — filings, settlements, reconciliation, journal (no live transport, D-5).
export const listMyFilings = async (params = {}) => myList(await api.get(`${MYP}/filings`, { params }));
export const getMyFiling = async (id) => myOne(await api.get(`${MYP}/filings/${id}`));
export const rebuildMyRunFilings = async (runId) => myList(await api.post(`${MYP}/filings/rebuild/${runId}`, {}));
export const buildMyAnnualFilings = async (year, legalEntityId) =>
  myList(await api.post(`${MYP}/filings/annual`, { year, legalEntityId }));
export const buildMyEventFiling = (eventId) => api.post(`${MYP}/employer-events/${eventId}/filing`, {});
export const approveMyFiling = (id) => api.post(`${MYP}/filings/${id}/approve`, {});
export const recordMyFilingSubmission = (id, submissionRef) =>
  api.post(`${MYP}/filings/${id}/submission`, { submissionRef });
export const recordMyFilingResponse = (id, body) => api.post(`${MYP}/filings/${id}/response`, body);
export const listMySettlements = async (params = {}) => myList(await api.get(`${MYP}/settlements`, { params }));
export const recordMySettlementPayment = (id, body) => api.post(`${MYP}/settlements/${id}/payments`, body);
export const reconcileMySettlement = async (id) => myOne(await api.post(`${MYP}/settlements/${id}/reconcile`, {}));
export const listMyVariances = async (params = {}) => myList(await api.get(`${MYP}/variances`, { params }));
export const resolveMyVariance = (id, reason) => api.post(`${MYP}/variances/${id}/resolve`, { reason });
export const getMyRunJournal = async (runId) => myOne(await api.get(`${MYP}/runs/${runId}/journal`));
// Phase 10 — parallel payroll cycles (gate G5).
export const listMyParallelImports = async () => myList(await api.get(`${MYP}/parallel-imports`));
export const createMyParallelImport = (body) => api.post(`${MYP}/parallel-imports`, body);
export const getMyParallelImport = async (id) => myOne(await api.get(`${MYP}/parallel-imports/${id}`));
export const acceptMyParallelImport = (id) => api.post(`${MYP}/parallel-imports/${id}/accept`, {});
export const withdrawMyParallelImport = (id, reason) => api.post(`${MYP}/parallel-imports/${id}/withdraw`, { reason });
export const explainMyParallelDifference = (id, reason) =>
  api.post(`${MYP}/parallel-differences/${id}/explain`, { reason });
export const acceptMyParallelDifference = (id) => api.post(`${MYP}/parallel-differences/${id}/accept`, {});


// Overtime the attendance shows for a range, with each day/week's approval state.
export const getOvertime = async (startDate, endDate) => {
  return await api.get("/api/payroll/overtime", { params: { startDate, endDate } });
};

// decisions: [{ employeeId, unit: "day"|"week", key: "YYYY-MM-DD", action: "approve"|"reject", overtimeMinutes }]
export const decideOvertime = async (decisions, note) => {
  return await api.post("/api/payroll/overtime/decisions", { decisions, ...(note ? { note } : {}) });
};

// Short days review (attendance phase 3): days worked below the category minimum hours, with the choice for each.
export const getShortDays = async (startDate, endDate) => {
  return await api.get("/api/payroll/attendance/short-days", { params: { startDate, endDate } });
};

// decisions: [{ employeeId, date: "YYYY-MM-DD", choice: "full"|"half"|"unpaid"|null }]; reason is optional.
export const decideShortDays = async (decisions, reason) => {
  return await api.post("/api/payroll/attendance/short-days/decisions", { decisions, ...(reason ? { reason } : {}) });
};

// South Africa statutory reports (2026/27 specimen pack, Categories A and B). Monthly forms take the calendar
// year and month; the panel maps the SARS tax-year month (March - February) to it.
export const generateZaEmp201 = async (payload) => {
  return await api.post("/api/payroll/south-africa/reports/emp201", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};

// EMP501 interim or annual (from the template) for a SARS tax year (2027 = March 2026 - February 2027).
export const generateZaEmp501 = async (payload) => {
  return await api.post("/api/payroll/south-africa/reports/emp501", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
  });
};

// IRP5 / IT3(a) for one employee and SARS tax year; the EMP601 / EMP701 register for a tax year.
// Belgium statutory forms (Categories A and B, 2026 specimen pack; 2026-12-31).
export const generateBeWhtRegister = async ({ reportTemplateId, year, month }) =>
  await api.post("/api/payroll/belgium/forms/wht-register", { report_template_id: reportTemplateId, year, month });
export const generateBe274 = async ({ reportTemplateId, year, month }) =>
  await api.post("/api/payroll/belgium/forms/274", { report_template_id: reportTemplateId, year, month });
export const generateBeOnssEmployee = async ({ reportTemplateId, year, month }) =>
  await api.post("/api/payroll/belgium/forms/onss-employee", { report_template_id: reportTemplateId, year, month });
export const generateBeOnssEmployer = async ({ reportTemplateId, year, month }) =>
  await api.post("/api/payroll/belgium/forms/onss-employer", { report_template_id: reportTemplateId, year, month });
export const generateBeSpecialContributions = async ({ reportTemplateId, year, month }) =>
  await api.post("/api/payroll/belgium/forms/special-contributions", { report_template_id: reportTemplateId, year, month });
export const generateBeDmfa = async ({ reportTemplateId, year, quarter }) =>
  await api.post("/api/payroll/belgium/forms/dmfa", { report_template_id: reportTemplateId, year, quarter });
export const generateBeOnssPayment = async ({ reportTemplateId, year, quarter }) =>
  await api.post("/api/payroll/belgium/forms/onss-payment", { report_template_id: reportTemplateId, year, quarter });
export const generateBe32510 = async ({ reportTemplateId, year }) =>
  await api.post("/api/payroll/belgium/forms/325-10", { report_template_id: reportTemplateId, year });
export const generateBeHolidayContribution = async ({ reportTemplateId, year }) =>
  await api.post("/api/payroll/belgium/forms/holiday-contribution", { report_template_id: reportTemplateId, year });
export const generateBe28110 = async ({ reportTemplateId, employeeId, taxYear }) =>
  await api.post("/api/payroll/belgium/forms/281-10", {
    report_template_id: reportTemplateId, employee_id: employeeId, financial_year: taxYear,
  });
export const generateZaIrp5 = async ({ reportTemplateId, employeeId, taxYear }) =>
  await api.post("/api/payroll/south-africa/reports/irp5", {
    report_template_id: reportTemplateId, employee_id: employeeId, financial_year: taxYear,
  });
export const generateZaEmp601701 = async (payload) => {
  return await api.post("/api/payroll/south-africa/reports/emp601-701", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
  });
};

// UIF monthly declaration and UI-19 starters / leavers for a calendar month.
export const generateZaUifDeclaration = async (payload) => {
  return await api.post("/api/payroll/south-africa/reports/uif-declaration", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};
export const generateZaUi19 = async (payload) => {
  return await api.post("/api/payroll/south-africa/reports/ui19", {
    report_template_id: payload.reportTemplateId,
    year: payload.year,
    month: payload.month,
  });
};
