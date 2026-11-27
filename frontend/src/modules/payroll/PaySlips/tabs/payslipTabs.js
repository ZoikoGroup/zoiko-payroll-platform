import {
  Activity, Archive, BadgeCheck, BarChart3, ClipboardCheck, Eye, FileText, GitCompare, Globe2, Inbox, KeyRound,
  LayoutTemplate, Lock, Mail, MailCheck, Paintbrush, PlayCircle, Send, Settings2, ShieldCheck, SlidersHorizontal,
} from "lucide-react";

// Sub-sections of each Payslips main tab. `phase` marks a section whose
// capability is planned but not built yet (shown as such in the UI).

export const MANAGEMENT_SUBS = [
  { id: "all", label: "All Payslips", icon: FileText },
  { id: "generate", label: "Generate Payslips", icon: PlayCircle },
  { id: "review", label: "Review & Approval", icon: ClipboardCheck },
  { id: "published", label: "Published Payslips", icon: Send },
  { id: "cancelled", label: "Cancelled / Superseded", icon: Archive, phase: 6 },
];

export const DISTRIBUTION_SUBS = [
  { id: "distribution", label: "Distribution", icon: Mail },
  { id: "email-history", label: "Email History", icon: MailCheck },
  { id: "requests", label: "Employee Requests", icon: Inbox, phase: 5 },
  { id: "access", label: "Employee Access", icon: KeyRound, phase: 5 },
  { id: "acknowledgements", label: "Acknowledgements", icon: BadgeCheck, phase: 5 },
];

export const TEMPLATE_SUBS = [
  { id: "management", label: "Template Management", icon: LayoutTemplate },
  { id: "designer", label: "Template Designer", icon: Paintbrush },
  { id: "preview", label: "Preview", icon: Eye },
  { id: "jurisdiction", label: "Jurisdiction Mapping", icon: Globe2 },
  { id: "compliance", label: "Compliance Validation", icon: ShieldCheck },
];

export const REPORT_SUBS = [
  { id: "reports", label: "Reports & Analytics", icon: BarChart3 },
  { id: "revisions", label: "Revision History", icon: GitCompare, phase: 6 },
  { id: "audit", label: "Audit Logs", icon: Activity },
  { id: "general", label: "General Settings", icon: Settings2 },
  { id: "generation", label: "Generation & Distribution", icon: SlidersHorizontal },
  { id: "security", label: "Security & Access", icon: Lock },
];
