import { api } from "./api";

export const getOrganizationDetails = () => api.get("/api/organizations/me/detail");
// Edit Organization sends only the profile fields that changed. Country, currency and state are never
// sent: the organization's jurisdiction is fixed (the server refuses changes from the Org Admin).
const ORG_PROFILE_API_KEYS = {
  name: "organization_name",
  companyType: "company_type",
  industry: "industry",
  address: "address",
  city: "city",
  email: "email",
  phone: "phone",
};
export const updateOrganizationDetails = (changes) => {
  const body = {};
  Object.entries(ORG_PROFILE_API_KEYS).forEach(([key, apiKey]) => {
    if (changes[key] !== undefined) body[apiKey] = changes[key];
  });
  // Only the registration IDs the admin changed (a blank clears one).
  if (changes.taxIdentifiers && Object.keys(changes.taxIdentifiers).length) body.tax_identifiers = changes.taxIdentifiers;
  return api.put("/api/organizations/me", body);
};
export const uploadOrganizationLogo = (file) => {
  const formData = new FormData();
  formData.append("file", file);
  return api.post("/api/organizations/me/logo", formData);
};
export const getOrganizationDashboardStats = () => api.get("/api/organizations/me/dashboard-stats");
export const getOrganizationActivity = async () => {
  try {
    const res = await api.get("/api/payroll/dashboard/activity", { params: { limit: 8 } });
    return Array.isArray(res) ? res : [];
  } catch {
    return [];
  }
};

// ── Team management (Org Admin only) ────────────────────────────────────────
// Org Admin can invite Payroll Admins into their organization. Employee
// self-service logins were removed from the platform, so "payroll_admin"
// is the only role an Org Admin is ever allowed to create here — the
// backend enforces the same restriction independently (can_create_role).
export const listOrgUsers = (params) => api.get("/api/auth/admin/users", { params });

export const invitePayrollAdmin = ({ email, firstName, lastName, phone }) =>
  api.post("/api/auth/admin/users", {
    email,
    first_name: firstName,
    last_name: lastName,
    phone: phone || undefined,
    role: "payroll_admin",
    send_invite: true,
  });

export const deactivateOrgUser = (userId) => api.delete(`/api/auth/admin/users/${userId}`);

export const resendUserInvite = (userId) => api.post(`/api/auth/admin/users/${userId}/resend-invite`);
