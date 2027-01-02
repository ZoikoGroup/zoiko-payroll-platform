import { useState } from "react";
import { Link } from "react-router-dom";
import { Download, CheckCircle2, AlertTriangle, ExternalLink, FileArchive, RefreshCw } from "lucide-react";
import { currency as wholeCurrency } from "./pdfGenerators";
import {
  buildReportSections, buildReportTable, downloadFormPdf, downloadGeneratedReportAs, downloadReportSectionAs, formPdfRegion,
} from "./templateReportRenderer";
import { downloadReportCertificatesZip } from "../../../service/payrollService";
import { useToast } from "../ToastContext";
import { formatMoneyForCountry, getCountryNameFromCode } from "../../../utils/currency";
import { formatDateTimeShort } from "./reportsUi";
import { CENTS_COUNTRIES, isIncomplete, reconciliationLabel, showsOwnSectionsOnly, splitValidation } from "./reportActions";
import { regenerator } from "./regenerateReport";

// Caribbean, Belgium, NZ / IE / HK / AE, UK, Canada, US and Australia reports show cents, in the country's own money
// style (as payslips and the form PDFs do); the others keep whole amounts.
const moneyFor = (report) => (CENTS_COUNTRIES.has(report?.jurisdictionCountry)
  ? (value, code) => formatMoneyForCountry(value, code, report.jurisdictionCountry)
  : wholeCurrency);

const actionLinkCls = "inline-flex items-center gap-1 rounded-[8px] border border-warning/40 bg-surface px-2.5 py-1 text-[12px] font-semibold text-foreground hover:bg-surface-muted";

