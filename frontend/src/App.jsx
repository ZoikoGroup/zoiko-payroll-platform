import React, { Suspense } from "react";
import { Routes, Route, Navigate } from "react-router-dom";

import ProtectedRoute from "./components/ProtectedRoute";
import PageTitleUpdater from "./components/PageTitleUpdater";
import PayrollShell from "./components/PayrollShell";
import SuperAdminShell from "./components/SuperAdminShell";
import LoginPage from "./pages/LoginPage";
import { ROLE_DEFAULT_REDIRECT, VALID_ROLES } from "./config/roles";
import { lazyPage, PageLoading } from "./components/LazyPage";

// Every page loads on first visit (see components/LazyPage).
const INCompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "INCompliancePage");
const USACompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "USACompliancePage");
const UKCompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "UKCompliancePage");
const AUCompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "AUCompliancePage");
const CACompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "CACompliancePage");
const DECompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "DECompliancePage");
const BBCompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "BBCompliancePage");
const KYCompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "KYCompliancePage");
const DOCompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "DOCompliancePage");
const GYCompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "GYCompliancePage");
const JMCompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "JMCompliancePage");
const BSCompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "BSCompliancePage");
const TTCompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "TTCompliancePage");
const SGCompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "SGCompliancePage");
const PRCompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "PRCompliancePage");
const FRCompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "FRCompliancePage");
const IECompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "IECompliancePage");
const SECompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "SECompliancePage");
const ITCompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "ITCompliancePage");
const HKCompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "HKCompliancePage");
const CHCompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "CHCompliancePage");
const SACompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "SACompliancePage");
const NLCompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "NLCompliancePage");
const MXCompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "MXCompliancePage");
const BRCompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "BRCompliancePage");
const ZACompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "ZACompliancePage");
const JPCompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "JPCompliancePage");
const NZCompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "NZCompliancePage");
const PLCompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "PLCompliancePage");
const MYCompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "MYCompliancePage");
const BECompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "BECompliancePage");
const AECompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "AECompliancePage");
const ESCompliancePage = lazyPage(() => import("./pages/JurisdictionCompliance"), "ESCompliancePage");
const INStatutoryPage = lazyPage(() => import("./pages/JurisdictionStatutory"), "INStatutoryPage");
const USAStatutoryPage = lazyPage(() => import("./pages/JurisdictionStatutory"), "USAStatutoryPage");
const UKStatutoryPage = lazyPage(() => import("./pages/JurisdictionStatutory"), "UKStatutoryPage");
const AUStatutoryPage = lazyPage(() => import("./pages/JurisdictionStatutory"), "AUStatutoryPage");
const CAStatutoryPage = lazyPage(() => import("./pages/JurisdictionStatutory"), "CAStatutoryPage");
const DEStatutoryPage = lazyPage(() => import("./pages/JurisdictionStatutory"), "DEStatutoryPage");
const BBStatutoryPage = lazyPage(() => import("./pages/JurisdictionStatutory"), "BBStatutoryPage");
const KYStatutoryPage = lazyPage(() => import("./pages/JurisdictionStatutory"), "KYStatutoryPage");
const DOStatutoryPage = lazyPage(() => import("./pages/JurisdictionStatutory"), "DOStatutoryPage");
const GYStatutoryPage = lazyPage(() => import("./pages/JurisdictionStatutory"), "GYStatutoryPage");
const JMStatutoryPage = lazyPage(() => import("./pages/JurisdictionStatutory"), "JMStatutoryPage");
const BSStatutoryPage = lazyPage(() => import("./pages/JurisdictionStatutory"), "BSStatutoryPage");
const TTStatutoryPage = lazyPage(() => import("./pages/JurisdictionStatutory"), "TTStatutoryPage");
const SGStatutoryPage = lazyPage(() => import("./pages/JurisdictionStatutory"), "SGStatutoryPage");
const PRStatutoryPage = lazyPage(() => import("./pages/JurisdictionStatutory"), "PRStatutoryPage");
const IEStatutoryPage = lazyPage(() => import("./pages/JurisdictionStatutory"), "IEStatutoryPage");
const SEStatutoryPage = lazyPage(() => import("./pages/JurisdictionStatutory"), "SEStatutoryPage");
const HKStatutoryPage = lazyPage(() => import("./pages/JurisdictionStatutory"), "HKStatutoryPage");
const NLStatutoryPage = lazyPage(() => import("./pages/JurisdictionStatutory"), "NLStatutoryPage");
const MXStatutoryPage = lazyPage(() => import("./pages/JurisdictionStatutory"), "MXStatutoryPage");
const BRStatutoryPage = lazyPage(() => import("./pages/JurisdictionStatutory"), "BRStatutoryPage");
const INReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "INReportTemplatesPage");
const UKReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "UKReportTemplatesPage");
const USAReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "USAReportTemplatesPage");
const CAReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "CAReportTemplatesPage");
const AUReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "AUReportTemplatesPage");
const DEReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "DEReportTemplatesPage");
const NLReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "NLReportTemplatesPage");
const MXReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "MXReportTemplatesPage");
const BRReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "BRReportTemplatesPage");
const BBReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "BBReportTemplatesPage");
const KYReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "KYReportTemplatesPage");
const DOReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "DOReportTemplatesPage");
const GYReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "GYReportTemplatesPage");
const JMReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "JMReportTemplatesPage");
const BSReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "BSReportTemplatesPage");
const TTReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "TTReportTemplatesPage");
const SGReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "SGReportTemplatesPage");
const PRReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "PRReportTemplatesPage");
const IEReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "IEReportTemplatesPage");
const SEReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "SEReportTemplatesPage");
const HKReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "HKReportTemplatesPage");
const CHReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "CHReportTemplatesPage");
const BEReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "BEReportTemplatesPage");
const FRReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "FRReportTemplatesPage");
const ITReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "ITReportTemplatesPage");
const JPReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "JPReportTemplatesPage");
const MYReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "MYReportTemplatesPage");
const NZReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "NZReportTemplatesPage");
const PLReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "PLReportTemplatesPage");
const SAReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "SAReportTemplatesPage");
const ZAReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "ZAReportTemplatesPage");
const AEReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "AEReportTemplatesPage");
const ESReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplates"), "ESReportTemplatesPage");
const RegisterPage = lazyPage(() => import("./pages/RegisterPage"));
const GoogleCallbackPage = lazyPage(() => import("./pages/GoogleCallbackPage"));
const TrialSignupPage = lazyPage(() => import("./pages/TrialSignupPage"));
const RegistrationSuccessPage = lazyPage(() => import("./pages/RegistrationSuccessPage"));
const ForgotPasswordPage = lazyPage(() => import("./pages/ForgotPasswordPage"));
const ResetPasswordPage = lazyPage(() => import("./pages/ResetPasswordPage"));
const PublicFormPage = lazyPage(() => import("./pages/PublicFormPage"));
const PublicPayslipsPage = lazyPage(() => import("./pages/PublicPayslipsPage"));
const DashboardPage = lazyPage(() => import("./pages/DashboardPage"));
const UsersPage = lazyPage(() => import("./pages/UsersPage"));
const OrganizationsPage = lazyPage(() => import("./pages/OrganizationsPage"));
const SettingsPage = lazyPage(() => import("./pages/SettingsPage"));
const PolicyConfigPage = lazyPage(() => import("./pages/PolicyConfigPage"));
const CompliancePage = lazyPage(() => import("./pages/CompliancePage"));
const EngineFallbackDefaultsPage = lazyPage(() => import("./pages/EngineFallbackDefaultsPage"));
const RtiFormsPage = lazyPage(() => import("./pages/RtiFormsPage"));
const TestCertificationPage = lazyPage(() => import("./pages/TestCertificationPage"));
const HotfixActivationsPage = lazyPage(() => import("./pages/HotfixActivationsPage"));
const PackHealthPage = lazyPage(() => import("./pages/PackHealthPage"));
const JurisdictionStatusPage = lazyPage(() => import("./pages/JurisdictionStatusPage"));
const CaribbeanCompliancePage = lazyPage(() => import("./pages/CaribbeanCompliancePage"));
const StatutoryRatesPage = lazyPage(() => import("./pages/StatutoryRatesPage"));
const ReportTemplatesPage = lazyPage(() => import("./pages/ReportTemplatesPage"));
const FundingPaymentsPage = lazyPage(() => import("./pages/SuperAdmin/FundingPaymentsPage"));
const ReportsPage = lazyPage(() => import("./pages/ReportsPage"));
const ZoikoPayrollModule = lazyPage(() => import("./modules/payroll"));
const OrgAdminOrganizationPage = lazyPage(() => import("./modules/organization-admin/OrganizationPage"));
const AssistAdminPage = lazyPage(() => import("./modules/assist/AssistAdminPage"));
const TeamPage = lazyPage(() => import("./modules/organization-admin/TeamPage"));
const SubscriptionPage = lazyPage(() => import("./modules/organization-admin/SubscriptionPage"));
const PlanSelectionPage = lazyPage(() => import("./pages/PlanSelectionPage"));
const PlanReviewPage = lazyPage(() => import("./pages/PlanReviewPage"));
const CheckoutSuccessPage = lazyPage(() => import("./pages/CheckoutSuccessPage"));
const CheckoutCancelPage = lazyPage(() => import("./pages/CheckoutCancelPage"));
const PlansEntitlementsPage = lazyPage(() => import("./pages/SuperAdmin/PlansEntitlementsPage"));
const RevenueCollectionsPage = lazyPage(() => import("./pages/SuperAdmin/RevenueCollectionsPage"));
const AlertsIncidentsPage = lazyPage(() => import("./pages/SuperAdmin/AlertsIncidentsPage"));
const SubscriptionsBillingPage = lazyPage(() => import("./pages/SuperAdmin/SubscriptionsBillingPage"));
const OrderFormsPage = lazyPage(() => import("./pages/SuperAdmin/OrderFormsPage"));
const PayrollRunsMonitorPage = lazyPage(() => import("./pages/SuperAdmin/PayrollRunsMonitorPage"));
const FilingsRemittancesPage = lazyPage(() => import("./pages/SuperAdmin/FilingsRemittancesPage"));
const ExceptionsReconciliationPage = lazyPage(() => import("./pages/SuperAdmin/ExceptionsReconciliationPage"));
const ServiceHealthPage = lazyPage(() => import("./pages/SuperAdmin/ServiceHealthPage"));
const IntegrationsPage = lazyPage(() => import("./pages/SuperAdmin/IntegrationsPage"));
const SecurityAuditPage = lazyPage(() => import("./pages/SuperAdmin/SecurityAuditPage"));
const SupportAccessPage = lazyPage(() => import("./pages/SuperAdmin/SupportAccessPage"));
const OrganizationSupportAccessPage = lazyPage(() => import("./modules/organization-admin/SupportAccessPage"));
const ScopePage = lazyPage(() => import("./modules/organization-admin/ScopePage"));
const AuditExplorerPage = lazyPage(() => import("./pages/SuperAdmin/AuditExplorerPage"));
const PrivilegedInventoryPage = lazyPage(() => import("./pages/SuperAdmin/PrivilegedInventoryPage"));
const MachineClientsPage = lazyPage(() => import("./pages/SuperAdmin/MachineClientsPage"));
const PrivacyAssurancePage = lazyPage(() => import("./pages/SuperAdmin/PrivacyAssurancePage"));
const SecurityActivityPage = lazyPage(() => import("./modules/organization-admin/SecurityActivityPage"));
const ApiClientsPage = lazyPage(() => import("./modules/organization-admin/ApiClientsPage"));
const DataGovernancePage = lazyPage(() => import("./modules/organization-admin/DataGovernancePage"));
const SecuritySettingsPage = lazyPage(() => import("./pages/SecuritySettingsPage"));
const SupportSessionPage = lazyPage(() => import("./pages/SupportSessionPage"));
const EmployerStatutoryPage = lazyPage(() => import("./modules/payroll/EmployerStatutory/EmployerStatutoryPage"));
// ZP-PRIV: JIT Support Access, MFA, tenant scoping, tenant-run statutory config.

