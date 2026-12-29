import { Suspense, useEffect } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { X, PauseCircle } from "lucide-react";
import { ToastProvider, useToast } from "../../context/ToastContext";
import { PayrollSetupProvider } from "./PayrollSetupContext";
import { EntitledCountriesProvider, useEntitledCountries } from "./EntitledCountriesContext";

import { lazyPage, PageLoading } from "../../components/LazyPage";

// Each page loads on first visit (see components/LazyPage).
const DashboardPage = lazyPage(() => import("./DashBoards/DashboardPage"));
const EmployeeList = lazyPage(() => import("./Payroll_Employees/EmployeeListPage"));
const PayrollRunsPage = lazyPage(() => import("./PayRollRuns/PayrollRunsPage"));
const PayslipsPage = lazyPage(() => import("./PaySlips/PayslipsPage"));
const CompliancePage = lazyPage(() => import("./Compliances/CompliancePage"));
const AttendancePage = lazyPage(() => import("./Attendance/AttendancePage"));
const PayrollLeavesPage = lazyPage(() => import("./Attendance/Payroll_Leaves"));
const ReportsPage = lazyPage(() => import("./Reports/ReportsPage"));
const PayrollPolicyPage = lazyPage(() => import("./PayrollPolicy/PayrollPolicyPage"));

const pageMap = (navigate) => ({
  "/payroll":                <DashboardPage onNewPayrollRun={() => navigate("/payroll/payroll-runs")} />,
  "/payroll/employees":      <EmployeeList />,
  "/payroll/payroll-runs":   <PayrollRunsPage />,
  "/payroll/payslips":       <PayslipsPage />,
  "/payroll/compliances":    <CompliancePage />,
  "/payroll/attendance":     <AttendancePage />,
  "/payroll/leaves":         <PayrollLeavesPage />,
  "/payroll/reports":        <ReportsPage />,
  "/payroll/policy":         <PayrollPolicyPage />,
});

function NotFoundRedirect() {
  const navigate = useNavigate();
  const { addToast } = useToast();

  useEffect(() => {
    addToast?.("Page not found. Redirecting to dashboard.", "error");
    const timer = setTimeout(() => navigate("/payroll", { replace: true }), 1500);
    return () => clearTimeout(timer);
  }, [navigate, addToast]);

  return (
    <div className="flex flex-col items-center justify-center py-24 text-center">
      <div className="mb-4 h-14 w-14 rounded-full bg-error/10 flex items-center justify-center">
        <span className="text-[28px] font-extrabold text-error">404</span>
      </div>
      <p className="text-[15px] font-bold text-foreground">Page not found</p>
      <p className="mt-1 text-[13px] text-foreground-muted">Redirecting to dashboard…</p>
    </div>
  );
}

const formatDay = (iso) =>
  iso ? new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" }) : "";

// A country of this organisation that Zoiko has paused, or will pause after the notice period (2026-12-29).
// History stays readable; 2026 year-end forms stay available until the grace date.
function JurisdictionPauseBanner() {
  const { pauseNotices, yearEndGraceUntil } = useEntitledCountries();
  if (!pauseNotices.length) return null;
  return (
    <div role="status" className="mx-4 mt-4 rounded-xl border border-warning/40 bg-warning/10 px-4 py-3 text-[13px] text-foreground">
      <div className="flex items-start gap-2">
        <PauseCircle size={18} className="mt-0.5 shrink-0 text-warning" aria-hidden="true" />
        <ul className="space-y-1">
          {pauseNotices.map((n) => (
            <li key={n.code}>
              {n.status === "SCHEDULED" ? (
                <>
                  <strong>{n.name}</strong> will be paused on this platform from {formatDay(n.effectiveFrom)}. Finish any open payroll
                  runs for {n.name} before then.
                </>
              ) : (
                <>
                  <strong>{n.name}</strong> is paused on this platform: payroll and employee changes for {n.name} are disabled.
                  Existing payslips and reports can still be viewed and downloaded
                  {yearEndGraceUntil ? `, and 2026 year-end forms can be generated until ${formatDay(yearEndGraceUntil)}` : ""}.
                </>
              )}
              {n.plannedReopen ? ` Planned reopening: ${formatDay(n.plannedReopen)}.` : ""}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

function PayrollLayout({ children }) {
  const { toasts, removeToast } = useToast();

  return (
    <div className="flex h-full min-h-screen bg-background font-sans relative transition-colors duration-200">

      <div className="flex-1 overflow-auto"><JurisdictionPauseBanner /><Suspense fallback={<PageLoading />}>{children}</Suspense></div>

      {/* Always-mounted live region: toasts are announced; errors assertively. */}
      <div className="fixed bottom-5 right-5 z-[9999] flex flex-col gap-2 max-w-sm w-full" aria-live="polite" aria-relevant="additions">
        {toasts.map((toast) => (
          <div
            key={toast.id}
            role={toast.type === "error" ? "alert" : "status"}
            className={`rounded-[18px] border px-4 py-3 shadow-[0_8px_24px_rgba(0,0,0,0.18)] flex items-center justify-between text-[13px] transition-all duration-200 ${
              toast.type === "success" ? "bg-success-light bg-success-light border-primary/30 dark:border-primary/40 text-primary-hover dark:text-primary"
              : toast.type === "error" ? "bg-error-light border-error/30 dark:border-error/40 text-error"
              : "bg-info-light bg-info-light border-info/30 dark:border-info/40 text-info"
            }`}
          >
            <span>{toast.message}</span>
            <button type="button" onClick={() => removeToast(toast.id)} aria-label="Dismiss notification" className="ml-3 rounded-[10px] p-1 hover:bg-surface-muted text-foreground-muted transition-all duration-200">
              <X size={14} aria-hidden="true" />
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}

function PayrollModuleContent() {
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const pages = pageMap(navigate);

  const page = pathname in pages ? pages[pathname] : <NotFoundRedirect />;

  return (
    <ToastProvider>
      <PayrollLayout>{page}</PayrollLayout>
    </ToastProvider>
  );
}

export default function ZoikoPayrollModule() {
  return (
    <PayrollSetupProvider>
      <EntitledCountriesProvider>
        <PayrollModuleContent />
      </EntitledCountriesProvider>
    </PayrollSetupProvider>
  );
}
