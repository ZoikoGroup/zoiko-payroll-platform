import { useState, useEffect, useCallback, useMemo, useRef } from "react";
import { Check, Plus, List, FileText, Play, AlertTriangle, Loader2 } from "lucide-react";
import { useToast } from "../ToastContext";
import RunsTable from "./RunsTable";
import { describePreviewFailure, mergeAttendanceMissing } from "./reviewBlocked";
import RunDetailPage from "./RunDetailPage";
import RunDetailPanel from "./RunDetailPanel";
import {
  fetchRuns,
  createRun,
  getEmployeesWithAttendance,
  getAttendanceReadiness,
  previewPayrollRun,
  CALCULATION_MODE_LABELS,
} from "../../../service/payrollService";
import { getCurrencyForJurisdiction, formatCurrency, getCountryNameFromCode, createCurrencyFormatterForCode } from "../../../utils/currency";
import { usePayrollSetup } from "../PayrollSetupContext";
import { useEntitledCountries, toEmployeeCountryCode } from "../EntitledCountriesContext";
import { ATTENDANCE_OVERRIDE_MIN_REASON } from "./AttendanceReadinessPanel";
import RunTrackerPanel from "./RunTrackerPanel";
import useRunAdvance from "./useRunAdvance";
import { WIZARD_GUIDE, canOperatePayroll } from "./runWorkflow";
import { GuideTooltip } from "./RunWorkflowTracker";
import Stepper from "./Stepper";
import usePlanLimits, { blockedReason } from "../../../hooks/usePlanLimits";
import PlanLimitHint from "../../../components/PlanLimitHint";
import { useAuth } from "../../../context/AuthContext";
import { chunkIds, previewInBatches } from "./previewBatches";
import { lastCompletedPeriod, organizationToday, payDateProblem, periodProblem } from "./payPeriods";

// Steps of the "Create New Run" wizard only (shown in the left panel while
// creating a run). An existing run's progress is the real workflow
// (Draft -> Closed) shown by RunTrackerPanel.
const WIZARD_STEPS = [
  { id: 1, label: "Configure", icon: FileText },
  { id: 2, label: "Calculate", icon: List },
  { id: 3, label: "Approve", icon: Check },
  { id: 4, label: "Process", icon: Play },
];

// The org's money format: the shared one-format-per-country helper (same as the payslip and PDF). The browser's own Intl format
// printed a bare "$" for KYD (en-KY) and S$ only by a special case; an unrecognized jurisdiction falls back to the shared default.
function createCurrencyFormatter(currencyInfo, country) {
  if (!currencyInfo) return (n) => (n == null ? "—" : formatCurrency(n));
  return createCurrencyFormatterForCode(currencyInfo.code, country);
}

