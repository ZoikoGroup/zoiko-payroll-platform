import React, { useEffect, useMemo, useRef, useState, useCallback } from "react";
import { Users, UserPlus, Upload, Download, RefreshCw, List, Search, Filter, X, Send, Inbox } from "lucide-react";
import { useSearchParams } from "react-router-dom";
import { useToast } from "../ToastContext";
import { getEmployees, getPayrollReadiness, bulkDeleteEmployees, getFormSubmissions, DEPARTMENTS, EMPLOYEE_STATUSES } from "../../../service/payrollService";
import { getCurrencyForJurisdiction, getCountryNameFromCode } from "../../../utils/currency";
import CountrySelect from "../../../components/jurisdiction/CountrySelect";
import { usePayrollSetup } from "../PayrollSetupContext";
import { useEntitledCountries, toEmployeeCountryCode } from "../EntitledCountriesContext";
import * as XLSX from "xlsx";
import EmployeeTable from "./EmployeeTable";
import EmployeeForm from "./EmployeeForm";
import EmployeeDetailPanel from "./EmployeeDetailPanel";
import EmployeeBulkImportModal from "./EmployeeBulkImportModal";
import { complianceColumnHeader, exportComplianceSpecs } from "./countryFieldSpecs";
import EmployeeBulkEditPanel from "./EmployeeBulkEditPanel";
import PlanLimitMessage, { isPlanLimitError } from "../../../components/PlanLimitMessage";
import SendTemplateBuilder from "./SendTemplateBuilder";
import SubmissionsReviewPanel from "./SubmissionsReviewPanel";
import { useSearchInput } from "../../../utils/useSearchInput";

const tabs = [
  { id: "list",        label: "Employee List", icon: List },
  { id: "add",         label: "Add Employee",  icon: UserPlus },
];

// Toolbar entries that open a workflow — highlighted while open, the same way
// the List/Add tabs are (previously only those two ever showed as active).
const toolbarButtonClass = (active, hoverText) =>
  `flex items-center gap-1.5 rounded-[12px] px-3.5 py-2 text-[13px] font-semibold transition-all duration-200 ${
    active ? "bg-primary/10 text-primary" : `text-foreground-muted hover:bg-background dark:hover:bg-surface-muted ${hoverText}`
  }`;