// The values nobody has entered yet, each with a button to the screen where it goes. The screens open in a new tab, so
// the report stays here for "Generate again".
function ActionNeeded({ report, onRegenerated }) {
  const { addToast } = useToast() || {};
  const [busy, setBusy] = useState(false);
  const [showAll, setShowAll] = useState({});
  const { actions } = splitValidation(report);
  if (!actions.length) return null;
  const incomplete = isIncomplete(report);
  const again = onRegenerated ? regenerator(report) : null;

  async function handleAgain() {
    setBusy(true);
    try {
      const fresh = await again();
      const left = splitValidation(fresh).actions.length;
      addToast?.(left ? `Generated again as report #${fresh.id}. ${left} item${left === 1 ? "" : "s"} still to enter.`
        : `Generated again as report #${fresh.id}. Nothing is missing.`, left ? "info" : "success");
      onRegenerated(fresh);
    } catch (err) {
      addToast?.(err.message || "The report could not be generated again.", "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section role="alert" data-testid="report-action-needed" className="space-y-3 rounded-[14px] border border-warning/40 bg-warning/10 p-4">
      <div>
        <h4 className="flex items-center gap-2 text-[14px] font-bold text-foreground">
          <AlertTriangle size={16} className="shrink-0 text-warning" aria-hidden="true" />
          {incomplete ? "Action needed: this report is incomplete" : "Action needed"}
        </h4>
        <p className="mt-1 text-[12px] text-foreground-secondary">
          Enter the values below, then generate the report again. Payroll is not affected.
        </p>
      </div>
      <ul className="space-y-3">
        {actions.map((a) => {
          const key = `${a.code}-${a.message}`;
          const links = showAll[key] ? [...a.links, ...a.more] : a.links;
          return (
            <li key={key} className="space-y-1.5">
              <p className="text-[12px] text-foreground">{a.message}</p>
              <div className="flex flex-wrap items-center gap-1.5">
                {links.map((l) => (
                  <Link key={l.to} to={l.to} target="_blank" rel="noopener" className={actionLinkCls}>
                    {l.label} <ExternalLink size={11} aria-hidden="true" /><span className="sr-only">(opens in a new tab)</span>
                  </Link>
                ))}
                {!showAll[key] && a.more.length > 0 && (
                  <button type="button" onClick={() => setShowAll((s) => ({ ...s, [key]: true }))}
                    className="px-1 text-[12px] font-semibold text-primary hover:underline">+ {a.more.length} more</button>
                )}
              </div>
            </li>
          );
        })}
      </ul>
      {again ? (
        <button type="button" onClick={handleAgain} disabled={busy} data-testid="report-generate-again"
          className="inline-flex items-center gap-1.5 rounded-[12px] bg-primary px-3.5 py-2 text-[13px] font-bold text-white hover:bg-primary-hover disabled:opacity-50">
          <RefreshCw size={12} className={busy ? "animate-spin" : ""} aria-hidden="true" /> {busy ? "Generating…" : "Generate again"}
        </button>
      ) : (
        <p className="text-[12px] text-foreground-secondary">To update it, generate the report again from its form on the Reports page.</p>
      )}
    </section>
  );
}

// Detail sections (deductee rows, monthly TDS, challans, reconciliation,
// annexure, Part B) and the backend's validation messages — shown as stored,
// each with its own CSV / Excel export.
function ReportSections({ report, currencyCode }) {
  const { sections, details, blocks, partB, partBNotRecorded, notes } = buildReportSections(report);
  const validation = splitValidation(report).notes;      // the values still to enter are in "Action needed" above
  const formatCurrency = moneyFor(report);
  if (!sections.length && !details.length && !blocks.length && !partB && !partBNotRecorded && !validation.length
      && !notes.length) return null;
  // A missing amount (e.g. a claim not yet allowed) shows "—", never ₹0.
  const show = (value, type) => (value == null || value === "" ? "—" : type === "currency" && typeof value === "number" ? formatCurrency(value, currencyCode) : value);
  return (
    <div className="space-y-3" data-testid="report-sections">
      {notes.map((n) => (
        <p key={n} className="rounded-[12px] bg-surface-muted px-3.5 py-2.5 text-[12px] text-foreground-secondary">{n}</p>
      ))}
      {validation.map((v) => (
        <p key={`${v.code}-${v.message}`}
           className={`rounded-[12px] px-3.5 py-2.5 text-[12px] ${v.level === "ERROR" ? "bg-error/10 text-error" : v.level === "INFO" ? "bg-primary/10 text-foreground" : "bg-warning/10 text-foreground"}`}>
          {v.message}
        </p>
      ))}
      {details.length > 0 && (
        <div className="grid grid-cols-1 gap-x-4 gap-y-2 rounded-[12px] border border-border-light px-3 py-2.5 sm:grid-cols-2"
             data-testid="report-details">
          {details.map((d) => (
            <div key={d.key}>
              <p className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">{d.label}</p>
              <p className="text-[12px] font-medium text-foreground">{show(d.value, d.type)}</p>
            </div>
          ))}
        </div>
      )}
      {blocks.map((block) => (
        <div key={block.key} className="rounded-[12px] border border-border-light">
          <p className="px-3 py-2 text-[12px] font-bold text-foreground">{block.title}</p>
          <table className="w-full text-[12px]">
            <tbody className="divide-y divide-border-light">
              {block.rows.map((r) => (
                <tr key={r.key}>
                  <td className="px-3 py-1.5 text-foreground-secondary">{r.label}</td>
                  <td className="px-3 py-1.5 text-right font-medium text-foreground">{show(r.value, r.type)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
      {partB && (
        <div className="rounded-[12px] border border-border-light">
          <p className="px-3 py-2 text-[12px] font-bold text-foreground">Part B — salary and tax computation</p>
          <table className="w-full text-[12px]">
            <tbody className="divide-y divide-border-light">
              {partB.map((r) => (
                <tr key={r.item}>
                  <td className="px-3 py-1.5 text-foreground-secondary">{r.item}</td>
                  <td className="px-3 py-1.5 text-right font-medium text-foreground">
                    {typeof r.value === "number" ? formatCurrency(r.value, currencyCode) : (r.value ?? "—")}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {partBNotRecorded && (
        <p className="rounded-[12px] bg-warning/10 px-3.5 py-2.5 text-[12px] text-foreground">Part B: not recorded.</p>
      )}
      {sections.map((section) => (
        <div key={section.key} className="rounded-[12px] border border-border-light">
          <div className="flex items-center justify-between px-3 py-2">
            <p className="text-[12px] font-bold text-foreground">{section.title} ({section.rows.length})</p>
            <div className="flex gap-2">
              <button onClick={() => downloadReportSectionAs(report, section, "xlsx")}
                      className="flex items-center gap-1 text-[11px] font-semibold text-primary hover:underline">
                <Download size={11} /> Excel
              </button>
              <button onClick={() => downloadReportSectionAs(report, section, "csv")}
                      className="flex items-center gap-1 text-[11px] font-semibold text-primary hover:underline">
                <Download size={11} /> CSV
              </button>
            </div>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-[12px]">
              <thead className="bg-surface-muted">
                <tr>{section.columns.map((c) => <th key={c.key} className="px-3 py-2 text-left font-bold text-foreground-muted whitespace-nowrap">{c.label}</th>)}</tr>
              </thead>
              <tbody className="divide-y divide-border-light">
                {section.rows.slice(0, 12).map((row, i) => (
                  <tr key={row.payslipId ?? row.id ?? `${section.key}-${i}`}>
                    {section.columns.map((c) => (
                      <td key={c.key} className="px-3 py-2 whitespace-nowrap text-foreground-secondary">{show(c.accessor(row), c.fieldType)}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {section.note && <p className="px-3 py-2 text-[11px] text-foreground-muted">{section.note}</p>}
          {section.rows.length > 12 && (
            <p className="px-3 py-2 text-[11px] text-foreground-disabled">+ {section.rows.length - 12} more — export for all rows.</p>
          )}
        </div>
      ))}
    </div>
  );
}

function Row({ label, value }) {
  return (
    <div>
      <p className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">{label}</p>
      <p className="text-sm font-semibold text-foreground">{value ?? "—"}</p>
    </div>
  );
}

// Shown immediately after a successful "Generate Report" — every field
// here is read directly off the GeneratedReport record the backend
// returned, including templateVersion, which stays whatever version was
// ACTUALLY used at generation time even if a newer one is published later
// (see ReportsPage's history table, which applies the same rule).
export default function GeneratedReportPreview({ report, formName, currencyCode = "INR", onRegenerated }) {
  const { addToast } = useToast() || {};
  const [downloadingZip, setDownloadingZip] = useState(false);
  const [downloadingForm, setDownloadingForm] = useState(false);
  if (!report) return null;
  const formatCurrency = moneyFor(report);
  // Text ("Not recorded") as stored and a missing amount as "—": neither is an amount of 0.
  const cell = (value, type) => (value == null || value === "" ? "—"
    : type === "currency" && !Number.isNaN(Number(value)) ? formatCurrency(value, currencyCode) : value);
  // India / UK / Canada forms: the form-style PDF is the download (one
  // employee per report, so never a ZIP; the plain table PDF would only list
  // the template's fields).
  const hasFormPdf = Boolean(formPdfRegion(report));
  const { columns, rows } = buildReportTable(report);
  const reconciliationStatus = report.reconciliation?.status;
  const reconciliationOk = reconciliationStatus === "MATCH";
  const isPerEmployee = report.documentScope === "PER_EMPLOYEE";

  async function handleDownloadFormPdf() {
    setDownloadingForm(true);
    try {
      await downloadFormPdf(report);
    } catch (err) {
      addToast?.(err.message || "Failed to download the form PDF.", "error");
    } finally {
      setDownloadingForm(false);
    }
  }

  async function handleTableDownload(format) {
    try {
      await downloadGeneratedReportAs(report, format);   // PDF / Excel load on demand: a failure must reach the toast
    } catch (err) {
      addToast?.(err.message || "Failed to download the report.", "error");
    }
  }

  async function handleDownloadZip() {
    setDownloadingZip(true);
    try {
      await downloadReportCertificatesZip(report.id);
    } catch {
      addToast?.("Failed to download certificates.", "error");
    } finally {
      setDownloadingZip(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center flex-wrap justify-between gap-3">
        <h3 className="text-[15px] font-bold text-foreground">
          {formName || report.reportType}
          <span className="ml-2 text-[12px] font-medium text-foreground-muted">#{report.id}</span>
        </h3>
        <div className="flex flex-wrap items-center gap-2">
          {hasFormPdf && (
            <button
              onClick={handleDownloadFormPdf} disabled={downloadingForm} data-testid="india-form-pdf"
              className="flex items-center gap-1.5 rounded-[12px] bg-primary text-white px-3.5 py-2 text-[13px] font-bold hover:bg-primary-hover disabled:opacity-50"
            >
              <Download size={12} /> {downloadingForm ? "Preparing…" : "Form PDF"}
            </button>
          )}
          {isPerEmployee ? (!hasFormPdf && (
            <button
              onClick={handleDownloadZip} disabled={downloadingZip}
              className="flex items-center gap-1.5 rounded-[12px] bg-primary text-white px-3.5 py-2 text-[13px] font-bold hover:bg-primary-hover disabled:opacity-50"
            >
              <FileArchive size={12} /> {downloadingZip ? "Preparing…" : "Download All Certificates (ZIP)"}
            </button>
          )) : (
            <>
              {!hasFormPdf && (
                <button
                  onClick={() => handleTableDownload("pdf")}
                  className="flex items-center gap-1.5 rounded-[12px] bg-primary text-white px-3.5 py-2 text-[13px] font-bold hover:bg-primary-hover"
                >
                  <Download size={12} /> PDF
                </button>
              )}
              <button
                onClick={() => handleTableDownload("xlsx")}
                className="flex items-center gap-1.5 rounded-[12px] border border-border px-3.5 py-2 text-[13px] font-bold text-foreground-secondary hover:bg-surface-muted"
              >
                <Download size={12} /> Excel
              </button>
              <button
                onClick={() => handleTableDownload("csv")}
                className="flex items-center gap-1.5 rounded-[12px] border border-border px-3.5 py-2 text-[13px] font-bold text-foreground-secondary hover:bg-surface-muted"
              >
                <Download size={12} /> CSV
              </button>
            </>
          )}
        </div>
      </div>

      <ActionNeeded key={report.id} report={report} onRegenerated={onRegenerated} />

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
        <Row label="Jurisdiction" value={`${getCountryNameFromCode(report.jurisdictionCountry) || report.jurisdictionCountry}${report.jurisdictionState ? ` / ${report.jurisdictionState}` : ""}`} />
        <Row label="Reporting Year" value={report.reportingYear} />
        <Row label="Reporting Period" value={report.reportingPeriod} />
        <Row label="Payroll Run" value={report.payrollRunId ? `#${report.payrollRunId}` : "Not tied to one run"} />
        <Row label="Template Version" value={`v${report.templateVersion}`} />
        <Row label="Generated" value={formatDateTimeShort(report.generatedAt)} />
        <Row label="Status" value={report.status} />
        <div>
          <p className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">Reconciliation</p>
          <p className={`flex items-center gap-1.5 text-sm font-semibold ${!reconciliationStatus ? "text-foreground-muted" : reconciliationOk ? "text-success" : "text-warning"}`}>
            {reconciliationStatus && (reconciliationOk ? <CheckCircle2 size={14} aria-hidden="true" /> : <AlertTriangle size={14} aria-hidden="true" />)}
            {!reconciliationStatus ? "Not applicable" : reconciliationOk ? "Matches payroll" : "Needs attention"}
          </p>
        </div>
      </div>

      {report.reconciliation?.fieldDiffs && (
        <div className="rounded-[12px] border border-border-light overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-[12px]">
              <thead className="bg-surface-muted">
                <tr>
                  <th className="px-3 py-2 text-left font-bold text-foreground-muted">Value</th>
                  <th className="px-3 py-2 text-right font-bold text-foreground-muted">Payroll</th>
                  <th className="px-3 py-2 text-right font-bold text-foreground-muted">Report</th>
                  <th className="px-3 py-2 text-right font-bold text-foreground-muted">Difference</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-light">
                {report.reconciliation.fieldDiffs.map((d) => (
                  <tr key={d.field}>
                    <td className="px-3 py-2 font-medium text-foreground">{reconciliationLabel(d.field)}</td>
                    <td className="px-3 py-2 text-right text-foreground-secondary">{formatCurrency(d.runSum, currencyCode)}</td>
                    <td className="px-3 py-2 text-right text-foreground-secondary">{formatCurrency(d.reportSum, currencyCode)}</td>
                    <td className={`px-3 py-2 text-right font-semibold ${Math.abs(d.delta) > 0.005 ? "text-warning" : "text-success"}`}>
                      {formatCurrency(d.delta, currencyCode)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {rows.length > 0 && !showsOwnSectionsOnly(report) && (
        <div className="rounded-[12px] border border-border-light overflow-x-auto">
          <table className="w-full text-[12px]">
            <thead className="bg-surface-muted">
              <tr>
                {columns.map((c) => (
                  <th key={c.key} className="px-3 py-2 text-left font-bold text-foreground-muted whitespace-nowrap">{c.label}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-border-light">
              {rows.slice(0, 5).map((row, i) => (
                <tr key={row.payslipItemId ?? row.employeeName ?? i}>
                  {columns.map((c) => {
                    const value = c.accessor(row);
                    return (
                      <td key={c.key} className="px-3 py-2 whitespace-nowrap text-foreground-secondary">
                        {cell(value, c.fieldType)}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
          {!isPerEmployee && (
            <p className="px-3 py-2 text-[11px] text-foreground-disabled">
              {report.payrollRunId ? "Aggregate report — one document covers the whole payroll run."
                : "Aggregate report — one document covers the whole period."}
            </p>
          )}
          {isPerEmployee && rows.length > 5 && (
            <p className="px-3 py-2 text-[11px] text-foreground-disabled">+ {rows.length - 5} more employee{rows.length - 5 === 1 ? "" : "s"} — download for the full report.</p>
          )}
        </div>
      )}

      <ReportSections report={report} currencyCode={currencyCode} />
    </div>
  );
}
