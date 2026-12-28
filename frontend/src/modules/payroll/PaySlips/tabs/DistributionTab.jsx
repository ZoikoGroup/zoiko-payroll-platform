import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Mail, Send, Settings2 } from "lucide-react";
import ConfirmDialog from "../../../../components/ConfirmDialog";
import { DISTRIBUTION_SUBS } from "./payslipTabs";
import EmailHistoryPanel from "./EmailHistoryPanel";
import { AcknowledgementsPanel, EmployeeAccessPanel, RequestsPanel } from "./EmployeeServicesPanels";
import { getEmailSettings, getPayslipsPage, sendPayslipEmails } from "../../../../service/payrollService";
import { useToast } from "../../ToastContext";
import { LIFECYCLE } from "../payslipLifecycle";
import { btnGhost, btnPrimary, cardCls, SectionHeader, selectCls, SubTabs } from "../PayslipsUi";

const PUBLISHED_RUN = new Set(["Paid", "Closed"]);
const BULK_CHUNK = 500;   // the server's per-request cap

// Distribution & Employee Services. Payslips are emailed automatically (PDF
// attached) when a run is marked Paid and "Notify on payslip ready" is on;
// here an administrator can also email a published run or payslip again and
// follow every delivery in Email History. Only published payslips can ever
// be emailed — the server enforces it. Each email carries the employee's
// personal link; Employee Access / Requests / Acknowledgements manage it.
export default function DistributionTab({ sub, onSub, data, initialStatus = "", onView, openRequests = 0 }) {
  const navigate = useNavigate();
  const { addToast } = useToast();
  const [settings, setSettings] = useState(null);
  const [error, setError] = useState(null);
  const [runId, setRunId] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [sending, setSending] = useState(false);

  useEffect(() => {
    if (sub !== "distribution") return;
    getEmailSettings().then(setSettings).catch((err) => setError(err.message || "Could not read the email settings."));
  }, [sub]);

  const publishedRuns = (data?.runs || []).filter((r) => PUBLISHED_RUN.has(r.status));
  const run = publishedRuns.find((r) => String(r.id) === runId);

  async function emailRun() {
    setConfirming(false);
    setSending(true);
    try {
      const ids = [];
      for (let page = 1; ; page += 1) {
        const res = await getPayslipsPage({ runId: run.id, status: LIFECYCLE.PUBLISHED, page, pageSize: 200 });
        (res?.items || []).forEach((p) => ids.push(p.id));
        if (!res?.items?.length || ids.length >= (res?.total || 0)) break;
      }
      if (ids.length === 0) {
        addToast?.("This run has no published payslips to email.", "error");
        return;
      }
      let queued = 0;
      const skipped = [];
      for (let i = 0; i < ids.length; i += BULK_CHUNK) {
        const out = await sendPayslipEmails(ids.slice(i, i + BULK_CHUNK));
        queued += out?.queued || 0;
        skipped.push(...(out?.skipped || []));
      }
      addToast?.(`${queued} payslip emails queued for ${run.period}${skipped.length ? `, ${skipped.length} skipped (${skipped[0].reason})` : ""}. Follow delivery under Email History.`,
        queued ? "success" : "error");
    } catch (err) {
      addToast?.(err.message || "The run's payslips could not be emailed.", "error");
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="space-y-4">
      <SubTabs tabs={DISTRIBUTION_SUBS.map((t) => (t.id === "requests" ? { ...t, badge: openRequests } : t))} active={sub} onChange={onSub} label="Distribution and employee services sections" />

      {sub === "distribution" && (
        <>
          <div className={`${cardCls} p-5 space-y-4`}>
            <SectionHeader icon={Mail} title="Distribution"
              description="When a payroll run is marked Paid, each employee with an email address receives their payslip PDF through the platform's central email service. Every send — automatic or manual — is listed under Email History with its delivery status.">
              <button type="button" className={btnGhost} onClick={() => navigate("/payroll/policy?tab=integrations")}><Settings2 size={12} /> Email settings</button>
            </SectionHeader>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              <Fact label="Automatic payslip email on Paid"
                value={error ? "Unknown" : settings ? (settings.notifyPayslipReady ? "On" : "Off") : "…"}
                note={error || "Changed under Policy › Email settings."} />
              <Fact label="Sent from" value={settings ? (settings.senderEmail || settings.fromEmail || "Platform default sender") : "…"}
                note="Custom SMTP, if configured, is used for every payroll email." />
            </div>
          </div>

          <div className={`${cardCls} p-5 space-y-3`}>
            <SectionHeader icon={Send} title="Email a published run"
              description="Send (or send again) every published payslip of a run that is Paid or Closed. Each email is a new, separately tracked attempt; employees without an email address are skipped and reported." />
            {publishedRuns.length === 0 ? (
              <p className="text-[12px] text-foreground-muted">No payroll run is Paid or Closed yet, so there is nothing that may be emailed.</p>
            ) : (
              <div className="flex flex-wrap items-center gap-2">
                <select aria-label="Published payroll run" value={runId} onChange={(e) => setRunId(e.target.value)} className={selectCls}>
                  <option value="">Choose a run…</option>
                  {publishedRuns.map((r) => <option key={r.id} value={r.id}>{r.period} · {r.status}</option>)}
                </select>
                <button type="button" className={btnPrimary} disabled={!run || sending} onClick={() => setConfirming(true)}>
                  <Mail size={13} /> {sending ? "Queuing…" : "Email all payslips"}
                </button>
              </div>
            )}
            <p className="text-[11px] text-foreground-muted">
              Single payslips can be emailed from Payslip Management (envelope icon, or select several). Scheduled sending is
              not available: emails go out immediately after you confirm.
            </p>
          </div>
        </>
      )}

      {sub === "email-history" && <EmailHistoryPanel key={initialStatus} initialStatus={initialStatus} onView={onView} />}

      {sub === "requests" && <RequestsPanel onView={onView} />}
      {sub === "access" && <EmployeeAccessPanel employees={data?.employees || []} />}
      {sub === "acknowledgements" && <AcknowledgementsPanel periods={data?.facets?.periods || []} onView={onView} />}

      {confirming && run && (
        <ConfirmDialog
          title="Email this run's payslips?"
          message={`Every published payslip of ${run.period} will be emailed to its employee now, with the PDF attached. Employees who already received it will get it again.`}
          confirmLabel="Email payslips"
          onConfirm={emailRun}
          onClose={() => setConfirming(false)}
        />
      )}
    </div>
  );
}

function Fact({ label, value, note }) {
  return (
    <div className="rounded-[12px] border border-border p-4">
      <p className="text-[11px] font-semibold uppercase tracking-wider text-foreground-muted">{label}</p>
      <p className="mt-1 text-[15px] font-bold text-foreground">{value}</p>
      {note && <p className="mt-1 text-[11px] text-foreground-muted">{note}</p>}
    </div>
  );
}