export default function EmployeeListPage() {
  const { addToast } = useToast();
  const [activeTab, setActiveTab] = useState("list");
  const [employees, setEmployees] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  // No plan yet (or a cancelled one): shown with a "Choose a plan" link.
  const [planError, setPlanError] = useState(null);
  const [search, setSearch, query] = useSearchInput();
  const [department, setDepartment] = useState("");
  const [status, setStatus] = useState("");
  // "" = all of the org's chosen jurisdictions. The employees API has no
  // country filter, so this narrows the fetched list in the browser.
  const [jurisdiction, setJurisdiction] = useState("");
  const [selectedEmployee, setSelectedEmployee] = useState(null);
  // Deep link from a run's preflight / readiness "Fill in": /payroll/employees?employee=<id> opens that employee's detail panel.
  const [searchParams] = useSearchParams();
  const deepLinkedId = searchParams.get("employee");
  const focusField = searchParams.get("focus");        // which section/field the readiness "Fill in" wants opened
  const [selectedIds, setSelectedIds] = useState(new Set());
  const [deleting, setDeleting] = useState(false);
  const [pendingSubmissionCount, setPendingSubmissionCount] = useState(0);

  // Sourced from the shared, once-per-session PayrollSetupContext instead of
  // an independent fetchComplianceData() call on this page's own mount.
  const { company } = usePayrollSetup();
  const currencyInfo = useMemo(() => {
    if (!company) return null;
    return getCurrencyForJurisdiction(company.jurisdictionCountry) || getCurrencyForJurisdiction(company.jurisdiction_country);
  }, [company]);
  // New employees default to the org's PRIMARY entitled country; the
  // company jurisdiction is only the fallback until entitlements load.
  const { primaryEmployeeCode, entitledEmployeeCodes } = useEntitledCountries();
  const defaultCountryCode =
    primaryEmployeeCode || toEmployeeCountryCode(company?.jurisdictionCountry || company?.jurisdiction_country) || "";
  // The org's default country: its currencyInfo above (and any currency
  // override) applies to employees there; others use their own currency.
  const orgCountryCode = toEmployeeCountryCode(company?.jurisdictionCountry || company?.jurisdiction_country) || "";

  // Jurisdiction filter: options are the org's plan-chosen (ACTIVE)
  // jurisdictions; only shown when there is more than one to choose from.
  const jurisdictionOptions = useMemo(
    () => Array.from(new Set((entitledEmployeeCodes || []).filter(Boolean))),
    [entitledEmployeeCodes],
  );
  const showJurisdictionFilter = jurisdictionOptions.length > 1;
  // A blank employee country means the organization's own country — the
  // company jurisdiction first, as the server roster, Attendance, Leave and
  // the payroll run all resolve it (service._resolve_org_country).
  const employeeJurisdiction = useCallback(
    (emp) => toEmployeeCountryCode(emp?.countryCode || emp?.country_code || orgCountryCode || defaultCountryCode),
    [orgCountryCode, defaultCountryCode],
  );
  const visibleEmployees = useMemo(
    () => (jurisdiction ? employees.filter((e) => employeeJurisdiction(e) === jurisdiction) : employees),
    [employees, jurisdiction, employeeJurisdiction],
  );
  // Never keep hidden employees selected — bulk delete / update / send
  // template act on selectedIds.
  useEffect(() => {
    if (!jurisdiction) return;
    const visibleIds = new Set(visibleEmployees.map((e) => e.id));
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setSelectedIds((prev) => {
      const next = new Set([...prev].filter((id) => visibleIds.has(id)));
      return next.size === prev.size ? prev : next;
    });
  }, [jurisdiction, visibleEmployees]);
  // Drop a stale filter if the org's jurisdictions change.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (jurisdiction && !jurisdictionOptions.includes(jurisdiction)) setJurisdiction("");
  }, [jurisdiction, jurisdictionOptions]);
  const jurisdictionName = jurisdiction ? getCountryNameFromCode(jurisdiction) || jurisdiction : "";

  const refreshPendingSubmissionCount = useCallback(() => {
    getFormSubmissions("pending").then((rows) => setPendingSubmissionCount(rows.length)).catch(() => {});
  }, []);

  useEffect(() => {
    refreshPendingSubmissionCount();
  }, [refreshPendingSubmissionCount]);

  // "Missing payroll data": employee-level readiness findings for this month, per country present in the list. Informational:
  // a failed lookup just shows no badge. Never blocks the page.
  const [missingById, setMissingById] = useState({});
  const countriesKey = useMemo(
    () => [...new Set((employees || []).map((e) => e?.countryCode || e?.country_code).filter(Boolean))].sort().join(","),
    [employees],
  );
  useEffect(() => {
    if (!countriesKey) return undefined;
    let cancelled = false;
    const now = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    const periodStart = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-01`;
    const periodEnd = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(new Date(now.getFullYear(), now.getMonth() + 1, 0).getDate())}`;
    Promise.all(countriesKey.split(",").map((country) =>
      getPayrollReadiness({ country, periodStart, periodEnd }).catch(() => null))).then((results) => {
      if (cancelled) return;
      const map = {};
      results.forEach((r) => (r?.employees || []).forEach((f) => {
        // A warning (e.g. France: no personal PAS rate, so the statutory grid applies) never blocks payroll, so it is not "missing data".
        if (f.severity === "warning") return;
        (map[f.employeeId] = map[f.employeeId] || []).push({ label: f.label, reason: f.reason, fix: f.fix });
      }));
      setMissingById(map);
    });
    return () => { cancelled = true; };
  }, [countriesKey]);

  useEffect(() => {
    if (!deepLinkedId || !employees?.length) return;
    const match = employees.find((e) => String(e.id) === String(deepLinkedId));
    // eslint-disable-next-line react-hooks/set-state-in-effect -- one-shot selection once the list has loaded
    if (match) setSelectedEmployee((cur) => (cur?.id === match.id ? cur : match));
  }, [deepLinkedId, employees]);

  const requestRef = useRef(0);   // ignore a slower, older response
  const loadEmployees = useCallback(async () => {
    const requestId = ++requestRef.current;
    const latest = () => requestId === requestRef.current;
    setLoading(true);
    setLoadError("");
    setPlanError(null);
    try {
      const data = await getEmployees({ search: query, department, status }, { throwOnError: true });
      if (latest()) setEmployees(data?.items || data || []);
    } catch (err) {
      if (!latest()) return;
      if (isPlanLimitError(err)) setPlanError(err);
      else setLoadError(err.message || "Could not load employees. Please try again.");
    } finally {
      if (latest()) setLoading(false);
    }
  }, [query, department, status]);

  // eslint-disable-next-line react-hooks/set-state-in-effect -- loads on open and on every filter change
  useEffect(() => { loadEmployees(); }, [loadEmployees]);

  useEffect(() => {
    // Refetch on tab focus too — this page has no polling, so an employee
    // added/edited from another tab would otherwise stay stale here until a
    // manual reload.
    window.addEventListener("focus", loadEmployees);
    return () => window.removeEventListener("focus", loadEmployees);
  }, [loadEmployees]);

  function handleEmployeeUpdated(updated) {
    setEmployees((prev) => prev.map((e) => (e.id === updated.id ? updated : e)));
    setSelectedEmployee(updated);
  }

  function handleEmployeeDeleted(id) {
    setEmployees((prev) => prev.filter((e) => e.id !== id));
    setSelectedEmployee(null);
  }

  function handleEmployeeCreated(created) {
    setEmployees((prev) => [created, ...prev]);
    setActiveTab("list");
  }

  function handleEmployeesBulkImported(createdList) {
    setEmployees((prev) => [...createdList, ...prev]);
    setActiveTab("list");
  }

  function handleEmployeesBulkUpdated(updatedList) {
    const updatedMap = new Map(updatedList.map((e) => [e.id, e]));
    setEmployees((prev) => prev.map((e) => updatedMap.get(e.id) || e));
    if (selectedEmployee && updatedMap.has(selectedEmployee.id)) {
      setSelectedEmployee(updatedMap.get(selectedEmployee.id));
    }
    // Stay on the Update Employees result screen; its Done button returns
    // to the list (switching here unmounted the result before it showed).
  }

  function handleExportEmployees() {
    if (visibleEmployees.length === 0) {
      addToast?.("No employees to export.", "error");
      return;
    }
    // Deduplicate employees by ID to prevent duplicate rows in the export
    const uniqueEmployees = Array.from(
      new Map(visibleEmployees.map((emp) => [emp.id, emp])).values()
    );
    // Statutory columns only for the countries being exported (each column still named "Label (CC)").
    const specs = exportComplianceSpecs(uniqueEmployees.map((emp) => toEmployeeCountryCode(emp.countryCode || defaultCountryCode)));
    const rows = uniqueEmployees.map((emp) => {
      const row = {
        "Employee ID": emp.employeeCode || "",
        "Employee Name": emp.name || "",
        "Email": emp.email || "",
        "Phone": emp.phone || "",
        "Department": emp.department || "",
        "Designation": emp.designation || "",
        "Employment Type": emp.employmentType || "",
        "Status": emp.status || "",
        "Date of Joining (YYYY-MM-DD)": emp.dateOfJoining || "",
        "Date of Birth (YYYY-MM-DD)": emp.dateOfBirth || "",
        "CTC": emp.ctc || "",
        "Bank Name": emp.bankName || "",
        "Bank Account Number": emp.bankAccountNumber || "",
        "Account Holder Name": emp.accountHolderName || "",
        "Bank Branch": emp.bankBranch || "",
        "Country": emp.countryCode || defaultCountryCode,
        "IFSC Code": emp.ifscCode || "",
        "PAN Number": emp.panNumber || "",
        "UAN": emp.uan || "",
      };
      for (const spec of specs) {
        // Date of birth is the employee's own column ("Date of Birth" above); HK / ZA declare it as a statutory column
        // too, so it is not written twice (a re-import would fill it from two columns).
        if (spec.key === "date_of_birth") continue;
        row[complianceColumnHeader(spec)] = (emp.complianceFields || {})[spec.key] || "";
      }
      return row;
    });
    // Collect all unique headers from ALL rows (not just rows[0]) so no
    // compliance column is dropped when the first employee lacks a field
    // that a later employee has.
    const allHeaders = new Set();
    rows.forEach((row) => Object.keys(row).forEach((k) => allHeaders.add(k)));
    const headers = Array.from(allHeaders);
    const ws = XLSX.utils.json_to_sheet(rows, { header: headers });
    ws["!cols"] = headers.map((h) => ({ wch: Math.max(h.length, 18) }));
    const wb = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(wb, ws, "Employees");
    const dateStamp = new Date().toISOString().slice(0, 10);
    const scope = jurisdiction ? `${jurisdiction.toLowerCase()}_` : "";
    XLSX.writeFile(wb, `employees_export_${scope}${dateStamp}.xlsx`);
    addToast?.(`Exported ${rows.length} employee(s).`, "success");
  }

  async function handleBulkDelete() {
    if (selectedIds.size === 0) return;
    if (!window.confirm(`Delete ${selectedIds.size} employee${selectedIds.size > 1 ? "s" : ""}?`)) return;
    setDeleting(true);
    try {
      const res = await bulkDeleteEmployees([...selectedIds]);
      const deletedSet = new Set(res.deleted || []);
      setEmployees((prev) => prev.filter((e) => !deletedSet.has(e.id)));
      setSelectedIds(new Set());
      if (selectedEmployee && deletedSet.has(selectedEmployee.id)) {
        setSelectedEmployee(null);
      }
      const deletedCount = (res.deleted || []).length;
      const failedCount = (res.failed || []).length;
      if (deletedCount > 0 && failedCount === 0) {
        addToast?.(`${deletedCount} employee${deletedCount > 1 ? "s" : ""} deleted.`, "success");
      } else if (deletedCount > 0 && failedCount > 0) {
        addToast?.(`${deletedCount} deleted, ${failedCount} skipped (${res.failed.map((f) => f.reason).join("; ")})`, "warning");
      } else if (failedCount > 0) {
        addToast?.(`Could not delete: ${res.failed.map((f) => f.reason).join("; ")}`, "error");
      }
    } catch (err) {
      addToast?.(err.message || "Delete failed.", "error");
    } finally {
      setDeleting(false);
    }
  }

  return (
    <div className="bg-background min-h-screen p-6 lg:p-8">
      <div className="mx-auto max-w-6xl">
        <div className="mb-6">
          <h1 className="text-[28px] font-extrabold tracking-tight text-foreground">Payroll Employees</h1>
          <p className="text-[13px] font-medium text-foreground-muted mt-1">Manage employee records used in payroll processing.</p>
        </div>

        <div className="flex flex-wrap items-center gap-1.5 bg-surface border border-border rounded-[16px] p-1.5 mb-6 shadow-[0_1px_3px_rgba(0,0,0,0.04)]">
          {tabs.map((t) => (
            <button
              key={t.id}
              onClick={() => setActiveTab(t.id)}
              aria-pressed={activeTab === t.id}
              className={`flex items-center gap-1.5 px-4 py-2 text-[13px] font-semibold rounded-[12px] transition-all duration-200 ${
                activeTab === t.id ? "bg-primary/10 text-primary" : "text-foreground-muted hover:text-foreground hover:bg-background dark:hover:bg-surface-muted"
              }`}
            >
              <t.icon size={15} />
              {t.label}
            </button>
          ))}

          <div className="hidden sm:block h-6 w-px bg-border mx-1" />

          <button
            onClick={() => setActiveTab("bulk-import")}
            aria-pressed={activeTab === "bulk-import"}
            className={toolbarButtonClass(activeTab === "bulk-import", "hover:text-primary")}
          >
            <Upload size={15} />
            Import
          </button>
          <button
            onClick={() => setActiveTab("bulk-update")}
            aria-pressed={activeTab === "bulk-update"}
            className={toolbarButtonClass(activeTab === "bulk-update", "hover:text-category-teal")}
          >
            <RefreshCw size={15} />
            Update Employees
          </button>
          <button
            onClick={() => setActiveTab("send-template")}
            aria-pressed={activeTab === "send-template"}
            className={toolbarButtonClass(activeTab === "send-template", "hover:text-primary")}
          >
            <Send size={15} />
            Send Template
          </button>
          <button
            onClick={() => setActiveTab("review-submissions")}
            aria-pressed={activeTab === "review-submissions"}
            className={`relative ${toolbarButtonClass(activeTab === "review-submissions", "hover:text-warning")}`}
          >
            <Inbox size={15} />
            Review Submissions
            {pendingSubmissionCount > 0 && (
              <span className="absolute -top-1 -right-1 flex items-center justify-center min-w-[18px] h-[18px] rounded-full bg-warning text-white text-[10px] font-bold px-1">
                {pendingSubmissionCount}
              </span>
            )}
          </button>
          <button
            onClick={handleExportEmployees}
            className="flex items-center gap-1.5 rounded-[12px] px-3.5 py-2 text-[13px] font-semibold text-foreground-muted transition-all duration-200 hover:bg-background dark:hover:bg-surface-muted hover:text-info"
          >
            <Download size={15} />
            Export
          </button>
        </div>

        {activeTab === "list" && (
          <>
            <div className="bg-surface border border-border rounded-[18px] p-4 shadow-[0_1px_3px_rgba(0,0,0,0.04)] mb-5">
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
                <div className="relative flex-1">
                  <Search size={15} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-foreground-muted" />
                  <input
                    type="text"
                    placeholder="Search by name, ID, or email…"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    className="w-full rounded-[12px] border border-border bg-background pl-9 pr-3.5 py-2.5 text-[13px] text-foreground placeholder:text-foreground-muted focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/20 transition-all duration-200 sm:max-w-xs"
                  />
                </div>
                {showJurisdictionFilter && (
                  <CountrySelect
                    value={jurisdiction || "ALL"}
                    onChange={(v) => setJurisdiction(v === "ALL" ? "" : v)}
                    ariaLabel="Jurisdiction"
                    testId="employees-jurisdiction-filter"
                    className="sm:w-56"
                    buttonClassName="rounded-[12px] text-[13px]"
                    options={[
                      { value: "ALL", label: "All jurisdictions" },
                      ...jurisdictionOptions.map((code) => ({
                        value: code, code, label: getCountryNameFromCode(code) || code,
                      })),
                    ]}
                  />
                )}
                <select
                  value={department}
                  onChange={(e) => setDepartment(e.target.value)}
                  className="rounded-[12px] border border-border bg-background px-3.5 py-2.5 text-[13px] text-foreground focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/20 transition-all duration-200"
                >
                  <option value="">All departments</option>
                  {DEPARTMENTS.map((d) => (
                    <option key={d} value={d}>{d}</option>
                  ))}
                </select>
                <select
                  value={status}
                  onChange={(e) => setStatus(e.target.value)}
                  className="rounded-[12px] border border-border bg-background px-3.5 py-2.5 text-[13px] text-foreground focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/20 transition-all duration-200"
                >
                  <option value="">All statuses</option>
                  {EMPLOYEE_STATUSES.map((s) => (
                    <option key={s} value={s}>{s}</option>
                  ))}
                </select>
                {(search || department || status || jurisdiction) && (
                  <button
                    onClick={() => { setSearch(""); setDepartment(""); setStatus(""); setJurisdiction(""); }}
                    className="text-[13px] font-semibold text-foreground-muted hover:text-primary transition-colors duration-200 px-2"
                  >
                    <X size={14} className="inline mr-1" />
                    Clear
                  </button>
                )}
              </div>
            </div>

            {planError && <PlanLimitMessage error={planError} className="mb-4" />}

            {loadError && (
              <div className="mb-4 rounded-[12px] bg-error/10 px-4 py-3 text-[13px] text-error border border-error/20">
                {loadError}
              </div>
            )}

            <div>
              {selectedIds.size > 0 && (
                <div className="mb-3 flex items-center gap-3 bg-surface border border-border rounded-[12px] px-4 py-3 shadow-[0_1px_3px_rgba(0,0,0,0.04)]">
                  <span className="text-[13px] font-semibold text-foreground">{selectedIds.size} selected</span>
                  <button
                    onClick={handleBulkDelete}
                    disabled={deleting}
                    className="bg-error rounded-[12px] px-4 py-2 text-[13px] font-bold text-white transition-all duration-200 hover:bg-error shadow-[0_2px_8px_rgba(255,110,134,0.3)] disabled:opacity-60"
                  >
                    {deleting ? "Deleting…" : "Delete selected"}
                  </button>
                </div>
              )}
              <EmployeeTable
                employees={visibleEmployees}
                loading={loading}
                onRowClick={setSelectedEmployee}
                selectedEmployeeId={selectedEmployee?.id}
                selectedIds={selectedIds}
                onSelectionChange={setSelectedIds}
                currencyInfo={currencyInfo}
                orgCountryCode={orgCountryCode}
                missingById={missingById}
              />
            </div>

            {selectedEmployee && (
              <EmployeeDetailPanel
                employee={selectedEmployee}
                onClose={() => setSelectedEmployee(null)}
                onUpdated={handleEmployeeUpdated}
                onDeleted={handleEmployeeDeleted}
                currencyInfo={currencyInfo}
                orgCountryCode={orgCountryCode}
                openPanel={deepLinkedId && String(selectedEmployee.id) === String(deepLinkedId) ? focusField : null}
              />
            )}
          </>
        )}

        {activeTab === "add" && (
          <div className="bg-surface border border-border rounded-[18px] p-6 shadow-[0_1px_3px_rgba(0,0,0,0.04)]">
            <h2 className="text-[15px] font-bold text-foreground mb-6">Add Employee</h2>
            <EmployeeForm
              onCancel={() => setActiveTab("list")}
              onSaved={handleEmployeeCreated}
              currencyInfo={currencyInfo}
              orgCountryCode={orgCountryCode}
              defaultCountryCode={defaultCountryCode}
            />
          </div>
        )}

        {activeTab === "bulk-import" && (
          <div className="bg-surface border border-border rounded-[18px] p-6 shadow-[0_1px_3px_rgba(0,0,0,0.04)]">
            <EmployeeBulkImportModal
              onClose={() => setActiveTab("list")}
              onImported={handleEmployeesBulkImported}
              defaultCountryCode={defaultCountryCode}
              existingEmployees={employees}
            />
          </div>
        )}

        {activeTab === "bulk-update" && (
          <div className="bg-surface border border-border rounded-[18px] p-6 shadow-[0_1px_3px_rgba(0,0,0,0.04)]">
            {jurisdiction && <JurisdictionScopeNote name={jurisdictionName} />}
            <EmployeeBulkEditPanel
              employees={visibleEmployees}
              selectedIds={selectedIds}
              onClose={() => setActiveTab("list")}
              onSaved={handleEmployeesBulkUpdated}
              currencyInfo={currencyInfo}
              orgCountryCode={orgCountryCode}
            />
          </div>
        )}

        {activeTab === "send-template" && (
          <div className="bg-surface border border-border rounded-[18px] p-6 shadow-[0_1px_3px_rgba(0,0,0,0.04)]">
            {jurisdiction && <JurisdictionScopeNote name={jurisdictionName} />}
            <SendTemplateBuilder
              employees={visibleEmployees}
              selectedIds={selectedIds}
              onClose={() => setActiveTab("list")}
              onSent={refreshPendingSubmissionCount}
              currencyInfo={currencyInfo}
              orgCountryCode={orgCountryCode}
            />
          </div>
        )}

        {activeTab === "review-submissions" && (
          <div className="bg-surface border border-border rounded-[18px] p-6 shadow-[0_1px_3px_rgba(0,0,0,0.04)]">
            <div className="flex items-center flex-wrap justify-between gap-3 mb-5">
              <h2 className="text-[15px] font-bold text-foreground">Review Submissions</h2>
              <button onClick={() => setActiveTab("list")} className="text-[13px] font-semibold text-foreground-muted hover:text-primary transition-colors duration-200">
                Back to list
              </button>
            </div>
            <SubmissionsReviewPanel
              onApplied={() => {
                loadEmployees();
                refreshPendingSubmissionCount();
              }}
            />
          </div>
        )}

      </div>
    </div>
  );
}

// Shown on the Update Employees / Send Template workflows while the list is
// narrowed to one jurisdiction, so the admin knows the scope carried over.
function JurisdictionScopeNote({ name }) {
  return (
    <div className="mb-4 rounded-[12px] border border-primary/20 bg-primary/5 px-4 py-2.5 text-[12px] font-medium text-foreground">
      Showing <span className="font-bold">{name}</span> employees only. Change the jurisdiction on the Employee List to switch.
    </div>
  );
}