export default function PayrollRunsPage() {
  const { addToast } = useToast();
  const planLimits = usePlanLimits();
  const runsLimit = planLimits.get("payroll_runs");
  const runsBlocked = planLimits.blocked("payroll_runs");      // Enforce mode and this month's runs are used up
  const [runs, setRuns] = useState([]);
  const [view, setView] = useState("list");
  const [wizardStep, setWizardStep] = useState(0);
  const [wizardConfig, setWizardConfig] = useState({
    periodStart: "",
    periodEnd: "",
    payDate: "",
    schedule: "Monthly",
  });
  const [employees, setEmployees] = useState([]);
  const [selectedEmployees, setSelectedEmployees] = useState([]);
  const [loadingEmployees, setLoadingEmployees] = useState(false);
  const [createdRunId, setCreatedRunId] = useState(null);
  const [previewData, setPreviewData] = useState(null);
  const [previewError, setPreviewError] = useState(null);
  const [loadingPreview, setLoadingPreview] = useState(false);
  // While a batched preview runs (previewBatches.js): { done, total, ids, calculatingIds, failedIds }, so each row
  // shows Pending / Calculating / Failed until its batch's figures arrive.
  const [previewProgress, setPreviewProgress] = useState(null);
  // While Confirm & Create is creating the run: { done, total } employees sent so far. Also the guard against a
  // second create (double click, Enter key) while the first is still running.
  const [creatingRun, setCreatingRun] = useState(null);
  const creatingRunRef = useRef(false);
  const [createError, setCreateError] = useState("");
  // Employees already added to this wizard's run by earlier creation batches.
  const createdEmployeeIdsRef = useRef(new Set());
  const [selectedRun, setSelectedRun] = useState(null);
  // The run the left "Run progress" panel follows (null = its default:
  // this month's run, else the latest unfinished one).
  const [trackedRunId, setTrackedRunId] = useState(null);
  const { role } = useAuth();
  const canOperate = canOperatePayroll(role);
  // Lights up a run's Advance (✓) button in the table: while its current
  // step / Next action is hovered in the panel, and briefly after the wizard
  // creates a run.
  const [hoverHighlightId, setHoverHighlightId] = useState(null);
  const [flashRunId, setFlashRunId] = useState(null);
  const highlightRunId = hoverHighlightId ?? flashRunId;
  useEffect(() => {
    if (flashRunId == null) return undefined;
    const t = setTimeout(() => setFlashRunId(null), 6000);
    return () => clearTimeout(t);
  }, [flashRunId]);
  // Guide tooltip for the Create New Run wizard steps: { id, anchor, pinned }.
  const [wizardTip, setWizardTip] = useState(null);
  const [showConfirmModal, setShowConfirmModal] = useState(false);
  // Attendance gate (see AttendanceReadinessPanel / backend
  // check_attendance_readiness): checked when the Calculate step opens and
  // again by the server when the run is created.
  const [attendanceReadiness, setAttendanceReadiness] = useState(null);
  const [readinessLoading, setReadinessLoading] = useState(false);
  const [readinessError, setReadinessError] = useState("");
  const [overrideEnabled, setOverrideEnabled] = useState(false);
  const [overrideReason, setOverrideReason] = useState("");
  // Employees each attendance check of this calculation found missing days for (Bug 16): the review grid
  // shows them as "Attendance missing" without pay, also after they are unticked.
  const [attendanceMissingById, setAttendanceMissingById] = useState({});
  const readinessSeqRef = useRef(0);

  // Sourced from the shared, once-per-session PayrollSetupContext instead of
  // this page's own independent fetchComplianceData()/getActivePolicy() calls.
  const { company, policy, calculationMode: contextCalculationMode } = usePayrollSetup();
  const jurisdictionCountry = company?.jurisdictionCountry || "IN";
  const jurisdictionState = company?.jurisdictionState || "";
  // A multi-country org's run covers every active country — each employee is
  // calculated by their own country — so label the run with all of them.
  const { countries: entitledCountries, primaryEmployeeCode } = useEntitledCountries();
  const activeCountries = useMemo(
    () => (entitledCountries || []).filter((c) => c.status === "ACTIVE"),
    [entitledCountries],
  );

  // Jurisdiction selector (Configure step): the admin unticks jurisdictions
  // to leave out of this run. Stored as the EXCLUDED codes (employee
  // spelling, "UK" not "GB") so "everything ticked" needs no initialisation.
  const [excludedJurisdictions, setExcludedJurisdictions] = useState(() => new Set());
  const employeeJurisdiction = useCallback(
    (emp) => toEmployeeCountryCode(emp?.countryCode || emp?.country_code || emp?.country || primaryEmployeeCode || jurisdictionCountry),
    [primaryEmployeeCode, jurisdictionCountry],
  );
  // Options: the org's chosen (ACTIVE) jurisdictions, plus any country an
  // active employee is in that isn't on that list, so nobody is silently
  // dropped from a run.
  const jurisdictionOptions = useMemo(() => {
    const counts = new Map();
    employees.forEach((e) => {
      const code = employeeJurisdiction(e);
      counts.set(code, (counts.get(code) || 0) + 1);
    });
    const options = activeCountries.map((c) => {
      const code = toEmployeeCountryCode(c.code);
      return { code, name: c.name || getCountryNameFromCode(code) || code, count: counts.get(code) || 0 };
    });
    counts.forEach((count, code) => {
      if (!options.some((o) => o.code === code)) {
        options.push({ code, name: getCountryNameFromCode(code) || code, count });
      }
    });
    return options;
  }, [activeCountries, employees, employeeJurisdiction]);
  const selectedJurisdictionOptions = jurisdictionOptions.filter((o) => !excludedJurisdictions.has(o.code));
  const jurisdictionEmployees = useMemo(
    () => (excludedJurisdictions.size
      ? employees.filter((e) => !excludedJurisdictions.has(employeeJurisdiction(e)))
      : employees),
    [employees, excludedJurisdictions, employeeJurisdiction],
  );
  // Tick / untick a jurisdiction. `mode` is the Configure step's employee
  // filter: "all" reselects everyone in the ticked jurisdictions, otherwise
  // only employees from unticked jurisdictions are deselected.
  const changeJurisdictions = (nextExcluded, mode) => {
    setExcludedJurisdictions(nextExcluded);
    const ids = employees.filter((e) => !nextExcluded.has(employeeJurisdiction(e))).map((e) => e.id);
    if (mode === "all") {
      setSelectedEmployees(ids);
    } else {
      const allowed = new Set(ids);
      setSelectedEmployees((prev) => prev.filter((id) => allowed.has(id)));
    }
  };
  // A multi-country org's run covers every ticked country — each employee
  // is calculated by their own country — so label the run with those.
  const runCountriesLabel = jurisdictionOptions.length > 1
    ? selectedJurisdictionOptions.map((o) => o.code).join(", ")
    : jurisdictionCountry;
  // loadPreview() below can override this per-preview if the backend's
  // resolved mode differs from the context's — starts from the shared value.
  const [calculationModeOverride, setCalculationModeOverride] = useState(null);
  const calculationMode = calculationModeOverride ?? contextCalculationMode;

  const currencyInfo = useMemo(() => getCurrencyForJurisdiction(jurisdictionCountry), [jurisdictionCountry]);
  const fmtCurrency = useMemo(() => createCurrencyFormatter(currencyInfo, jurisdictionCountry), [currencyInfo, jurisdictionCountry]);

  const loadRuns = useCallback(async () => {
    const data = await fetchRuns();
    setRuns(data);
  }, []);

  // One shared "advance this run" action for the panel and the Actions column
  // (same confirmation dialogs, same server-side permission checks).
  const { requestAdvance, advancingId, dialog: advanceDialog } = useRunAdvance({
    fmtCurrency,
    onAdvanced: () => loadRuns(),
  });

  useEffect(() => {
    loadRuns();
    // Refetch on tab focus too — this page has no polling, so a run
    // approved/created from another tab (or the Dashboard) would otherwise
    // stay stale here until a manual reload.
    window.addEventListener("focus", loadRuns);
    return () => window.removeEventListener("focus", loadRuns);
  }, [loadRuns]);

  const stats = useMemo(() => {
    const total = runs.length;
    // A run with no employees has nothing to review (it cannot be approved either).
    const pending = runs.filter(
      (r) => (r.status === "Draft" || r.status === "Review") && Number(r.employees) > 0
    ).length;
    const paid = runs.filter((r) => r.status === "Paid").length;
    return { total, pending, paid };
  }, [runs]);

  const totals = useMemo(() => {
    if (previewData?.totals) return previewData.totals;
    return { count: 0, totalGross: 0, totalTax: 0, totalContributions: 0, totalNet: 0 };
  }, [previewData]);

  // Which days count as "ended" is decided by the organization's own date, the
  // same one the server uses.
  const today = organizationToday(policy?.organizationTimezone);
  const periodRules = { allowUnfinished: policy?.allowPayrollBeforePeriodEnd === true, halves: jurisdictionCountry === "MX" };
  const periodError = periodProblem(wizardConfig, today, periodRules);

  // Bumped whenever the calculation no longer belongs to the configuration, so
  // a slower answer for the old period is dropped instead of shown.
  const calculationRef = useRef(0);

  // Returns true when every selected employee was calculated (false when the
  // preview failed, partly failed or was overtaken by a newer one).
  const loadPreview = useCallback(async (empIds) => {
    const calculationId = calculationRef.current;
    const stale = () => calculationId !== calculationRef.current;
    const ids = Array.isArray(empIds) ? empIds : [];
    setLoadingPreview(true);
    // Old figures are not left next to "Recalculating…": each row waits for its own batch instead.
    setPreviewData(null);
    setPreviewProgress(ids.length ? { done: 0, total: ids.length, ids, calculatingIds: [], failedIds: [] } : null);
    setPreviewError(null);
    let complete = false;
    try {
      // In batches: one request for every employee of a large organisation
      // (449 in Germany) ran past the proxy timeout ("Failed to fetch").
      const data = await previewInBatches(
        (batchIds) => previewPayrollRun(
          batchIds,
          jurisdictionCountry,
          wizardConfig.periodStart,
          wizardConfig.periodEnd,
          calculationMode,
          wizardConfig.payDate,
          wizardConfig.schedule,
        ),
        ids,
        {
          onBatchStart: (batchIds) => {
            if (!stale()) setPreviewProgress((p) => (p ? { ...p, calculatingIds: batchIds } : p));
          },
          onProgress: (done, total, soFar) => {
            if (stale()) return;
            // Batches run in order, so while none has worked every employee sent so far failed.
            const failedIds = soFar ? soFar.failedBatches.flatMap((b) => b.ids) : ids.slice(0, done);
            setPreviewProgress(total > 0 ? { done, total, ids, calculatingIds: [], failedIds } : null);
            // Rows fill in batch by batch; the totals and Approve wait for the whole calculation.
            if (soFar) setPreviewData({ ...soFar, partial: true });
          },
        },
      );
      if (stale()) return false;
      setPreviewData(data);
      complete = Boolean(data) && !data.failedBatches?.length;
      // 2026-12-29: employees whose payroll for this period is already generated are unticked; the rest can be run.
      const alreadyGenerated = new Set((data?.employees || []).filter((e) => e.alreadyGenerated).map((e) => e.employeeId));
      if (alreadyGenerated.size) setSelectedEmployees((prev) => prev.filter((id) => !alreadyGenerated.has(id)));
      if (data?.calculationMode) setCalculationModeOverride(data.calculationMode);
      if (data?.failedBatches?.length) {
        const missed = data.failedBatches.reduce((n, b) => n + b.ids.length, 0);
        addToast?.(
          `${missed} employee(s) could not be calculated: ${data.failedBatches[0].message}. Use Recalculate to try again.`,
          "error",
        );
      }
    } catch (err) {
      if (stale()) return false;
      // Show the server's own code and reason (e.g. "No statutory configuration found for 'active statutory
      // pack' (FR)") and the request id when the proxy sent one, instead of a generic failure. A bare 500
      // ("Something went wrong on the server") is the only case that stays generic: it is a real defect.
      const failure = describePreviewFailure(err);
      setPreviewError(failure);
      addToast?.(failure.text, "error");
      setPreviewData(null);
    } finally {
      if (!stale()) {
        setLoadingPreview(false);
        setPreviewProgress(null);
      }
    }
    return complete && !stale();
  }, [jurisdictionCountry, wizardConfig.periodStart, wizardConfig.periodEnd, wizardConfig.payDate, wizardConfig.schedule, calculationMode, addToast, setSelectedEmployees]);

  const loadReadiness = useCallback(async (empIds) => {
    if (!wizardConfig.periodStart || !wizardConfig.periodEnd || !empIds?.length) return;
    const calculationId = calculationRef.current;
    const seq = ++readinessSeqRef.current;          // ticking / unticking re-checks: only the latest answer counts
    const stale = () => calculationId !== calculationRef.current || seq !== readinessSeqRef.current;
    setReadinessLoading(true);
    setReadinessError("");
    try {
      const data = await getAttendanceReadiness(wizardConfig.periodStart, wizardConfig.periodEnd, empIds);
      if (!stale()) {
        setAttendanceReadiness(data);
        setAttendanceMissingById((prev) => mergeAttendanceMissing(prev, empIds, data));
      }
    } catch (err) {
      if (stale()) return;
      setAttendanceReadiness(null);
      setReadinessError(err?.message || "the server did not respond");
    } finally {
      if (!stale()) setReadinessLoading(false);
    }
  }, [wizardConfig.periodStart, wizardConfig.periodEnd]);

  const resetReadiness = () => {
    setAttendanceReadiness(null);
    setReadinessError("");
    setOverrideEnabled(false);
    setOverrideReason("");
  };

  // Figures and checks belong to one period and one selection: drop them
  // whenever either can change, so they are never shown next to another period.
  const resetCalculation = () => {
    calculationRef.current += 1;
    setPreviewData(null);
    setPreviewError(null);
    setPreviewProgress(null);
    setLoadingPreview(false);
    setReadinessLoading(false);
    resetReadiness();
    setAttendanceMissingById({});
  };

  const changeConfig = (changes) => {
    setWizardConfig((c) => {
      const next = { ...c, ...changes };
      // A new period keeps its pay date only when it still fits; otherwise the pay date becomes the period end (Bug 17).
      if (("periodStart" in changes || "periodEnd" in changes) && !("payDate" in changes) && next.periodEnd
          && payDateProblem(next)) {
        next.payDate = next.periodEnd;
      }
      return next;
    });
    resetCalculation();
    // A run already created in this wizard belongs to the previous period.
    createdEmployeeIdsRef.current = new Set();
    setCreatedRunId(null);
  };

  const attendanceBlocked = Boolean(attendanceReadiness && !attendanceReadiness.ready);
  const overrideValid = overrideEnabled && overrideReason.trim().length >= ATTENDANCE_OVERRIDE_MIN_REASON;
  // Next is allowed only once the check has actually come back clean (or
  // with a valid override) — a failed or pending check never lets it through.
  const canProceedPastAttendance = Boolean(attendanceReadiness) && (!attendanceBlocked || overrideValid);

  const startWizard = async () => {
    // Validate active-employee eligibility immediately on click, before the
    // wizard (and its date-selection step) ever opens — previously this only
    // surfaced later, inside the Step 2 confirm modal, making it look like
    // the check was gated behind picking a payroll date.
    setLoadingEmployees(true);
    try {
      const empData = await getEmployeesWithAttendance({ status: "Active" });
      const list = Array.isArray(empData) ? empData : [];
      if (list.length === 0) {
        addToast?.("No active employees found. Add active employees before creating a payroll run.", "error");
        return;
      }
      setEmployees(list);
      setSelectedEmployees(list.map((e) => e.id));
      setExcludedJurisdictions(new Set());
      changeConfig(lastCompletedPeriod(wizardConfig.schedule, today));
      setView("wizard");
      setWizardStep(1);
    } catch {
      addToast?.("Failed to load payroll data.", "error");
    } finally {
      setLoadingEmployees(false);
    }
  };

  // Runs after the "Confirm Payroll Run" dialog is accepted — creates the run
  // and advances the wizard. Kept separate from nextStep() so confirming the
  // dialog can't re-enter nextStep()'s step-2 attendance-check branch (which
  // was reopening the same dialog a second time via a stale-state re-check).
  // Returns true once every selected employee is in the run (the dialog then
  // closes); false keeps the dialog open with the error and a Retry.
  const createRunAndAdvance = async () => {
    // One creation at a time: a second click / Enter while the first is still
    // running is ignored (the server also serialises run creation per organisation).
    if (creatingRunRef.current) return false;
    creatingRunRef.current = true;
    setCreateError("");
    // In batches, like the preview: one request generating every payslip of a
    // large organisation ran past the proxy timeout. The first request creates
    // the run; each next one adds its employees to that same draft run (the
    // server extends an existing run for the period). Employees already sent
    // are remembered, so a retry after a failed batch carries on from there.
    const pending = selectedEmployees.filter((id) => !createdEmployeeIdsRef.current.has(id));
    const batches = selectedEmployees.length === 0 ? [selectedEmployees] : chunkIds(pending);
    let done = selectedEmployees.length - pending.length;
    setCreatingRun({ done, total: selectedEmployees.length });
    try {
      for (const batch of batches) {
        if (selectedEmployees.length > 0) setCreatingRun({ done, total: selectedEmployees.length });
        const newRun = await createRun({
          periodStart: wizardConfig.periodStart,
          periodEnd: wizardConfig.periodEnd,
          payDate: wizardConfig.payDate,
          schedule: wizardConfig.schedule,
          employeeIds: batch,
          totals,
          calculationMode,
          ...(attendanceBlocked && overrideValid ? { attendanceOverrideReason: overrideReason.trim() } : {}),
        });
        const id = newRun?.id ?? newRun?._id ?? newRun?.runId;
        if (id) setCreatedRunId(id);
        batch.forEach((empId) => createdEmployeeIdsRef.current.add(empId));
        done += batch.length;
      }
    } catch (err) {
      if (err?.errorCode === "ATTENDANCE_INCOMPLETE" && err.trace) {
        // Server-side gate disagreed with the last check (attendance changed
        // in between) — show its fresh report.
        setAttendanceReadiness(err.trace);
      }
      const partial = done > 0 && selectedEmployees.length > 0
        ? ` The run was created for ${done} of ${selectedEmployees.length} employees — Retry adds the rest.`
        : "";
      const message = `${err?.message || "Failed to create payroll run. Please try again."}${partial}`;
      setCreateError(message);
      addToast?.(message, "error");
      return false;
    } finally {
      creatingRunRef.current = false;
      setCreatingRun(null);
    }
    addToast?.("Payroll run created. Review it and submit it for approval.", "success");
    if (wizardStep < 4) setWizardStep((s) => s + 1);
    return true;
  };

  const nextStep = async () => {
    if (creatingRunRef.current) return;            // the run is still being created
    if (wizardStep <= 2 && periodError) {
      addToast?.(periodError, "error");
      return;
    }
    if (wizardStep === 2) {
      if (!canProceedPastAttendance) {
        addToast?.(
          attendanceBlocked
            ? "Attendance sheet incomplete — payroll can't run. Record the missing attendance or use the admin override with a reason."
            : "Attendance hasn't been verified for this period yet. Re-check attendance and try again.",
          "error"
        );
        return;
      }
      setCreateError("");
      setShowConfirmModal(true);
      return;
    }
    if (wizardStep < 4) setWizardStep((s) => s + 1);
    if (wizardStep === 3) {
      // Reached only after the server moved the run on (ApproveRunButton waits for it).
      // Light up the new run's Advance button. Run progress is NOT switched to
      // it: the panel only shows a run the user picks (dropdown or table row).
      if (createdRunId) setFlashRunId(createdRunId);
      setView("list");
      setWizardStep(0);
      setEmployees([]);
      setSelectedEmployees([]);
      setCreatedRunId(null);
      createdEmployeeIdsRef.current = new Set();
      resetCalculation();
      loadRuns();
    }
  };

  // The dialog stays open (button busy) until the server has created the run; on an error it shows the reason and Retry.
  const handleConfirmCreate = async () => {
    if (await createRunAndAdvance()) setShowConfirmModal(false);
  };

  const prevStep = () => {
    if (wizardStep === 2) resetCalculation();   // back to Configure: period and employees can change
    if (wizardStep > 1) setWizardStep((s) => s - 1);
  };

  const recalculate = async () => {
    if (loadingPreview) return;                    // already calculating
    loadReadiness(selectedEmployees);
    // Success only when every employee came back; a failure already shows its own message.
    if (await loadPreview(selectedEmployees)) addToast?.("Payroll recalculated from the server.", "success");
  };

  const handleRunChanged = async (runId) => {
    if (runId === "approve-refresh") {
      await loadRuns();
      return;
    }
    if (runId) {
      addToast?.("Payroll run deleted.", "success");
    }
    await loadRuns();
  };

  // On the review step the attendance check belongs to the ticked employees (Bug 16): changing the selection
  // checks again, so unticking the employees with missing attendance lets the rest continue without an
  // override. An override given for the previous selection is cleared — it must be given for this one.
  const changeSelection = (next) => {
    setSelectedEmployees(next);
    if (wizardStep !== 2) return;
    setAttendanceReadiness(null);
    setReadinessError("");
    setOverrideEnabled(false);
    setOverrideReason("");
    if (next.length) loadReadiness(next);
    else { readinessSeqRef.current += 1; setReadinessLoading(false); }
  };

  const toggleEmployee = (id) => {
    changeSelection(selectedEmployees.includes(id)
      ? selectedEmployees.filter((eid) => eid !== id)
      : [...selectedEmployees, id]);
  };

  const toggleAllEmployees = (employeeIds = jurisdictionEmployees.map((e) => e.id)) => {
    const allSelected = employeeIds.every((id) => selectedEmployees.includes(id));
    changeSelection(allSelected
      ? selectedEmployees.filter((id) => !employeeIds.includes(id))
      : [...new Set([...selectedEmployees, ...employeeIds])]);
  };

  const isWizard = view === "wizard";

  return (
    <div className="flex h-full min-h-screen flex-col bg-background font-sans lg:flex-row">
      <aside className="flex w-full flex-shrink-0 flex-col border-b border-border bg-surface p-5 lg:w-[248px] 2xl:w-[300px] lg:border-b-0 lg:border-r">
        {!isWizard && (
          <RunTrackerPanel
            runs={runs}
            trackedRunId={trackedRunId}
            onTrack={setTrackedRunId}
            activeCountries={activeCountries.length ? activeCountries : [{ code: jurisdictionCountry, name: jurisdictionCountry }]}
            canOperate={canOperate}
            onAdvance={requestAdvance}
            advancingId={advancingId}
            onCreateRun={startWizard}
            creating={loadingEmployees}
            createBlockedReason={runsBlocked ? blockedReason(runsLimit) : ""}
            onHighlight={setHoverHighlightId}
          />
        )}
        {isWizard && (
        <>
        <p className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted mb-5">
          New run
        </p>
        {/* Steps spread evenly down the panel on large screens (shared Stepper,
            fill mode); compact spacing below lg so nothing overlaps. */}
        <div className="lg:flex lg:min-h-0 lg:flex-1 lg:flex-col">
          <Stepper
            label="New run steps"
            fill
            markerSize={36}
            steps={WIZARD_STEPS.map((step) => ({
              key: step.id,
              label: step.label,
              icon: step.icon,
              state: wizardStep > step.id ? "done" : wizardStep === step.id ? "current" : "upcoming",
            }))}
            getStepProps={(step) => ({
              onMouseEnter: (e) => { const anchor = e.currentTarget; setWizardTip((t) => (t?.pinned ? t : { id: step.key, anchor })); },
              onMouseLeave: () => setWizardTip((t) => (t?.pinned ? t : null)),
              onFocus: (e) => { const anchor = e.currentTarget; setWizardTip((t) => (t?.pinned ? t : { id: step.key, anchor })); },
              onBlur: () => setWizardTip(null),
              onClick: (e) => { const anchor = e.currentTarget; setWizardTip((t) => (t?.id === step.key && t.pinned ? null : { id: step.key, anchor, pinned: true })); },
              onKeyDown: (e) => { if (e.key === "Escape") setWizardTip(null); },
              "aria-describedby": wizardTip?.id === step.key ? `wizard-step-tip-${step.key}` : undefined,
            })}
          />
        </div>
        {wizardTip?.anchor && WIZARD_GUIDE[wizardTip.id] && (() => {
          const guide = WIZARD_GUIDE[wizardTip.id];
          const tone = wizardStep > wizardTip.id ? "done" : wizardStep === wizardTip.id ? "current" : "upcoming";
          return (
            <GuideTooltip
              id={`wizard-step-tip-${wizardTip.id}`}
              anchor={wizardTip.anchor}
              title={guide.title}
              badge={{ done: "Done", current: "Current step", upcoming: "Upcoming" }[tone]}
              badgeTone={tone}
            >
              <p className="text-[12px] leading-snug text-foreground-secondary">{guide.meaning}</p>
              {guide.howTo && <p className="mt-1.5 text-[12px] leading-snug text-foreground">{guide.howTo}</p>}
            </GuideTooltip>
          );
        })()}
        <p className="mt-2 text-[11px] text-foreground-muted">Hover or tap a step to see what to do there.</p>
        </>
        )}
        {jurisdictionCountry && (
          <div className="mt-4 rounded-[12px] bg-surface-muted border border-border p-3">
            <p className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted mb-1">
              {jurisdictionOptions.length > 1 ? "Countries" : "Jurisdiction"}
            </p>
            {jurisdictionOptions.length > 1 ? (
              <>
                {(isWizard ? selectedJurisdictionOptions : jurisdictionOptions).map((c) => (
                  <p key={c.code} className="text-xs font-bold text-foreground">{c.name}</p>
                ))}
                <p className="text-[10px] text-foreground-muted mt-0.5">Each employee is paid under their own country&apos;s rules</p>
              </>
            ) : (
              <>
                <p className="text-xs font-bold text-foreground">{jurisdictionCountry}</p>
                {jurisdictionState && <p className="text-[10px] text-foreground-muted mt-0.5">{jurisdictionState}</p>}
              </>
            )}
          </div>
        )}
        <div className="mt-3 rounded-[12px] bg-surface-muted border border-border p-3">
          <p className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted mb-1">Policy Mode</p>
          <p className={`text-xs font-bold ${calculationMode === "simple" ? "text-warning" : "text-primary"}`}>
            {CALCULATION_MODE_LABELS[calculationMode] || "Standard Payroll"}
          </p>
        </div>
      </aside>

      <div className="flex-1 flex flex-col overflow-auto">
        <header className="flex items-center justify-between px-8 py-5 border-b border-border bg-surface">
          <div>
            <h1 className="text-[28px] font-extrabold tracking-tight text-foreground">Payroll Runs</h1>
            <p className="text-[13px] text-foreground-muted mt-0.5">
              {isWizard ? `Processing payroll for ${runCountriesLabel}` : "View and manage existing payroll runs"}
            </p>
          </div>
          <div className="flex items-center gap-4">
            {!isWizard ? (
              <div className="flex flex-col items-end">
              <button
                onClick={startWizard}
                disabled={loadingEmployees || runsBlocked}
                title={runsBlocked ? blockedReason(runsLimit) : undefined}
                className="flex items-center gap-2 bg-primary rounded-[12px] px-5 py-2.5 text-[13px] font-bold text-white transition-all duration-200 hover:bg-primary-hover shadow-[0_2px_8px_rgba(25,197,138,0.3)] hover:shadow-[0_4px_14px_rgba(25,197,138,0.4)] hover:-translate-y-[1px] disabled:opacity-50 disabled:cursor-not-allowed"
              >
                <Plus size={15} />
                {loadingEmployees ? "Loading…" : "Create New Run"}
              </button>
              <PlanLimitHint limit={runsLimit} />
              </div>
            ) : (
              <button
                onClick={() => { setView("list"); setWizardStep(0); setEmployees([]); setSelectedEmployees([]); resetCalculation(); }}
                disabled={Boolean(creatingRun)}
                title={creatingRun ? "The payroll run is being created" : undefined}
                className="flex items-center gap-2 border border-border bg-surface-muted rounded-[12px] px-4 py-2 text-[13px] font-semibold text-foreground-muted transition-all duration-200 hover:border-error hover:text-error disabled:opacity-50 disabled:cursor-not-allowed"
              >
                Cancel
              </button>
            )}
          </div>
        </header>

        <div className="flex-1 p-5">
          {!isWizard ? (
            <div className="space-y-6">
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                {[
                  { label: "Total Runs", value: stats.total, accent: "text-foreground" },
                  { label: "Pending Review", value: stats.pending, accent: "text-warning" },
                  { label: "Paid", value: stats.paid, accent: "text-primary" },
                ].map((c) => (
                  <div key={c.label} className="bg-surface border border-border rounded-[18px] p-5 shadow-[0_1px_3px_rgba(0,0,0,0.04)]">
                    <p className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">{c.label}</p>
                    <p className={`mt-2 text-3xl font-extrabold ${c.accent}`}>{c.value}</p>
                  </div>
                ))}
              </div>
              <div className="bg-surface border border-border rounded-[18px] overflow-hidden shadow-[0_1px_3px_rgba(0,0,0,0.04)]">
                <div className="flex items-center justify-between p-5">
                  <h3 className="text-[15px] font-bold text-foreground">Payroll Runs</h3>
                </div>
                <div className="px-5 pb-5">
                  <RunsTable
                    runs={runs}
                    // View opens the detail view AND follows the run in Run
                    // progress, so its tracker is there when the view closes.
                    onSelect={(run) => { setSelectedRun(run); setTrackedRunId(run.id); }}
                    onRowClick={(run) => setTrackedRunId(run.id)}
                    selectedRunId={trackedRunId}
                    highlightRunId={highlightRunId}
                    onAdvance={requestAdvance}
                    advancingId={advancingId}
                    onDelete={handleRunChanged}
                    isWizardMode={false}
                    fmtCurrency={fmtCurrency}
                  />
                </div>
              </div>
            </div>
          ) : (
            <RunDetailPage
              step={wizardStep}
              config={wizardConfig}
              onConfigChange={changeConfig}
              period={{ today, error: periodError, ...periodRules }}
              employees={jurisdictionEmployees}
              jurisdiction={{
                options: jurisdictionOptions,
                excluded: excludedJurisdictions,
                onChange: changeJurisdictions,
              }}
              selectedEmployees={selectedEmployees}
              toggleEmployee={toggleEmployee}
              toggleAllEmployees={toggleAllEmployees}
              setSelectedEmployees={setSelectedEmployees}
              previewData={previewData}
              previewError={previewError}
              totals={totals}
              jurisdictionCountry={jurisdictionCountry}
              calculationMode={calculationMode}
              runId={createdRunId}
              loading={loadingEmployees || loadingPreview}
              previewProgress={previewProgress}
              creatingRun={Boolean(creatingRun)}
              onNext={nextStep}
              onBack={prevStep}
              onRecalculate={recalculate}
              onLoadPreview={loadPreview}
              fmtCurrency={fmtCurrency}
              attendance={{
                readiness: attendanceReadiness,
                loading: readinessLoading,
                error: readinessError,
                onLoad: loadReadiness,
                onRefresh: () => loadReadiness(selectedEmployees),
                overrideEnabled,
                setOverrideEnabled,
                overrideReason,
                setOverrideReason,
                canProceed: canProceedPastAttendance,
                missingById: attendanceMissingById,
                overrideActive: attendanceBlocked && overrideValid,
              }}
            />
          )}
        </div>
      </div>

      {selectedRun && (
        <RunDetailPanel
          run={selectedRun}
          onClose={() => setSelectedRun(null)}
          fmtCurrency={fmtCurrency}
          canOperate={canOperate}
          onRunChanged={loadRuns}
        />
      )}

      {advanceDialog}

      {showConfirmModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
          <div className="bg-surface border border-border rounded-[18px] p-6 w-full max-w-md shadow-xl">
            <div className="flex items-center gap-3 mb-4">
              <div className="flex h-10 w-10 items-center justify-center rounded-full bg-warning/10 text-warning">
                <AlertTriangle size={20} />
              </div>
              <h3 className="text-lg font-bold text-foreground">Confirm Payroll Run</h3>
            </div>
            {attendanceBlocked ? (
              <p className="text-[13px] text-error mb-4">
                <strong>Attendance override:</strong>{" "}
                {[
                  attendanceReadiness?.incompleteEmployees ? `${attendanceReadiness.incompleteEmployees} employee(s) have missing attendance and will be paid as present for those days.` : "",
                  attendanceReadiness?.clockIncompleteDays ? `${attendanceReadiness.clockIncompleteDays} day(s) with a missing clock time will be paid in full.` : "",
                ].filter(Boolean).join(" ")}
                Reason recorded: <em>{overrideReason.trim()}</em>
              </p>
            ) : (
              <p className="text-[13px] text-foreground-muted mb-4">
                Attendance is complete for every employee in this run for the selected period.
              </p>
            )}
            <p className="text-[13px] text-foreground-muted mb-6">
              <strong>Note:</strong> Only <strong>Active Employees</strong> will be included in this payroll run.
            </p>
            {createError && !creatingRun && (
              <p role="alert" data-testid="create-run-error" className="mb-4 rounded-[12px] border border-error/30 bg-error/10 px-3 py-2 text-[12px] text-error">
                {createError}
              </p>
            )}
            {creatingRun && creatingRun.total > 50 && (
              <p className="mb-4 text-[12px] text-foreground-muted" aria-live="polite">
                {creatingRun.done} of {creatingRun.total} employees added to the run…
              </p>
            )}
            <div className="flex justify-end gap-3">
              <button
                onClick={() => setShowConfirmModal(false)}
                disabled={Boolean(creatingRun)}
                className="px-4 py-2 rounded-[12px] border border-border text-[13px] font-semibold text-foreground-muted hover:border-error hover:text-error transition-colors disabled:opacity-50 disabled:cursor-not-allowed disabled:hover:border-border disabled:hover:text-foreground-muted"
              >
                Cancel
              </button>
              <button
                onClick={handleConfirmCreate}
                disabled={Boolean(creatingRun)}
                aria-busy={Boolean(creatingRun)}
                data-testid="confirm-create-run"
                className="flex items-center gap-2 px-4 py-2 rounded-[12px] bg-primary text-[13px] font-bold text-white hover:bg-primary-hover transition-colors disabled:opacity-70 disabled:cursor-not-allowed"
              >
                {creatingRun && <Loader2 size={14} className="animate-spin" />}
                {creatingRun ? "Creating Payroll Run…" : createError ? "Retry" : "Confirm & Create"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
