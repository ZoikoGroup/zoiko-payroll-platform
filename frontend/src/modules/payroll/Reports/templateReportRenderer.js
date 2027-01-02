import { exportToCsv, exportToExcel, exportToPdf } from "../../../utils/exportTable";
import { downloadIndiaFormPdf } from "../../../service/payrollService";

// Renders a GeneratedReport API response (backend's frozen rendered_data
// snapshot — see service.generate_report_from_template) into the
// {columns, rows} shape exportTable.js already knows how to export as
// CSV/Excel/PDF. Never recomputes a single value — every number here is
// exactly what the backend resolved from real PayslipItem/PayrollRun data
// and stored at generation time, which is also why this file never calls
// fetchTaxSlabs/getContributionColumns or does arithmetic on payslip
// fields the way the retired pdfGenerators.js report functions did.
export function buildReportTable(generatedReport) {
  const rendered = generatedReport?.renderedData || {};
  const templateSnapshot = rendered.templateSnapshot || { components: [] };
  // AGGREGATE reports (e.g. Form 138, an EPS/FPS-style employer summary)
  // have no per-employee dimension at all — every one of their fields is
  // resolved once at the employer/run level (see generate_report_from_template:
  // any field with dataSourceKind PAYROLL_RUN/EMPLOYER_PROFILE, or a
  // PAYSLIP_ITEM field with aggregation SUM_RUN, is written to
  // rendered_data.employer, never to rendered_data.employees). Treating
  // rendered_data.employees ([] in that case) as "the table" produced a
  // real bug: the export showed column headers with zero rows, even
  // though the actual employer name / aggregated totals were sitting
  // right there in rendered_data.employer the whole time.
  const isAggregate = generatedReport?.documentScope !== "PER_EMPLOYEE";

  const columns = [];
  if (!isAggregate) {
    columns.push({ key: "employeeName", label: "Employee", fieldType: "text", accessor: (row) => row.employeeName });
  }
  templateSnapshot.components.forEach((component) => {
    (component.fields || []).forEach((field) => {
      columns.push({
        key: field.fieldKey,
        label: field.label,
        fieldType: field.type || "text",
        // PER_EMPLOYEE rows nest resolved values under `.values`; the
        // single synthetic AGGREGATE row (rendered_data.employer) is flat.
        accessor: isAggregate ? (row) => row[field.fieldKey] : (row) => row.values?.[field.fieldKey],
      });
    });
  });

  const rows = isAggregate ? [rendered.employer || {}] : (rendered.employees || []);

  return {
    columns,
    rows,
    employer: rendered.employer || {},
    period: rendered.period || {},
    totals: rendered.totals || {},
  };
}

function reportFilenameBase(generatedReport) {
  const name = (generatedReport?.reportType || "report").replace(/[^a-z0-9]+/gi, "_");
  const period = (generatedReport?.reportingPeriod || "").replace(/[^a-z0-9]+/gi, "_");
  return [name, period].filter(Boolean).join("_") || `report_${generatedReport?.id || ""}`;
}