function LandingRedirect() {
  const user = JSON.parse(localStorage.getItem("zoiko_payroll_user") || "null");
  if (user?.role && user.role !== "super_admin") {
    const target = VALID_ROLES.includes(user.role) ? ROLE_DEFAULT_REDIRECT[user.role] || "/payroll" : "/payroll";
    return <Navigate to={target} replace />;
  }
  return <Navigate to="/super-admin/dashboard" replace />;
}

// Security settings live inside whichever shell the signed-in role uses.
function AccountSecurityRoute() {
  const role = JSON.parse(localStorage.getItem("zoiko_payroll_user") || "null")?.role;
  const Shell = ["super_admin", "support_operator", "platform_security"].includes(role) ? SuperAdminShell : PayrollShell;
  return (
    <Shell>
      <SecuritySettingsPage />
    </Shell>
  );
}

export default function App() {
  return (
    <>
      <PageTitleUpdater />
      <Suspense fallback={<PageLoading />}>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/auth/google/callback" element={<GoogleCallbackPage />} />
        <Route path="/auth/social/callback" element={<GoogleCallbackPage />} />
      <Route path="/register" element={<RegisterPage />} />
      <Route path="/trial-register" element={<TrialSignupPage />} />
      <Route path="/register/success" element={<RegistrationSuccessPage />} />
      <Route path="/forgot-password" element={<ForgotPasswordPage />} />
      <Route path="/reset-password" element={<ResetPasswordPage />} />
      {/* Public, no-login: the link employees get from "Send Template". */}
      <Route path="/forms/fill/:token" element={<PublicFormPage />} />
      {/* Public, no-login: the personal payslip link in payslip emails. */}
      <Route path="/payslips/view/:token" element={<PublicPayslipsPage />} />
<Route element={<ProtectedRoute />}>
          {/* Billing — plan selection & Stripe Checkout landing pages */}
        <Route path="/register/plan-review" element={<PlanReviewPage />} />
        <Route path="/billing/plans" element={<PlanSelectionPage />} />
        <Route path="/billing/checkout/success" element={<CheckoutSuccessPage />} />
        <Route path="/billing/checkout/cancel" element={<CheckoutCancelPage />} />

        {/* Super Admin console — canonical routes */}
        <Route
          path="/super-admin/dashboard"
          element={
            <SuperAdminShell>
              <DashboardPage />
            </SuperAdminShell>
          }
        />
        <Route
          path="/super-admin/organizations"
          element={
            <SuperAdminShell>
              <OrganizationsPage />
            </SuperAdminShell>
          }
        />
        <Route
          path="/super-admin/users"
          element={
            <SuperAdminShell>
              <UsersPage />
            </SuperAdminShell>
          }
        />
        <Route
          path="/super-admin/compliance/policy/new"
          element={
            <SuperAdminShell>
              <PolicyConfigPage />
            </SuperAdminShell>
          }
        />
        <Route
          path="/super-admin/compliance"
          element={
            <SuperAdminShell>
              <CompliancePage />
            </SuperAdminShell>
          }
        />
        <Route
          path="/super-admin/compliance/engine-defaults"
          element={
            <SuperAdminShell>
              <EngineFallbackDefaultsPage />
            </SuperAdminShell>
          }
        />
        <Route
          path="/super-admin/compliance/rti-forms"
          element={
            <SuperAdminShell>
              <RtiFormsPage />
            </SuperAdminShell>
          }
        />
        <Route
          path="/super-admin/compliance/test-certification"
          element={
            <SuperAdminShell>
              <TestCertificationPage />
            </SuperAdminShell>
          }
        />
        <Route
          path="/super-admin/compliance/hotfix-activations"
          element={
            <SuperAdminShell>
              <HotfixActivationsPage />
            </SuperAdminShell>
          }
        />
        <Route
          path="/super-admin/compliance/pack-health"
          element={
            <SuperAdminShell>
              <PackHealthPage />
            </SuperAdminShell>
          }
        />
        <Route
          path="/super-admin/compliance/jurisdiction-status"
          element={
            <SuperAdminShell>
              <JurisdictionStatusPage />
            </SuperAdminShell>
          }
        />
        {/* Jurisdiction Compliance — one dedicated page per country,
            reusing the shared JurisdictionLayout. The optional
            :jurisdiction segment pre-selects a state (e.g.
            /super-admin/compliance/india/Telangana). */}
        <Route path="/super-admin/compliance/india" element={<SuperAdminShell><INCompliancePage /></SuperAdminShell>} />
        <Route path="/super-admin/compliance/india/:jurisdiction" element={<SuperAdminShell><INCompliancePage /></SuperAdminShell>} />
        <Route path="/super-admin/compliance/united-states" element={<SuperAdminShell><USACompliancePage /></SuperAdminShell>} />
        <Route path="/super-admin/compliance/united-states/:jurisdiction" element={<SuperAdminShell><USACompliancePage /></SuperAdminShell>} />
        <Route path="/super-admin/compliance/united-kingdom" element={<SuperAdminShell><UKCompliancePage /></SuperAdminShell>} />
        <Route path="/super-admin/compliance/united-kingdom/:jurisdiction" element={<SuperAdminShell><UKCompliancePage /></SuperAdminShell>} />
        <Route path="/super-admin/compliance/australia" element={<SuperAdminShell><AUCompliancePage /></SuperAdminShell>} />
        <Route path="/super-admin/compliance/australia/:jurisdiction" element={<SuperAdminShell><AUCompliancePage /></SuperAdminShell>} />
        <Route path="/super-admin/compliance/canada" element={<SuperAdminShell><CACompliancePage /></SuperAdminShell>} />
        <Route path="/super-admin/compliance/canada/:jurisdiction" element={<SuperAdminShell><CACompliancePage /></SuperAdminShell>} />
        <Route path="/super-admin/compliance/germany" element={<SuperAdminShell><DECompliancePage /></SuperAdminShell>} />
        {/* The former registries page (default tab: PAP) now lives in the Germany page's tabs. */}
        <Route path="/super-admin/compliance/germany/registries" element={<Navigate replace to="/super-admin/compliance/germany?tab=de-slabs" />} />
        <Route path="/super-admin/compliance/germany/:jurisdiction" element={<SuperAdminShell><DECompliancePage /></SuperAdminShell>} />
            <Route path="/super-admin/compliance/france" element={<SuperAdminShell><FRCompliancePage /></SuperAdminShell>} />
        <Route path="/super-admin/compliance/france/:jurisdiction" element={<SuperAdminShell><FRCompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/ireland" element={<SuperAdminShell><IECompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/ireland/:jurisdiction" element={<SuperAdminShell><IECompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/sweden" element={<SuperAdminShell><SECompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/sweden/:jurisdiction" element={<SuperAdminShell><SECompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/italy" element={<SuperAdminShell><ITCompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/italy/:jurisdiction" element={<SuperAdminShell><ITCompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/switzerland" element={<SuperAdminShell><CHCompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/switzerland/:jurisdiction" element={<SuperAdminShell><CHCompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/saudi-arabia" element={<SuperAdminShell><SACompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/saudi-arabia/:jurisdiction" element={<SuperAdminShell><SACompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/netherlands" element={<SuperAdminShell><NLCompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/mexico" element={<SuperAdminShell><MXCompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/mexico/:jurisdiction" element={<SuperAdminShell><MXCompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/brazil" element={<SuperAdminShell><BRCompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/south-africa" element={<SuperAdminShell><ZACompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/south-africa/:state" element={<SuperAdminShell><ZACompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/japan" element={<SuperAdminShell><JPCompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/japan/:state" element={<SuperAdminShell><JPCompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/new-zealand" element={<SuperAdminShell><NZCompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/new-zealand/:state" element={<SuperAdminShell><NZCompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/poland" element={<SuperAdminShell><PLCompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/poland/:state" element={<SuperAdminShell><PLCompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/malaysia" element={<SuperAdminShell><MYCompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/malaysia/:state" element={<SuperAdminShell><MYCompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/belgium" element={<SuperAdminShell><BECompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/belgium/:state" element={<SuperAdminShell><BECompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/united-arab-emirates" element={<SuperAdminShell><AECompliancePage /></SuperAdminShell>} />
      <Route path="/super-admin/compliance/spain" element={<SuperAdminShell><ESCompliancePage /></SuperAdminShell>} />
        {/* Caribbean production jurisdictions (2026-09-21) — each is
            country-level only, so no :jurisdiction sub-route is needed. */}
        <Route path="/super-admin/compliance/barbados" element={<SuperAdminShell><BBCompliancePage /></SuperAdminShell>} />
        <Route path="/super-admin/compliance/cayman-islands" element={<SuperAdminShell><KYCompliancePage /></SuperAdminShell>} />
        <Route path="/super-admin/compliance/dominican-republic" element={<SuperAdminShell><DOCompliancePage /></SuperAdminShell>} />
        <Route path="/super-admin/compliance/guyana" element={<SuperAdminShell><GYCompliancePage /></SuperAdminShell>} />
        <Route path="/super-admin/compliance/jamaica" element={<SuperAdminShell><JMCompliancePage /></SuperAdminShell>} />
        <Route path="/super-admin/compliance/bahamas" element={<SuperAdminShell><BSCompliancePage /></SuperAdminShell>} />
        <Route path="/super-admin/compliance/trinidad-and-tobago" element={<SuperAdminShell><TTCompliancePage /></SuperAdminShell>} />
        <Route path="/super-admin/compliance/puerto-rico" element={<SuperAdminShell><PRCompliancePage /></SuperAdminShell>} />
        <Route path="/super-admin/compliance/singapore" element={<SuperAdminShell><SGCompliancePage /></SuperAdminShell>} />
        <Route path="/super-admin/compliance/hong-kong" element={<SuperAdminShell><HKCompliancePage /></SuperAdminShell>} />
        {/* Caribbean master (grouped, incl. Coming Soon) — a separate
            browsing view from the pack-driven landing grid above. */}
        <Route path="/super-admin/compliance/caribbean" element={<SuperAdminShell><CaribbeanCompliancePage /></SuperAdminShell>} />
        <Route
          path="/super-admin/statutory-rates"
          element={
            <SuperAdminShell>
              <StatutoryRatesPage />
            </SuperAdminShell>
          }
        />
        {/* Jurisdiction Statutory Rates — one dedicated page per country,
            same split/pattern as Jurisdiction Compliance above. */}
        <Route path="/super-admin/statutory-rates/india" element={<SuperAdminShell><INStatutoryPage /></SuperAdminShell>} />
        <Route path="/super-admin/statutory-rates/india/:jurisdiction" element={<SuperAdminShell><INStatutoryPage /></SuperAdminShell>} />
        <Route path="/super-admin/statutory-rates/united-states" element={<SuperAdminShell><USAStatutoryPage /></SuperAdminShell>} />
        <Route path="/super-admin/statutory-rates/united-states/:jurisdiction" element={<SuperAdminShell><USAStatutoryPage /></SuperAdminShell>} />
        <Route path="/super-admin/statutory-rates/united-kingdom" element={<SuperAdminShell><UKStatutoryPage /></SuperAdminShell>} />
        <Route path="/super-admin/statutory-rates/united-kingdom/:jurisdiction" element={<SuperAdminShell><UKStatutoryPage /></SuperAdminShell>} />
        <Route path="/super-admin/statutory-rates/australia" element={<SuperAdminShell><AUStatutoryPage /></SuperAdminShell>} />
        <Route path="/super-admin/statutory-rates/australia/:jurisdiction" element={<SuperAdminShell><AUStatutoryPage /></SuperAdminShell>} />
        <Route path="/super-admin/statutory-rates/canada" element={<SuperAdminShell><CAStatutoryPage /></SuperAdminShell>} />
        <Route path="/super-admin/statutory-rates/canada/:jurisdiction" element={<SuperAdminShell><CAStatutoryPage /></SuperAdminShell>} />
        <Route path="/super-admin/statutory-rates/germany" element={<SuperAdminShell><DEStatutoryPage /></SuperAdminShell>} />
        <Route path="/super-admin/statutory-rates/germany/:jurisdiction" element={<SuperAdminShell><DEStatutoryPage /></SuperAdminShell>} />
        {/* Caribbean production jurisdictions (2026-09-21). */}
        <Route path="/super-admin/statutory-rates/barbados" element={<SuperAdminShell><BBStatutoryPage /></SuperAdminShell>} />
        <Route path="/super-admin/statutory-rates/cayman-islands" element={<SuperAdminShell><KYStatutoryPage /></SuperAdminShell>} />
        <Route path="/super-admin/statutory-rates/dominican-republic" element={<SuperAdminShell><DOStatutoryPage /></SuperAdminShell>} />
        <Route path="/super-admin/statutory-rates/guyana" element={<SuperAdminShell><GYStatutoryPage /></SuperAdminShell>} />
        <Route path="/super-admin/statutory-rates/jamaica" element={<SuperAdminShell><JMStatutoryPage /></SuperAdminShell>} />
        <Route path="/super-admin/statutory-rates/bahamas" element={<SuperAdminShell><BSStatutoryPage /></SuperAdminShell>} />
        <Route path="/super-admin/statutory-rates/trinidad-and-tobago" element={<SuperAdminShell><TTStatutoryPage /></SuperAdminShell>} />
        <Route path="/super-admin/statutory-rates/puerto-rico" element={<SuperAdminShell><PRStatutoryPage /></SuperAdminShell>} />
        <Route path="/super-admin/statutory-rates/puerto-rico/:jurisdiction" element={<SuperAdminShell><PRStatutoryPage /></SuperAdminShell>} />
      <Route path="/super-admin/statutory-rates/ireland" element={<SuperAdminShell><IEStatutoryPage /></SuperAdminShell>} />
      <Route path="/super-admin/statutory-rates/ireland/:jurisdiction" element={<SuperAdminShell><IEStatutoryPage /></SuperAdminShell>} />
      <Route path="/super-admin/statutory-rates/sweden" element={<SuperAdminShell><SEStatutoryPage /></SuperAdminShell>} />
      <Route path="/super-admin/statutory-rates/sweden/:jurisdiction" element={<SuperAdminShell><SEStatutoryPage /></SuperAdminShell>} />
        <Route path="/super-admin/statutory-rates/singapore" element={<SuperAdminShell><SGStatutoryPage /></SuperAdminShell>} />
        <Route path="/super-admin/statutory-rates/hong-kong" element={<SuperAdminShell><HKStatutoryPage /></SuperAdminShell>} />
      <Route path="/super-admin/statutory-rates/hong-kong/:jurisdiction" element={<SuperAdminShell><HKStatutoryPage /></SuperAdminShell>} />
      <Route path="/super-admin/statutory-rates/netherlands" element={<SuperAdminShell><NLStatutoryPage /></SuperAdminShell>} />
      <Route path="/super-admin/statutory-rates/netherlands/:jurisdiction" element={<SuperAdminShell><NLStatutoryPage /></SuperAdminShell>} />
      <Route path="/super-admin/statutory-rates/mexico" element={<SuperAdminShell><MXStatutoryPage /></SuperAdminShell>} />
      <Route path="/super-admin/statutory-rates/mexico/:jurisdiction" element={<SuperAdminShell><MXStatutoryPage /></SuperAdminShell>} />
      <Route path="/super-admin/statutory-rates/brazil" element={<SuperAdminShell><BRStatutoryPage /></SuperAdminShell>} />
      <Route path="/super-admin/statutory-rates/brazil/:jurisdiction" element={<SuperAdminShell><BRStatutoryPage /></SuperAdminShell>} />
        <Route
          path="/super-admin/report-templates"
          element={
            <SuperAdminShell>
              <ReportTemplatesPage />
            </SuperAdminShell>
          }
        />
        {/* Report Templates — Phase 2: India, UK, USA. AU/CA/DE get their
            own page here in a later phase (see pages/ReportTemplates/index.js). */}
        <Route path="/super-admin/report-templates/india" element={<SuperAdminShell><INReportTemplatesPage /></SuperAdminShell>} />
        <Route path="/super-admin/report-templates/india/:jurisdiction" element={<SuperAdminShell><INReportTemplatesPage /></SuperAdminShell>} />
        <Route path="/super-admin/report-templates/united-kingdom" element={<SuperAdminShell><UKReportTemplatesPage /></SuperAdminShell>} />
        <Route path="/super-admin/report-templates/united-kingdom/:jurisdiction" element={<SuperAdminShell><UKReportTemplatesPage /></SuperAdminShell>} />
        <Route path="/super-admin/report-templates/united-states" element={<SuperAdminShell><USAReportTemplatesPage /></SuperAdminShell>} />
        <Route path="/super-admin/report-templates/united-states/:jurisdiction" element={<SuperAdminShell><USAReportTemplatesPage /></SuperAdminShell>} />
        <Route path="/super-admin/report-templates/canada" element={<SuperAdminShell><CAReportTemplatesPage /></SuperAdminShell>} />
        <Route path="/super-admin/report-templates/canada/:jurisdiction" element={<SuperAdminShell><CAReportTemplatesPage /></SuperAdminShell>} />
        <Route path="/super-admin/report-templates/australia" element={<SuperAdminShell><AUReportTemplatesPage /></SuperAdminShell>} />
        <Route path="/super-admin/report-templates/australia/:jurisdiction" element={<SuperAdminShell><AUReportTemplatesPage /></SuperAdminShell>} />
<Route path="/super-admin/report-templates/barbados" element={<SuperAdminShell><BBReportTemplatesPage /></SuperAdminShell>} />
        <Route path="/super-admin/report-templates/barbados/:jurisdiction" element={<SuperAdminShell><BBReportTemplatesPage /></SuperAdminShell>} />
        <Route path="/super-admin/report-templates/cayman-islands" element={<SuperAdminShell><KYReportTemplatesPage /></SuperAdminShell>} />
        <Route path="/super-admin/report-templates/cayman-islands/:jurisdiction" element={<SuperAdminShell><KYReportTemplatesPage /></SuperAdminShell>} />
        <Route path="/super-admin/report-templates/dominican-republic" element={<SuperAdminShell><DOReportTemplatesPage /></SuperAdminShell>} />
        <Route path="/super-admin/report-templates/dominican-republic/:jurisdiction" element={<SuperAdminShell><DOReportTemplatesPage /></SuperAdminShell>} />
        <Route path="/super-admin/report-templates/guyana" element={<SuperAdminShell><GYReportTemplatesPage /></SuperAdminShell>} />
        <Route path="/super-admin/report-templates/guyana/:jurisdiction" element={<SuperAdminShell><GYReportTemplatesPage /></SuperAdminShell>} />
        <Route path="/super-admin/report-templates/jamaica" element={<SuperAdminShell><JMReportTemplatesPage /></SuperAdminShell>} />
        <Route path="/super-admin/report-templates/jamaica/:jurisdiction" element={<SuperAdminShell><JMReportTemplatesPage /></SuperAdminShell>} />
        <Route path="/super-admin/report-templates/bahamas" element={<SuperAdminShell><BSReportTemplatesPage /></SuperAdminShell>} />
        <Route path="/super-admin/report-templates/bahamas/:jurisdiction" element={<SuperAdminShell><BSReportTemplatesPage /></SuperAdminShell>} />
        <Route path="/super-admin/report-templates/trinidad-and-tobago" element={<SuperAdminShell><TTReportTemplatesPage /></SuperAdminShell>} />
        <Route path="/super-admin/report-templates/singapore" element={<SuperAdminShell><SGReportTemplatesPage /></SuperAdminShell>} />
        <Route path="/super-admin/report-templates/singapore/:jurisdiction" element={<SuperAdminShell><SGReportTemplatesPage /></SuperAdminShell>} />
        <Route path="/super-admin/report-templates/hong-kong" element={<SuperAdminShell><HKReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/hong-kong/:jurisdiction" element={<SuperAdminShell><HKReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/netherlands" element={<SuperAdminShell><NLReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/netherlands/:jurisdiction" element={<SuperAdminShell><NLReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/mexico" element={<SuperAdminShell><MXReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/mexico/:jurisdiction" element={<SuperAdminShell><MXReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/brazil" element={<SuperAdminShell><BRReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/brazil/:jurisdiction" element={<SuperAdminShell><BRReportTemplatesPage /></SuperAdminShell>} />
        <Route path="/super-admin/report-templates/trinidad-and-tobago/:jurisdiction" element={<SuperAdminShell><TTReportTemplatesPage /></SuperAdminShell>} />
        <Route path="/super-admin/report-templates/puerto-rico" element={<SuperAdminShell><PRReportTemplatesPage /></SuperAdminShell>} />
        <Route path="/super-admin/report-templates/puerto-rico/:jurisdiction" element={<SuperAdminShell><PRReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/germany" element={<SuperAdminShell><DEReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/germany/:jurisdiction" element={<SuperAdminShell><DEReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/ireland" element={<SuperAdminShell><IEReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/ireland/:jurisdiction" element={<SuperAdminShell><IEReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/sweden" element={<SuperAdminShell><SEReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/sweden/:jurisdiction" element={<SuperAdminShell><SEReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/switzerland" element={<SuperAdminShell><CHReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/switzerland/:jurisdiction" element={<SuperAdminShell><CHReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/belgium" element={<SuperAdminShell><BEReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/belgium/:jurisdiction" element={<SuperAdminShell><BEReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/france" element={<SuperAdminShell><FRReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/france/:jurisdiction" element={<SuperAdminShell><FRReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/italy" element={<SuperAdminShell><ITReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/italy/:jurisdiction" element={<SuperAdminShell><ITReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/japan" element={<SuperAdminShell><JPReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/japan/:jurisdiction" element={<SuperAdminShell><JPReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/malaysia" element={<SuperAdminShell><MYReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/malaysia/:jurisdiction" element={<SuperAdminShell><MYReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/new-zealand" element={<SuperAdminShell><NZReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/new-zealand/:jurisdiction" element={<SuperAdminShell><NZReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/poland" element={<SuperAdminShell><PLReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/poland/:jurisdiction" element={<SuperAdminShell><PLReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/saudi-arabia" element={<SuperAdminShell><SAReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/saudi-arabia/:jurisdiction" element={<SuperAdminShell><SAReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/south-africa" element={<SuperAdminShell><ZAReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/south-africa/:jurisdiction" element={<SuperAdminShell><ZAReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/united-arab-emirates" element={<SuperAdminShell><AEReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/united-arab-emirates/:jurisdiction" element={<SuperAdminShell><AEReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/spain" element={<SuperAdminShell><ESReportTemplatesPage /></SuperAdminShell>} />
      <Route path="/super-admin/report-templates/spain/:jurisdiction" element={<SuperAdminShell><ESReportTemplatesPage /></SuperAdminShell>} />
        <Route
          path="/super-admin/finance"
          element={
            <SuperAdminShell>
              <FundingPaymentsPage />
            </SuperAdminShell>
          }
        />
        <Route
          path="/super-admin/reports"
          element={
            <SuperAdminShell>
              <ReportsPage />
            </SuperAdminShell>
          }
        />
        <Route
          path="/super-admin/settings"
          element={
            <SuperAdminShell>
              <SettingsPage />
            </SuperAdminShell>
          }
        />

        {/* Command Center — Zoiko Commercial / Payroll Operations / Platform */}
        <Route path="/super-admin/plans-entitlements" element={<SuperAdminShell><PlansEntitlementsPage /></SuperAdminShell>} />
        <Route path="/super-admin/revenue-collections" element={<SuperAdminShell><RevenueCollectionsPage /></SuperAdminShell>} />
        <Route path="/super-admin/alerts" element={<SuperAdminShell><AlertsIncidentsPage /></SuperAdminShell>} />
        <Route path="/super-admin/subscriptions-billing" element={<SuperAdminShell><SubscriptionsBillingPage /></SuperAdminShell>} />
        <Route path="/super-admin/order-forms" element={<SuperAdminShell><OrderFormsPage /></SuperAdminShell>} />
        <Route path="/super-admin/payroll-runs" element={<SuperAdminShell><PayrollRunsMonitorPage /></SuperAdminShell>} />
        <Route path="/super-admin/filings-remittances" element={<SuperAdminShell><FilingsRemittancesPage /></SuperAdminShell>} />
        <Route path="/super-admin/exceptions-reconciliation" element={<SuperAdminShell><ExceptionsReconciliationPage /></SuperAdminShell>} />
        <Route path="/super-admin/service-health" element={<SuperAdminShell><ServiceHealthPage /></SuperAdminShell>} />
        <Route path="/super-admin/integrations" element={<SuperAdminShell><IntegrationsPage /></SuperAdminShell>} />
        <Route path="/super-admin/security-audit" element={<SuperAdminShell><SecurityAuditPage /></SuperAdminShell>} />

        {/* Legacy paths — permanent redirects so old links/bookmarks keep working */}
        <Route path="/dashboard" element={<Navigate to="/super-admin/dashboard" replace />} />
        <Route path="/users" element={<Navigate to="/super-admin/users" replace />} />
        <Route path="/statutory-rates" element={<Navigate to="/super-admin/statutory-rates" replace />} />
        <Route path="/organizations" element={<Navigate to="/super-admin/organizations" replace />} />
        <Route path="/settings" element={<Navigate to="/super-admin/settings" replace />} />
        <Route
          path="/payroll"
          element={
            <PayrollShell>
              <ZoikoPayrollModule />
            </PayrollShell>
          }
        />
        <Route
          path="/payroll/*"
          element={
            <PayrollShell>
              <ZoikoPayrollModule />
            </PayrollShell>
          }
        />
        <Route
          path="/organization-admin/organization"
          element={
            <PayrollShell>
              <OrgAdminOrganizationPage />
            </PayrollShell>
          }
        />
        <Route
          path="/hr-admin/my-organization"
          element={
            <PayrollShell>
              <OrgAdminOrganizationPage />
            </PayrollShell>
          }
        />
        <Route
          path="/super-admin/support-access"
          element={
            <SuperAdminShell>
              <SupportAccessPage />
            </SuperAdminShell>
          }
        />
        <Route
          path="/organization-admin/support-access"
          element={
            <PayrollShell>
              <OrganizationSupportAccessPage />
            </PayrollShell>
          }
        />
        {/* Security & privacy plane (ZP-PRIV D/E/F). ProtectedRoute keeps each
            role on its own screens; each page also fails closed by role and
            the server is the control. */}
        <Route path="/super-admin/audit-explorer" element={<SuperAdminShell><AuditExplorerPage /></SuperAdminShell>} />
        <Route path="/super-admin/privileged-inventory" element={<SuperAdminShell><PrivilegedInventoryPage /></SuperAdminShell>} />
        <Route path="/super-admin/machine-clients" element={<SuperAdminShell><MachineClientsPage /></SuperAdminShell>} />
        <Route path="/super-admin/privacy-assurance" element={<SuperAdminShell><PrivacyAssurancePage /></SuperAdminShell>} />
        <Route path="/organization-admin/security-activity" element={<PayrollShell><SecurityActivityPage /></PayrollShell>} />
        <Route path="/organization-admin/api-clients" element={<PayrollShell><ApiClientsPage /></PayrollShell>} />
        <Route path="/organization-admin/data-governance" element={<PayrollShell><DataGovernancePage /></PayrollShell>} />
        <Route
          path="/organization-admin/scope"
          element={
            <PayrollShell>
              <ScopePage />
            </PayrollShell>
          }
        />
        <Route
          path="/payroll/employer-statutory"
          element={
            <PayrollShell>
              <EmployerStatutoryPage />
            </PayrollShell>
          }
        />
        <Route path="/account/security" element={<AccountSecurityRoute />} />
        <Route path="/support-session" element={<SupportSessionPage />} />
        <Route
          path="/payroll/assist-admin"
          element={
            <PayrollShell>
              <AssistAdminPage />
            </PayrollShell>
          }
        />
        <Route
          path="/organization-admin/team"
          element={
            <PayrollShell>
              <TeamPage />
            </PayrollShell>
          }
        />
        <Route
          path="/organization-admin/subscription"
          element={
            <PayrollShell>
              <SubscriptionPage />
            </PayrollShell>
          }
        />
        <Route
          path="/hr-admin/subscription"
          element={
            <PayrollShell>
              <SubscriptionPage />
            </PayrollShell>
          }
        />
        {/* Dashboard + My Organization consolidated into one module — old
            dashboard URLs redirect so nothing that linked/bookmarked them breaks. */}
        <Route path="/organization-admin/dashboard" element={<Navigate to="/organization-admin/organization" replace />} />
        <Route path="/hr-admin/dashboard" element={<Navigate to="/hr-admin/my-organization" replace />} />
        <Route path="/" element={<LandingRedirect />} />
      </Route>
      <Route path="*" element={<LandingRedirect />} />
    </Routes>
    </Suspense>
    </>
  );
}
