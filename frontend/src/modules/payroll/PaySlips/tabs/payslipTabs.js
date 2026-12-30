import {
  Activity, Archive, BadgeCheck, BarChart3, ClipboardCheck, FileText, GitCompare, Inbox, KeyRound,
  Lock, Mail, MailCheck, PlayCircle, Send, Settings2, SlidersHorizontal,
} from "lucide-react";

// Sub-sections of each Payslips main tab. `phase` marks a section whose
// capability is planned but not built yet (shown as such in the UI).

export const MANAGEMENT_SUBS = [
  { id: "all", label: "All Payslips", icon: FileText },
  { id: "generate", label: "Generate Payslips", icon: PlayCircle },
  { id: "review", label: "Review & Approval", icon: ClipboardCheck },
  { id: "published", label: "Published Payslips", icon: Send },
  { id: "cancelled", label: "Cancelled / Superseded", icon: Archive },
];

export const DISTRIBUTION_SUBS = [
  { id: "distribution", label: "Distribution", icon: Mail },
  { id: "email-history", label: "Email History", icon: MailCheck },
  { id: "requests", label: "Employee Requests", icon: Inbox },
  { id: "access", label: "Employee Access", icon: KeyRound },
  { id: "acknowledgements", label: "Acknowledgements", icon: BadgeCheck },
];

export const REPORT_SUBS = [
  { id: "reports", label: "Reports & Analytics", icon: BarChart3 },
  { id: "revisions", label: "Revision History", icon: GitCompare },
  { id: "audit", label: "Audit Logs", icon: Activity },
  { id: "general", label: "General Settings", icon: Settings2 },
  { id: "generation", label: "Generation & Distribution", icon: SlidersHorizontal },
  { id: "security", label: "Security & Access", icon: Lock },
];