// Reports with a form-style PDF built by the backend (india_form_pdf.INDIA_FORM_TYPES,
// uk_ca_form_pdf.FORMS). For these, "PDF" means the form itself; the plain
// table export below only lists the template's fields.
export const INDIA_FORM_TYPES = ["FORM_122", "FORM_123", "FORM_124", "FORM_130", "FORM_138"];
export const UK_CA_FORM_TYPES = ["P45", "P60", "UK_P11D", "UK_P32", "FPS", "EPS", "UK_PAYE_PAYMENT", "UK_PENSION_AE",
  "UK_STATUTORY_PAY_RECORDS",   // Bug 33 (2027-01-01): its records print on a form PDF
  "T4", "CA_T4_SUMMARY", "RL1", "ROE", "PD7A", "CA_RQ_RETURN", "CA_RL1_SUMMARY", "CA_CPP_EI_RECON", "CA_T4A",
  "CA_T4A_SUMMARY", "CA_TD1_COMBINED",
  // Canada declarations (Bugs 34/35/39/41, 2027-01-01): what is on the employee record, on a form PDF.
  "CA_TD1", "CA_TD1_PROVINCIAL", "QC_TP1015_3", "CA_TD1X", "CA_CPT30", "CA_ADDITIONAL_TAX",
  // Australia specimen pack, Categories A and B (2026-12-24).
  "STP", "AU_STP_UPDATE", "AU_STP_FINALISATION", "AU_BAS", "AU_PAYROLL_TAX_RETURN", "AU_PAYDAY_SUPER", "SUPERSTREAM",
  "AU_SG_EXCEPTIONS", "AU_INCOME_STATEMENT", "AU_TFN_DECLARATION",
  // United States specimen pack, Category A (2026-12-24).
  "941", "US_941_SCHEDULE_B", "US_944_943_CHECK", "940", "US_STATE_WH_RETURN", "US_STATE_WH_ANNUAL", "US_LOCAL_EIT_RETURN",
  "US_LOCAL_EIT_ANNUAL", "W2", "W3", "W2C", "W3C", "W4",
  // Caribbean specimen packs, Categories A and B (2026-12-27).
  "DO_IR4", "DO_IR3", "IR13", "DO_IR17", "DO_TSS_SUIR", "DO_TSS_PAYMENT",
  "BB_A47_001", "BB_TAMIS_MONTHLY_PAYE", "BB_ANNUAL_PAYE_RETURN", "BB_NIS_EARNINGS_SCHEDULE",
  "BS_C10", "BS_NIB_ANNUAL_STATEMENT", "BS_NIB_ARREARS", "BS_WAGE_REGISTER",
  "KY_PENSION_SUBMISSION", "KY_PENSION_EVENTS", "KY_PENSION_RECON", "KY_HEALTH_REGISTER", "KY_HEALTH_PREMIUM",
  // Caribbean reports 2, Categories A and B (2026-12-28).
  "PR_499R1A", "PR_499R1B", "PR_499R3", "PR_941", "PR_940", "PR_W2PR",
  "TT_MONTHLY_RETURN", "TT_PAYE_ANNUAL_RETURN", "TD4", "TT_NIBTT_DATA", "TT_NIS_REMITTANCE",
  "JM_S01", "JM_S02", "JM_C7", "JM_NHT", "JM_NIS_HISTORY", "JM_HEART",
  "GY_FORM_5", "GY_FORM_2", "GY_NIS_SCHEDULE", "GY_NIS_F200F6", "GY_NIS_F200F3",
  // South Africa specimen pack 2026/27, Categories A and B (2026-12-30).
  "ZA_EMP201", "ZA_EMP501_INTERIM", "ZA_EMP501_ANNUAL", "ZA_IRP5", "ZA_EMP601_701",
  "ZA_UIF_DECLARATION", "ZA_UI19",
  // Belgium specimen pack 2026, Categories A and B (2026-12-31).
  "BE_WHT_REGISTER", "BE_274", "BE_281_10", "BE_325_10", "BE_ONSS_EMPLOYEE", "BE_ONSS_EMPLOYER", "BE_DMFA",
  "BE_ONSS_PAYMENT", "BE_HOLIDAY_CONTRIBUTION", "BE_SPECIAL_CONTRIBUTIONS",
  // New Zealand, Ireland, Hong Kong and UAE specimen packs 2026, Categories A and B (2027-01-01).
  "NZ_EMPLOYMENT_INFORMATION", "NZ_IR348", "NZ_IR349", "NZ_IR346K", "NZ_KIWISAVER_RECON", "NZ_ACC_EARNINGS",
  "IE_PAYROLL_SUBMISSION", "IE_REVENUE_STATEMENT_MONTHLY", "IE_PRSI_SCHEDULE", "IE_MFF_SCHEDULE", "IE_EDS",
  "HK_BIR56A", "HK_IR56B", "HK_IR56E", "HK_IR56F", "HK_IR56G", "HK_IR56M", "HK_EMPF_REMITTANCE", "HK_MPF_ENROLMENT",
  "HK_MPF_TERMINATION", "AE_GPSSA_PENSION", "AE_HEALTH_REGISTER"];

