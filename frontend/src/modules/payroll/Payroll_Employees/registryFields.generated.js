// GENERATED from backend/app/modules/payroll/declared_profiles.py - do not edit.
// Regenerate: python backend/scripts/export_declared_fields_js.py
// Facts declared here become DRAFT statutory profiles (a different user approves) - see declared_profiles.py.
export const REGISTRY_FIELD_SPECS = {
  JP: [
    { key: "jp_residency_status", label: "Tax residency", type: "select", upper: true, choices: ["RESIDENT", "NON_RESIDENT"] },
    { key: "jp_declaration_class", label: "Withholding declaration class", type: "select", upper: true, choices: ["PRIMARY", "SECONDARY"] },
    { key: "jp_dependants_count", label: "Dependants (withholding)", type: "text", pattern: /^[0-7]$/, error: "Dependants must be a whole number 0 to 7 (8 or more is not supported: spec gap)." },
    { key: "jp_health_eligible", label: "Health insurance eligible", type: "select", upper: true, choices: ["YES", "NO"] },
    { key: "jp_pension_eligible", label: "Pension insurance eligible", type: "select", upper: true, choices: ["YES", "NO"] },
    { key: "jp_smr_health_grade", label: "SMR health grade", type: "text", pattern: /^\d{1,3}$/, error: "SMR grade must be a whole number." },
    { key: "jp_smr_pension_grade", label: "SMR pension grade", type: "text", pattern: /^\d{1,3}$/, error: "SMR grade must be a whole number." },
    { key: "jp_care_state", label: "Care insurance", type: "select", upper: true, choices: ["NOT_COVERED", "COVERED", "EXEMPT"], note: "Empty means no care-insurance charge: set COVERED for employees aged 40 to 64." },
    { key: "jp_child_support_state", label: "Child support contribution", type: "select", upper: true, choices: ["COVERED", "EXEMPT"] },
  ],
  MX: [
    { key: "mx_daily_salary", label: "Daily salary (MXN)", type: "text", pattern: /^\d{1,9}(\.\d{1,2})?$/, error: "Daily salary must be an amount in MXN." },
    { key: "mx_seniority_date", label: "Seniority date", type: "date", pattern: /^\d{4}-\d{2}-\d{2}$/, error: "mx_seniority_date must be YYYY-MM-DD." },
    { key: "mx_work_state", label: "Work state", type: "select", upper: true, choices: ["AGU", "BCN", "BCS", "CAM", "CHP", "CHH", "CDMX", "COA", "COL", "DUR", "GUA", "GRO", "HID", "JAL", "MEX", "MIC", "MOR", "NAY", "NLE", "OAX", "PUE", "QUE", "ROO", "SLP", "SIN", "SON", "TAB", "TAM", "TLA", "VER", "YUC", "ZAC"], note: "Only CDMX has income-tax-on-payroll (ISN) content today; other states block." },
    { key: "mx_work_municipality", label: "Work municipality", type: "text" },
    { key: "mx_pay_frequency_code", label: "Pay frequency code (SAT)", type: "select", upper: true, choices: ["02", "04", "05", "10"], note: "Only mapped codes are listed; 01 Diario is an open decision (D-02)." },
    { key: "mx_salary_type", label: "Salary type", type: "select", upper: true, choices: ["FIXED", "VARIABLE", "MIXED"], note: "Anything other than FIXED also needs an opening balance." },
  ],
  NZ: [
    { key: "nz_tax_code", label: "Tax code", type: "select", upper: true, choices: ["M", "ME", "M SL", "ME SL", "SB", "S", "SH", "ST", "SA", "SB SL", "S SL", "SH SL", "ST SL", "SA SL", "ND", "STC"], error: "Tax code is not a supported New Zealand code." },
    { key: "nz_tax_code_source", label: "Tax code source", type: "select", upper: true, choices: ["IR330_DECLARATION", "IRD_NOTICE", "NO_NOTIFICATION"] },
    { key: "nz_ird_number_state", label: "IRD number state", type: "select", upper: true, choices: ["PENDING", "MISSING", "INVALID"], note: "The IRD number itself is held only in the encrypted IRD vault; set VALID in the employee's New Zealand panel after storing it." },
    { key: "nz_pay_frequency", label: "Pay frequency", type: "select", upper: true, choices: ["WEEKLY", "FORTNIGHTLY", "FOUR_WEEKLY", "MONTHLY"] },
    { key: "nz_kiwisaver_state", label: "KiwiSaver membership", type: "select", upper: true, choices: ["NOT_MEMBER", "CONTRIBUTING", "OPTED_OUT", "SAVINGS_SUSPENSION", "NOT_ELIGIBLE"] },
    { key: "nz_kiwisaver_employee_rate", label: "KiwiSaver employee rate (%)", type: "text", pattern: /^\d{1,2}(\.\d{1,2})?$/, error: "KiwiSaver employee rate must be a percentage such as 3.5." },
  ],
};
