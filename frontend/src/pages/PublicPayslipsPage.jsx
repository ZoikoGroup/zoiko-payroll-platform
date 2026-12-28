import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { CheckCircle2, Download, Eye, FileText, Inbox, Loader2, Send, TriangleAlert } from "lucide-react";
import {
  acknowledgePublicPayslip, fetchPublicPayslipPdf, getPublicPayslips, raisePublicPayslipRequest,
} from "../service/payrollService";
import zoikoPayrollLogo from "../assets/zoiko-payroll-logo.png";

// Public, no-login page an employee reaches from the personal link in their
// payslip email (/payslips/view/:token). The token is the only credential:
// the server shows ONLY this employee's published payslips. Viewing or
// acknowledging a payslip is a record of access — never proof of payment.

const card = "rounded-[16px] border border-border bg-surface p-5 shadow-[0_1px_3px_rgba(0,0,0,0.04)]";
const inputClass =
  "w-full rounded-[10px] border border-border bg-surface px-3 py-2.5 text-[14px] text-foreground focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/20";
const STATUS_STYLE = {
  open: "bg-warning/10 text-warning", approved: "bg-info/10 text-info",
  rejected: "bg-error/10 text-error", resolved: "bg-success/10 text-success",
};
const STATUS_LABEL = {
  open: "Open, waiting for payroll", approved: "Approved", rejected: "Rejected", resolved: "Resolved",
};
const NEEDS_PAYSLIP = new Set(["duplicate", "correction"]);

const money = (value, currency) => {
  try {
    return new Intl.NumberFormat(undefined, { style: "currency", currency: currency || "USD" }).format(value || 0);
  } catch {
    return `${currency || ""} ${Number(value || 0).toFixed(2)}`;
  }
};
const day = (iso) => (iso ? new Date(iso).toLocaleDateString(undefined, { dateStyle: "medium" }) : "—");