export function formPdfRegion(generatedReport) {
  const type = generatedReport?.reportType;
  if (INDIA_FORM_TYPES.includes(type)) return "india";
  if (UK_CA_FORM_TYPES.includes(type)) return "uk-ca";
  return null;
}

export async function downloadFormPdf(generatedReport) {
  const type = generatedReport.reportType;
  const name = [type.replace("FORM_", "form-"), generatedReport.reportingYear,
                type === "FORM_138" ? generatedReport.reportingPeriod : null].filter(Boolean).join("-");
  return downloadIndiaFormPdf(generatedReport.id, `${name}.pdf`, formPdfRegion(generatedReport));
}

export const NO_FIELDS_MESSAGE =
  "This report's template has no fields, so there is nothing to download. Ask a Super Admin to add fields to the template (as a new version), then generate the report again.";

export function downloadGeneratedReportAs(generatedReport, format = "pdf") {
  const { columns, rows } = buildReportTable(generatedReport);
  // Never hand out a blank file: a template without fields has no columns.
  if (!columns.length) throw new Error(NO_FIELDS_MESSAGE);
  const filenameBase = reportFilenameBase(generatedReport);
  if (format === "csv") return exportToCsv(columns, rows, `${filenameBase}.csv`);
  if (format === "xlsx") return exportToExcel(columns, rows, `${filenameBase}.xlsx`);
  const isAggregate = generatedReport?.documentScope !== "PER_EMPLOYEE";
  if (isAggregate) {
    // One employer-level record: printed down the page as label / value,
    // not as a single row as wide as the template.
    const record = rows[0] || {};
    const pairs = columns.map((c) => {
      const raw = typeof c.accessor === "function" ? c.accessor(record) : record[c.key];
      return { label: c.label, value: raw === null || raw === undefined || raw === "" ? "—" : raw };
    });
    return exportToPdf(generatedReport?.reportType || "Report",
      [{ key: "label", label: "Field" }, { key: "value", label: "Value" }], pairs, `${filenameBase}.pdf`);
  }
  return exportToPdf(generatedReport?.reportType || "Report", columns, rows, `${filenameBase}.pdf`);
}

