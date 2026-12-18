import { exportToCsv, exportToExcel, exportToPdf } from "../../../utils/exportTable";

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

export function downloadGeneratedReportAs(generatedReport, format = "pdf") {
  const { columns, rows } = buildReportTable(generatedReport);
  const filenameBase = reportFilenameBase(generatedReport);
  if (format === "csv") return exportToCsv(columns, rows, `${filenameBase}.csv`);
  if (format === "xlsx") return exportToExcel(columns, rows, `${filenameBase}.xlsx`);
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
};

const SECTION_TITLES = {
  deducteeRows: "Deductee details", monthly: "Month-by-month TDS", deposits: "Tax deposited",
  challans: "Challans", reconciliationMonths: "Reconciliation by month", annexure: "Annual salary annexure (Q4)",
};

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
  };
  const sections = Object.entries(sources)
    .filter(([, rows]) => Array.isArray(rows) && rows.length > 0)
    .map(([key, rows]) => ({ key, title: SECTION_TITLES[key], columns: toColumns(SECTION_COLUMNS[key]), rows }));
  const partB = first.partB
    ? Object.entries(first.partB).map(([item, value]) => ({ item, value }))
    : null;
  return {
    sections,
    partB,
    partBNotRecorded: (rendered.employees || []).length > 0 && "partA" in first && !first.partB,
    validation: rendered.validation || [],
    notes: rendered.notes || [],
  };
}

export function downloadReportSectionAs(generatedReport, section, format = "csv") {
  const filename = `${reportFilenameBase(generatedReport)}_${section.key}`;
  if (format === "xlsx") return exportToExcel(section.columns, section.rows, `${filename}.xlsx`);
  return exportToCsv(section.columns, section.rows, `${filename}.csv`);
}