export default function PublicPayslipsPage() {
  const { token } = useParams();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(null);
  // Top banner: errors only (a payslip that would not open, an acknowledgement that failed).
  const [notice, setNotice] = useState("");
  // Shown under Send request, where the employee is looking.
  const [requestSent, setRequestSent] = useState(null);     // null | { emailed }
  const [reqType, setReqType] = useState("");
  const [reqPayslip, setReqPayslip] = useState("");
  const [reqMessage, setReqMessage] = useState("");
  const [reqError, setReqError] = useState("");

  // The link must never leak to another site through the Referer header.
  useEffect(() => {
    const meta = document.createElement("meta");
    meta.name = "referrer";
    meta.content = "no-referrer";
    document.head.appendChild(meta);
    return () => { document.head.removeChild(meta); };
  }, []);

  useEffect(() => {
    let cancelled = false;
    getPublicPayslips(token)
      .then((res) => { if (!cancelled) setData(res); })
      .catch((err) => { if (!cancelled) setError(err.message || "This link is not valid."); });
    return () => { cancelled = true; };
  }, [token]);

  async function openPdf(p, download) {
    setBusy(`${download ? "dl" : "view"}-${p.id}`);
    setNotice("");
    // Opened before the request so the browser does not block it as a pop-up.
    const win = download ? null : window.open("", "_blank");
    try {
      const blob = await fetchPublicPayslipPdf(token, p.id, download);
      const url = URL.createObjectURL(blob);
      if (download) {
        const a = document.createElement("a");
        a.href = url;
        a.download = `${p.payslipNumber || `payslip-${p.id}`}.pdf`;
        a.click();
      } else if (win) {
        win.opener = null;
        win.location.href = url;
      }
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (err) {
      win?.close();
      setNotice(err.message || "The payslip could not be opened.");
    } finally {
      setBusy(null);
    }
  }

  async function acknowledge(p) {
    setBusy(`ack-${p.id}`);
    setNotice("");
    try {
      const out = await acknowledgePublicPayslip(token, p.id);
      setData((d) => ({ ...d, payslips: d.payslips.map((x) => (x.id === p.id ? { ...x, acknowledgedAt: out.acknowledgedAt } : x)) }));
    } catch (err) {
      setNotice(err.message || "Could not record your acknowledgement.");
    } finally {
      setBusy(null);
    }
  }

  async function submitRequest(e) {
    e.preventDefault();
    setReqError("");
    setRequestSent(null);
    if (!reqType) { setReqError("Choose what you need."); return; }
    if (NEEDS_PAYSLIP.has(reqType) && !reqPayslip) { setReqError("Choose the payslip this is about."); return; }
    setBusy("request");
    try {
      const created = await raisePublicPayslipRequest(token, reqType, reqPayslip ? Number(reqPayslip) : null, reqMessage.trim());
      setData((d) => ({ ...d, requests: [created, ...(d.requests || [])] }));
      setReqType(""); setReqPayslip(""); setReqMessage("");
      setRequestSent({ emailed: created.emailed === true });
    } catch (err) {
      setReqError(err.message || "Your request could not be sent.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="min-h-screen bg-background px-4 py-10">
      <div className="mx-auto w-full max-w-3xl space-y-5">
        <div className="flex justify-center"><img src={zoikoPayrollLogo} alt="Zoiko Payroll" className="h-9" /></div>

        {error ? (
          <div className={`${card} flex flex-col items-center gap-3 py-8 text-center`}>
            <TriangleAlert className="h-10 w-10 text-warning" aria-hidden="true" />
            <h1 className="text-[17px] font-bold text-foreground">This link can&apos;t be used</h1>
            <p className="max-w-sm text-[14px] text-foreground-muted">{error}</p>
          </div>
        ) : !data ? (
          <div className={`${card} flex items-center justify-center gap-2 py-10 text-foreground-muted`}>
            <Loader2 className="h-5 w-5 animate-spin" aria-hidden="true" /> Loading your payslips…
          </div>
        ) : (
          <>
            <div className={card}>
              <h1 className="text-[20px] font-bold text-foreground">Your payslips</h1>
              <p className="mt-1 text-[14px] text-foreground-muted">
                {data.employee}{data.organization ? ` · ${data.organization}` : ""}. This personal link expires on {day(data.expiresAt)} —
                please don&apos;t share it.
              </p>
            </div>

            {notice && (
              <div className="flex items-start gap-2 rounded-[12px] border border-error/30 bg-error/5 px-4 py-3 text-[13px] text-error" role="alert">
                <TriangleAlert size={15} className="mt-0.5 shrink-0" aria-hidden="true" /> {notice}
              </div>
            )}

            <div className={card}>
              <h2 className="mb-3 flex items-center gap-2 text-[15px] font-bold text-foreground"><FileText size={16} aria-hidden="true" /> Published payslips</h2>
              {data.payslips.length === 0 ? (
                <p className="text-[13px] text-foreground-muted">No payslip has been published for you yet.</p>
              ) : (
                <ul className="divide-y divide-border">
                  {data.payslips.map((p) => (
                    <li key={p.id} className="flex flex-wrap items-center gap-3 py-3">
                      <div className="min-w-[180px] flex-1">
                        <p className="text-[14px] font-semibold text-foreground">{p.period}</p>
                        <p className="text-[12px] text-foreground-muted">
                          {p.payslipNumber || `Payslip ${p.id}`} · paid {day(p.payDate)} · net {money(p.netPay, p.currency)}
                        </p>
                      </div>
                      <button type="button" onClick={() => openPdf(p, false)} disabled={busy === `view-${p.id}`}
                        className="flex items-center gap-1 rounded-[8px] px-2.5 py-1.5 text-[12px] font-semibold text-foreground hover:bg-surface-muted disabled:opacity-50">
                        <Eye size={13} aria-hidden="true" /> View
                      </button>
                      <button type="button" onClick={() => openPdf(p, true)} disabled={busy === `dl-${p.id}`}
                        className="flex items-center gap-1 rounded-[8px] px-2.5 py-1.5 text-[12px] font-semibold text-foreground hover:bg-surface-muted disabled:opacity-50">
                        <Download size={13} aria-hidden="true" /> Download
                      </button>
                      {p.acknowledgedAt ? (
                        <span className="flex items-center gap-1 text-[12px] font-semibold text-success">
                          <CheckCircle2 size={13} aria-hidden="true" /> Acknowledged {day(p.acknowledgedAt)}
                        </span>
                      ) : data.acknowledgementEnabled !== false && (
                        <button type="button" onClick={() => acknowledge(p)} disabled={busy === `ack-${p.id}`}
                          className="flex items-center gap-1 rounded-[8px] bg-primary px-2.5 py-1.5 text-[12px] font-semibold text-white hover:opacity-90 disabled:opacity-50">
                          <CheckCircle2 size={13} aria-hidden="true" /> I have received this payslip
                        </button>
                      )}
                    </li>
                  ))}
                </ul>
              )}
              <p className="mt-3 text-[11px] text-foreground-muted">
                Acknowledging only confirms that you received the payslip. It does not confirm that salary was paid or that the figures are correct.
              </p>
            </div>

            {data.requestsEnabled !== false && (
            <div className={card}>
              <h2 className="mb-3 flex items-center gap-2 text-[15px] font-bold text-foreground"><Inbox size={16} aria-hidden="true" /> Ask payroll</h2>
              <form onSubmit={submitRequest} className="space-y-3">
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <label className="text-[12px] font-semibold text-foreground-muted">What do you need?
                    <select value={reqType} onChange={(e) => { setReqType(e.target.value); setRequestSent(null); }} className={`${inputClass} mt-1`}>
                      <option value="">Choose…</option>
                      {(data.requestTypes || []).map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
                    </select>
                  </label>
                  <label className="text-[12px] font-semibold text-foreground-muted">Payslip {NEEDS_PAYSLIP.has(reqType) ? "(required)" : "(optional)"}
                    <select value={reqPayslip} onChange={(e) => setReqPayslip(e.target.value)} className={`${inputClass} mt-1`}>
                      <option value="">None</option>
                      {data.payslips.map((p) => <option key={p.id} value={p.id}>{p.period}</option>)}
                    </select>
                  </label>
                </div>
                <label className="block text-[12px] font-semibold text-foreground-muted">Details (optional)
                  <textarea value={reqMessage} onChange={(e) => setReqMessage(e.target.value)} maxLength={1000} rows={3}
                    className={`${inputClass} mt-1`} placeholder="For example: which month, or what looks wrong." />
                </label>
                {reqError && <p className="text-[12px] text-error" role="alert">{reqError}</p>}
                <button type="submit" disabled={busy === "request"}
                  className="flex items-center gap-1.5 rounded-[10px] bg-primary px-4 py-2 text-[13px] font-semibold text-white hover:opacity-90 disabled:opacity-50">
                  <Send size={13} aria-hidden="true" /> {busy === "request" ? "Sending…" : "Send request"}
                </button>
                <div aria-live="polite">
                  {requestSent && (
                    <p className="flex items-start gap-2 rounded-[10px] border border-success/30 bg-success/5 px-3 py-2.5 text-[13px] text-success">
                      <CheckCircle2 size={15} className="mt-0.5 shrink-0" aria-hidden="true" />
                      <span>
                        Request sent.{requestSent.emailed ? " We’ve emailed you a confirmation." : ""} The payroll team&apos;s
                        reply will appear below{requestSent.emailed ? " and in your email" : ""}.
                      </span>
                    </p>
                  )}
                </div>
              </form>
              {(data.requests || []).length > 0 && (
                <ul className="mt-4 divide-y divide-border border-t border-border">
                  {data.requests.map((r) => (
                    <li key={r.id} className="py-2.5 text-[13px]">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-foreground">{r.typeLabel}</span>
                        <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${STATUS_STYLE[r.status] || ""}`}>{STATUS_LABEL[r.status] || r.status}</span>
                        <span className="text-[11px] text-foreground-muted">{day(r.createdAt)}</span>
                      </div>
                      {(() => {
                        const about = r.payslipId ? data.payslips.find((p) => p.id === r.payslipId) : null;
                        return about ? <p className="mt-1 text-[12px] text-foreground-muted">Payslip: {about.period}</p> : null;
                      })()}
                      {r.message && <p className="mt-1 break-words text-[12px] text-foreground-muted">You wrote: {r.message}</p>}
                      {r.resolutionNote && <p className="mt-1 text-[12px] text-foreground-muted">Payroll: {r.resolutionNote}</p>}
                    </li>
                  ))}
                </ul>
              )}
            </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