// Detail sections some generators add next to the template fields (India
// Forms 130/138: deductee rows, month-by-month TDS, challans, reconciliation,
// the Q4 salary annexure, Part B). Same rule as buildReportTable: every value
// is read from rendered_data exactly as the backend stored it.
const SECTION_COLUMNS = {
  deducteeRows: [
    ["employeeName", "Employee", "text"], ["pan", "PAN", "text"], ["month", "Month", "text"],
    ["deductionDate", "Deduction date", "text"], ["amountPaid", "Amount paid", "currency"],
    ["tds", "TDS", "currency"], ["surcharge", "Surcharge", "currency"], ["cess", "Cess", "currency"],
  ],
  monthly: [
    ["month", "Month", "text"], ["grossPay", "Gross", "currency"], ["tds", "TDS", "currency"],
    ["surcharge", "Surcharge", "currency"], ["cess", "Cess", "currency"],
  ],
  deposits: [
    ["month", "Month", "text"], ["tds", "TDS deducted", "currency"], ["covered", "Deposited (this employee)", "currency"],
    ["status", "Status", "text"], ["dueDate", "Due date", "text"],
  ],
  challans: [
    ["month", "Month", "text"], ["bsrCode", "BSR code", "text"], ["challanSerial", "Challan serial", "text"],
    ["depositDate", "Deposit date", "text"], ["cin", "CIN", "text"], ["taxAmount", "Amount", "currency"],
    ["status", "Status", "text"],
  ],
  reconciliationMonths: [
    ["month", "Month", "text"], ["employeeRowsTds", "TDS (employee rows)", "currency"],
    ["ledgerTdsDeducted", "TDS (ledger)", "currency"], ["deposited", "Deposited", "currency"],
    ["outstanding", "Outstanding", "currency"], ["status", "Status", "text"], ["dueDate", "Due date", "text"],
  ],
  annexure: [
    ["employeeName", "Employee", "text"], ["pan", "PAN", "text"], ["grossPay", "Gross", "currency"],
    ["tds", "TDS", "currency"], ["surcharge", "Surcharge", "currency"], ["cess", "Cess", "currency"],
  ],
  quarters: [
    ["quarter", "Quarter", "text"], ["months", "Months", "text"], ["form138ReceiptNo", "Form 138 receipt no.", "text"],
    ["amountPaid", "Amount paid / credited", "currency"], ["tdsDeducted", "Tax deducted", "currency"],
    ["tdsDeposited", "Tax deposited", "currency"],
  ],
  challanWise: [
    ["month", "Month of deduction", "text"], ["depositDate", "Date of deposit", "text"], ["bsrCode", "BSR code", "text"],
    ["challanSerial", "Challan serial no.", "text"], ["taxDeposited", "Tax deposited", "currency"],
  ],
  deducteeSummary: [
    ["employeeName", "Name of employee", "text"], ["pan", "PAN", "text"], ["employeeCode", "Emp. ID", "text"],
    ["amountPaid", "Amount paid / credited", "currency"], ["tds", "Tax deducted", "currency"],
    ["surcharge", "Surcharge", "currency"], ["cess", "Cess", "currency"],
  ],
  benefits: [
    ["benefitType", "Nature of perquisite", "text"], ["description", "Details", "text"],
    ["taxableValue", "Chargeable to tax", "currency"], ["exemptValue", "Exempt value", "currency"],
    ["taxability", "Taxability", "text"], ["valuationDate", "Valuation date", "text"],
  ],
  partBLines: [
    ["no", "No.", "text"], ["particulars", "Particulars", "text"], ["amount", "Amount", "currency"],
  ],
  incomeDetails: [
    ["no", "No.", "text"], ["particulars", "Particulars", "text"], ["value", "Amount", "currency"],
  ],
  perquisiteRows: [
    ["no", "No.", "text"], ["nature", "Nature of perquisite", "text"], ["valueAsPerRules", "Value as per rules", "currency"],
    ["amountRecovered", "Amount recovered from employee", "currency"], ["chargeable", "Amount chargeable to tax", "currency"],
    ["details", "Details", "text"],
  ],
  claimRows: [
    ["no", "No.", "text"], ["nature", "Nature of claim", "text"], ["declared", "Amount declared", "currency"],
    ["allowed", "Amount allowed", "currency"], ["detail", "Details", "text"], ["evidence", "Evidence", "text"],
  ],
  chapterViaBreakup: [
    ["section", "Section", "text"], ["description", "Description", "text"], ["declared", "Declared", "currency"],
    ["allowed", "Allowed", "currency"], ["status", "Status", "text"],
  ],
  claims: [
    ["claimType", "Nature of claim", "text"], ["claimedAmount", "Amount declared", "currency"],
    ["approvedAmount", "Amount allowed", "currency"], ["evidenceReference", "Evidence submitted", "text"],
    ["status", "Status", "text"], ["rejectionReason", "Reason", "text"],
  ],
};

const SECTION_TITLES = {
  deducteeSummary: "Deductee-wise breakup (Annexure I)", deducteeRows: "Deductee details (per payslip)",
  quarters: "Summary of amount paid and tax deducted (quarter-wise)", challanWise: "Tax deposited (challan-wise)",
  monthly: "Month-by-month TDS", deposits: "Tax deposited by month",
  challans: "Challans", reconciliationMonths: "Reconciliation by month", annexure: "Annual salary annexure (Q4)",
  benefits: "Perquisites and benefits", claims: "Particulars of claims",
  partBLines: "Part B — details of salary paid and tax deducted",
  incomeDetails: "Income and tax details from the previous employer",
  perquisiteRows: "Value of perquisites (as per the prescribed rules)",
  claimRows: "Particulars of claims", chapterViaBreakup: "Chapter VI-A deductions — breakup",
};

// Identification details and single-record blocks the India generators store
// next to the template fields (addresses, Employee ID, certificate number,
// Form 122 particulars, Form 123 salary summary) — shown exactly as stored.
const DETAIL_LABELS = {
  certificateNo: "Certificate no.", employerAddress: "Employer address", deductorCategory: "Category of deductor",
  employeeCode: "Employee ID", designation: "Designation", employeeAddress: "Employee address",
  dateOfJoining: "Date of joining", declarationDate: "Date of declaration", uan: "UAN",
  periodWithEmployer: "Period with employer", taxRegime: "Tax regime", citTdsAddress: "CIT (TDS) address",
  signatoryName: "Authorised signatory", signatoryDesignation: "Signatory designation", signatoryPlace: "Place",
  taxDepositedInWords: "Tax deposited (in words)", totalTdsInWords: "Total tax deducted (in words)",
  originalReceiptNo: "Receipt no. of original statement", originalFilingDate: "Original statement filed on",
};
const BLOCKS = [
  ["previousEmployer", "Particulars of the previous employer", {
    name: ["Name of employer", "text"], tan: ["TAN", "text"], address: ["Address", "text"],
    period: ["Period of employment", "text"],
  }],
  ["declaration", "Previous employer and other income (Form 122)", {
    priorEmployerSalary: ["Salary from previous employer", "currency"],
    priorEmployerTdsDeducted: ["TDS by previous employer", "currency"],
    otherIncome: ["Other income", "currency"], housePropertyLoss: ["Loss from house property", "currency"],
    netOtherIncomeForTds: ["Net amount used for TDS", "currency"], version: ["Declaration version", "text"],
    taxRegime: ["Tax regime", "text"], approvedAt: ["Approved on", "text"],
  }],
  ["payrollImpact", "Impact on current payroll", {
    incomeAddedToProjection: ["Income added to the TDS projection", "currency"],
    tdsCreditGiven: ["TDS already deducted (credit given)", "currency"],
  }],
  ["salarySummary", "Salary paid or payable during the year", {
    salaryExcludingPerquisites: ["Gross salary (excluding perquisites)", "currency"],
    perquisites: ["Value of perquisites", "currency"], profitsInLieu: ["Profits in lieu of salary", "currency"],
    totalGrossSalary: ["Total gross salary", "currency"],
  }],
  ["perquisiteTotals", "Total value of perquisites", {
    valueAsPerRules: ["Value as per rules", "currency"], amountRecovered: ["Amount recovered from employee", "currency"],
    chargeable: ["Chargeable to tax", "currency"],
  }],
  ["profitsInLieu", "Profits in lieu of salary", {
    amount: ["Amount", "currency"], details: ["Details", "text"],
  }],
  ["landlord", "House rent — landlord", {
    name: ["Name of landlord", "text"], pan: ["PAN of landlord", "text"], address: ["Address", "text"],
    rentPerMonth: ["Rent per month", "currency"],
  }],
  ["lender", "Housing loan — lender", {
    name: ["Name of lender", "text"], pan: ["PAN of lender", "text"], address: ["Address", "text"],
  }],
  ["subtotal80c", "Section 80C (limit ₹1,50,000)", {
    declared: ["Declared", "currency"], allowed: ["Allowed", "currency"],
  }],
  ["chapterViaTotals", "Total Chapter VI-A deductions", {
    declared: ["Declared", "currency"], allowed: ["Allowed", "currency"],
  }],
];

function toColumns(spec) {
  return spec.map(([key, label, fieldType]) => ({ key, label, fieldType, accessor: (row) => row[key] }));
}

export function buildReportSections(generatedReport) {
  const rendered = generatedReport?.renderedData || {};
  const first = (rendered.employees || [])[0] || {};
  const sources = {
    deducteeRows: rendered.deducteeRows,
    monthly: first.partA?.monthly,
    deposits: first.partA?.deposits,
    challans: rendered.challans,
    reconciliationMonths: rendered.reconciliation?.months,
    annexure: rendered.annexure,
    deducteeSummary: rendered.deducteeSummary,
    quarters: first.partA?.quarters,
    challanWise: first.partA?.challans,
    benefits: first.benefits,
    claims: first.claims,
    // Line 12 (PF transferred) is a Yes/No text, every other line an amount.
    incomeDetails: first.incomeDetails?.map((l) => ({ ...l, value: l.text !== undefined ? l.text : l.amount })),
    perquisiteRows: first.perquisiteRows,
    claimRows: first.claimRows,
    // Section 9's per-section rows are indented under their total.
    partBLines: first.partBLines?.map((l) => (l.sub ? { ...l, no: "", particulars: `   ${l.particulars}` } : l)),
    chapterViaBreakup: first.chapterViaBreakup,
  };
  const order = ["deducteeSummary", "deducteeRows", "quarters", "challanWise", "monthly", "deposits", "partBLines", "challans",
                 "reconciliationMonths", "annexure", "incomeDetails", "perquisiteRows", "benefits",
                 "claimRows", "chapterViaBreakup", "claims"];
  const sections = order.map((key) => [key, sources[key]])
    .filter(([, rows]) => Array.isArray(rows) && rows.length > 0)
    .map(([key, rows]) => ({ key, title: SECTION_TITLES[key], columns: toColumns(SECTION_COLUMNS[key]), rows }));
  // Reports made before the 18-line Part B keep their original key/value list.
  const partB = first.partB && !first.partBLines
    ? Object.entries(first.partB).map(([item, value]) => ({ item, value }))
    : null;
  const detailSource = rendered.details || first.details || {};
  const details = Object.entries(DETAIL_LABELS)
    .filter(([key]) => key in detailSource)
    .map(([key, label]) => ({ key, label, value: detailSource[key] }));
  const recon = rendered.reconciliation;
  if (recon && "matchStatus" in recon) {
    details.push({ key: "matchStatus", label: "Reconciliation", value: recon.matchStatus === "MATCHED" ? "Matched" : "Not matched" });
    details.push({ key: "interestFeePaid", label: "Interest / late fee paid", type: "currency",
                   value: (recon.interestPaid || 0) + (recon.feePaid || 0) });
  }
  const blocks = BLOCKS.filter(([key]) => first[key])
    .map(([key, title, fields]) => ({
      key, title,
      rows: Object.entries(fields).filter(([f]) => f in first[key])
        .map(([f, [label, type]]) => ({ key: f, label, type, value: first[key][f] })),
    }));
  // UK / Canada certificates (P45, P60, T4, RL-1, ROE) describe their own
  // details and sections, in the order of the official form.
  (rendered.formDetails || []).forEach((d) => details.push({ key: d.key, label: d.label, type: d.type, value: d.value }));
  const textNotes = [];
  (rendered.formSections || []).forEach((s) => {
    if (s.kind === "text") {
      textNotes.push(`${s.title}: ${s.text}`);
    } else if (s.kind === "rows") {
      blocks.push({ key: s.key, title: s.title, rows: s.rows || [] });
    } else if (Array.isArray(s.rows) && s.rows.length > 0) {
      sections.push({ key: s.key, title: s.title, columns: toColumns(s.columns || []), rows: s.rows, note: s.note });
    }
  });
  return {
    sections,
    details,
    blocks,
    partB,
    partBNotRecorded: (rendered.employees || []).length > 0 && "partA" in first && !first.partB,
    validation: rendered.validation || [],
    notes: [...(rendered.notes || []), ...textNotes],
  };
}

export function downloadReportSectionAs(generatedReport, section, format = "csv") {
  const filename = `${reportFilenameBase(generatedReport)}_${section.key}`;
  if (format === "xlsx") return exportToExcel(section.columns, section.rows, `${filename}.xlsx`);
  return exportToCsv(section.columns, section.rows, `${filename}.csv`);
}
