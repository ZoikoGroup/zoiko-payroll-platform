import { useEffect, useRef, useState } from "react";
import { AlertTriangle, Check, CheckCircle, Code, Copy, Eye, FileDown, LayoutList, Save, Sliders, X } from "lucide-react";
import {
  downloadPayslipTemplateSamplePdf,
  previewPayslipTemplate,
  publishPayslipTemplate,
  updatePayslipTemplate,
} from "../../../../service/payrollService";
import { useToast } from "../../ToastContext";
import PayslipTemplateFieldsPanel from "./PayslipTemplateFieldsPanel";
import PayslipTemplateDiagnostics from "./PayslipTemplateDiagnostics";
import PayslipTemplateLayoutPanel from "./PayslipTemplateLayoutPanel";

// Must match payslip_template_service.build_payslip_context / sample_context.
const PLACEHOLDERS = [
  { group: "Company", items: [
    ["{{ company.name }}", "Company name"], ["{{ company.address }}", "Address"],
    ["{{ company.tax_id }}", "Tax ID"], ["{{ company.registration_no }}", "Registration no."],
    ['<img src="{{ company.logo_data_uri }}" alt="">', "Logo (when shown)"],
  ] },
  { group: "Employee", items: [
    ["{{ employee.name }}", "Name"], ["{{ employee.id }}", "Employee ID"],
    ["{{ employee.department }}", "Department"], ["{{ employee.designation }}", "Designation"],
    ["{{ employee.date_of_joining }}", "Date of joining"], ["{{ employee.bank_name }}", "Bank"],
    ["{{ employee.bank_account }}", "Account (masked)"],
    ["{% for i in employee.identifiers %}{{ i.label }}: {{ i.value }}{% endfor %}", "Country identifiers (masked)"],
  ] },
  { group: "Period", items: [
    ["{{ payroll.period }}", "Pay period"], ["{{ payroll.pay_date }}", "Pay date"],
    ["{{ payroll.payslip_number }}", "Payslip number"], ["{{ payroll.payable_days }}", "Payable days"],
    ["{{ payroll.total_days }}", "Working days"], ["{{ currency.code }}", "Currency code"],
    ["{{ currency.symbol }}", "Currency symbol"], ["{{ generated_on }}", "Generated on"],
  ] },
  { group: "Amounts", items: [
    ["{% for line in earnings %}<div>{{ line.label }} {{ line.amount_formatted }}</div>{% endfor %}", "Earnings lines"],
    ["{% for line in deductions %}<div>{{ line.label }} {{ line.amount_formatted }}</div>{% endfor %}", "Deduction lines"],
    ["{{ totals.gross_pay_formatted }}", "Gross pay"], ["{{ totals.total_deductions_formatted }}", "Total deductions"],
    ["{{ totals.net_pay_formatted }}", "Net pay"], ["{{ totals.net_pay_in_words }}", "Net pay in words"],
    ["{{ disclaimer }}", "Footer text"],
  ] },
  { group: "By line code", items: [
    ["{{ earnings_by_code.basic.amount_formatted }}", "Earning by code"],
    ["{{ earnings_by_code.basic.entitled_formatted }}", "Entitled (full month)"],
    ["{{ deductions_by_code.tds.amount_formatted }}", "Deduction by code"],
    ["{{ other_earnings.amount_formatted }}", "Other earnings"],
    ["{{ other_deductions.amount_formatted }}", "Other deductions"],
    ["{{ employer.epf.paid_formatted }}", "Employer EPF"], ["{{ totals.ctc.paid_formatted }}", "Monthly CTC"],
    ["{% for line in employer.contributions %}<div>{{ line.label }} {{ line.amount_formatted }}</div>{% endfor %}", "Employer contributions"],
    ["{{ employer.total_formatted }}", "Employer contributions total"],
    ["{{ payment.status }}", "Payment status"], ["{{ payment.paid_on }}", "Paid on"],
    ["{% if notes.period %}{{ notes.period }}{% endif %}", "Pay period note"],
    ["{% if notes.employee %}{{ notes.employee }}{% endif %}", "Employee note"],
    ["{{ statutory.declaration }}", "Statutory declaration"],
    ["{{ deductions_by_code.tds.amount_formatted or empty_text }}", "Amount, or Nil when missing"],
    ["{{ totals.net_paid }}", "Net paid"], ["{{ payment.mode }}", "Payment mode"],
    ["{{ employee.pan }}", "PAN"], ["{{ employee.ifsc }}", "IFSC"], ["{{ payroll.month_days }}", "Month days"],
    ["{% if config.fields.pan.include %}{{ config.fields.pan.label }}{% endif %}", "Field setting"],
  ] },
];

// What a template prints where the payslip has no value (a component the employee doesn't have, a blank ID).
// A template saved before this setting existed has none and keeps the dash.
const EMPTY_VALUE_OPTIONS = [
  ["nil", "Nil"], ["dash", "- (dash)"], ["zero", "0.00 in the country's currency"], ["blank", "Leave blank"],
];

const TOGGLES = [
  ["showCompanyLogo", "Company logo", "Uses the logo uploaded on the organisation profile"],
  ["showEmployeeBank", "Bank details", "Bank name and masked account number"],
  ["showNetInWords", "Net pay in words", "Shown under the net pay figure"],
];

const tabCls = (on) =>
  `flex items-center gap-1.5 px-3 py-1.5 rounded-[8px] text-[12px] font-semibold transition-colors cursor-pointer ${
    on ? "bg-primary text-white" : "text-foreground-muted hover:text-foreground hover:bg-surface-muted"}`;

export default function PayslipTemplateEditorModal({ template, fieldCatalogue = [], layoutSections = [], countries = [], onClose, onSaved }) {
  const { addToast } = useToast();
  // Remounted per template (key in the dashboard), so props seed the state.
  const initial = template?.latestVersion || {};
  // Designer templates ("Zoiko Sections") open on the Layout tab.
  const [tab, setTab] = useState(initial.configurationJson?.layout ? "layout" : "visual");
  const [name, setName] = useState(template?.name || "");
  const [description, setDescription] = useState(template?.description || "");
  const [html, setHtml] = useState(initial.htmlContent || "");
  const [css, setCss] = useState(initial.cssContent || "");
  const [config, setConfig] = useState(initial.configurationJson || {});
  const [dirty, setDirty] = useState(false);
  const [hasDraft, setHasDraft] = useState(initial.status === "Draft");
  const [saving, setSaving] = useState(false);
  const [pdfBusy, setPdfBusy] = useState(false);
  const [doc, setDoc] = useState("");
  const [problem, setProblem] = useState("");
  const [warnings, setWarnings] = useState([]);
  const [copied, setCopied] = useState(null);
  // Optional: preview with a real payslip of this organisation instead of sample data.
  const [testPayslipId, setTestPayslipId] = useState("");
  const [diagnostics, setDiagnostics] = useState(null);
  const timer = useRef(null);

  useEffect(() => {
    if (!template) return undefined;
    clearTimeout(timer.current);
    timer.current = setTimeout(async () => {
      try {
        const res = await previewPayslipTemplate({ htmlContent: html, cssContent: css, configurationJson: config,
          country: template.country || "IN", ...(testPayslipId ? { payslipId: Number(testPayslipId) } : {}) });
        setDoc(res?.renderedHtml || "");
        setWarnings(res?.warnings || []);
        setDiagnostics(res?.diagnostics || null);
        setProblem("");
      } catch (err) {
        setDiagnostics(null);
        setProblem(err.message || "This template cannot be rendered.");
      }
    }, 450);
    return () => clearTimeout(timer.current);
  }, [template, html, css, config, testPayslipId]);

  if (!template) return null;

  const edit = (setter) => (value) => { setter(value); setDirty(true); };
  const setCfg = (key, value) => { setConfig((c) => ({ ...c, [key]: value })); setDirty(true); };
  // "Made for": the countries this template is for (none ticked = any country).
  const madeFor = config.countries || [];
  const toggleCountry = (code) =>
    setCfg("countries", madeFor.includes(code) ? madeFor.filter((c) => c !== code) : [...madeFor, code]);

  const save = async () => {
    await updatePayslipTemplate(template.id, { name, description, htmlContent: html, cssContent: css, configurationJson: config });
    setDirty(false);
    setHasDraft(true);
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      await save();
      addToast?.("Draft saved.", "success");
      onSaved?.();
    } catch (err) {
      addToast?.(err.message || "Could not save the draft.", "error");
    } finally {
      setSaving(false);
    }
  };

  const handlePublish = async () => {
    const scopes = (template.assignedScopes || []).map((sc) => sc.label);
    const usedFor = scopes.length
      ? ` Payslips for ${scopes.join(", ")} that are not yet approved will use the new version.`
      : " Assign it (organisation default, a country, a category or an employee) to start using it.";
    if (!window.confirm(`Publish "${name}"?${usedFor} Payslips already approved keep the version they were issued with.`)) return;
    setSaving(true);
    try {
      await save();
      await publishPayslipTemplate(template.id);
      addToast?.(`"${name}" published.`, "success");
      onSaved?.();
      onClose();
    } catch (err) {
      addToast?.(err.message || "Could not publish the template.", "error");
    } finally {
      setSaving(false);
    }
  };

  const handleClose = () => {
    if (dirty && !window.confirm("Discard unsaved changes?")) return;
    onClose();
  };

  const handleSamplePdf = async () => {
    setPdfBusy(true);
    try {
      await downloadPayslipTemplateSamplePdf({ htmlContent: html, cssContent: css, configurationJson: config,
        country: template.country || "IN", ...(testPayslipId ? { payslipId: Number(testPayslipId) } : {}) });
    } catch (err) {
      if (err.diagnostics) setDiagnostics(err.diagnostics);
      addToast?.(err.message || "Could not create the sample PDF.", "error");
    } finally {
      setPdfBusy(false);
    }
  };

  const copy = (code) => {
    navigator.clipboard?.writeText(code);
    setCopied(code);
    setTimeout(() => setCopied(null), 1200);
  };

  const v = template.latestVersion || {};
  const canPublish = !problem && (dirty || hasDraft);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
      <div className="bg-surface border border-border rounded-[18px] shadow-2xl flex flex-col w-full max-w-7xl h-[94vh] overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-3 border-b border-border">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <input value={name} onChange={(e) => edit(setName)(e.target.value)} aria-label="Template name"
                className="text-[15px] font-bold text-foreground bg-transparent border-b border-transparent hover:border-border focus:border-primary focus:outline-none px-1 min-w-0" />
              <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-surface-muted text-foreground-muted border border-border">{template.code}</span>
              <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-surface-muted text-foreground-muted">
                {v.status === "Draft" ? `Draft v${v.versionNumber}` : hasDraft ? `Draft v${(v.versionNumber || 0) + 1}` : `Editing creates v${(v.versionNumber || 0) + 1}`}
              </span>
            </div>
            <input value={description} onChange={(e) => edit(setDescription)(e.target.value)} placeholder="Description"
              className="mt-0.5 w-full text-[12px] text-foreground-muted bg-transparent focus:outline-none px-1" />
          </div>
          <div className="flex items-center gap-2">
            <div className="flex rounded-[10px] border border-border p-0.5">
              <button type="button" className={tabCls(tab === "layout")} onClick={() => setTab("layout")}><LayoutList size={13} /> Layout</button>
              <button type="button" className={tabCls(tab === "visual")} onClick={() => setTab("visual")}><Sliders size={13} /> Style</button>
              <button type="button" className={tabCls(tab === "html")} onClick={() => setTab("html")}><Code size={13} /> HTML</button>
              <button type="button" className={tabCls(tab === "css")} onClick={() => setTab("css")}># CSS</button>
            </div>
            <button type="button" onClick={handleSamplePdf} disabled={pdfBusy || !!problem}
              title="Download this template as a PDF with sample data — what a downloaded payslip will look like"
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-[10px] border border-border text-[12px] font-semibold text-foreground hover:bg-surface-muted disabled:opacity-50 cursor-pointer">
              <FileDown size={13} /> {pdfBusy ? "Creating…" : "Sample PDF"}
            </button>
            <button type="button" onClick={handleSave} disabled={saving || !dirty || !!problem}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-[10px] border border-border text-[12px] font-semibold text-foreground hover:bg-surface-muted disabled:opacity-50 cursor-pointer">
              <Save size={13} /> Save draft
            </button>
            <button type="button" onClick={handlePublish} disabled={saving || !canPublish}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-[10px] bg-primary text-white text-[12px] font-semibold hover:bg-primary/90 disabled:opacity-50 cursor-pointer">
              <CheckCircle size={13} /> Publish
            </button>
            <button type="button" onClick={handleClose} aria-label="Close"
              className="p-1.5 rounded-[10px] text-foreground-muted hover:bg-surface-muted hover:text-foreground cursor-pointer">
              <X size={18} />
            </button>
          </div>
        </div>

        {(problem || warnings.length > 0) && (
          <div className={`flex items-start gap-2 px-5 py-2 text-[12px] border-b border-border ${problem ? "bg-error/10 text-error" : "bg-warning/10 text-warning"}`}>
            <AlertTriangle size={14} className="shrink-0 mt-0.5" />
            <span>{problem || warnings.join(" ")}</span>
          </div>
        )}
        {!problem && <PayslipTemplateDiagnostics diagnostics={diagnostics} payslipId={testPayslipId} />}

        <div className="flex-1 flex overflow-hidden">
          <div className="w-1/2 border-r border-border flex flex-col">
            {tab === "layout" && (
              <div className="flex-1 overflow-y-auto p-5">
                {config.layout ? (
                  <>
                    <PayslipTemplateLayoutPanel layout={config.layout} sections={layoutSections}
                      onChange={(layout) => setCfg("layout", layout)} />
                    {html !== (template.latestVersion?.htmlContent || "") && (
                      <p className="mt-4 text-[11px] text-warning">
                        You changed this template&apos;s HTML. Layout settings only apply to the parts of the HTML that read
                        them (config.layout).
                      </p>
                    )}
                  </>
                ) : (
                  <div className="rounded-[12px] border border-dashed border-border p-5 text-[12px] text-foreground-muted">
                    <p className="font-semibold text-foreground mb-1">This template is laid out in HTML.</p>
                    <p>
                      The section designer works with templates started from the <strong>Zoiko Sections</strong> layout
                      (Payslip templates → Start from a layout). This one can be changed under Style, HTML and CSS.
                    </p>
                  </div>
                )}
              </div>
            )}
            {tab === "visual" && (
              <div className="flex-1 overflow-y-auto p-5 space-y-5">
                <div className="grid grid-cols-2 gap-4">
                  {[["primaryColor", "Primary colour", "#1E3A8A"], ["accentColor", "Accent colour", "#FFFFFF"]].map(([key, label, fallback]) => (
                    <label key={key} className="block">
                      <span className="block text-[11px] font-semibold text-foreground-muted mb-1">{label}</span>
                      <div className="flex items-center gap-2">
                        <input type="color" value={config[key] || fallback} onChange={(e) => setCfg(key, e.target.value)}
                          className="w-9 h-9 rounded border border-border cursor-pointer p-0.5 bg-transparent" />
                        <input type="text" value={config[key] || ""} onChange={(e) => setCfg(key, e.target.value)}
                          className="flex-1 rounded-[8px] border border-border bg-surface px-2.5 py-1.5 text-[12px] font-mono text-foreground" />
                      </div>
                    </label>
                  ))}
                </div>
                <div className="space-y-2 rounded-[12px] border border-border p-4">
                  {TOGGLES.map(([key, label, hint]) => (
                    <label key={key} className="flex items-center justify-between gap-3 cursor-pointer">
                      <span>
                        <span className="block text-[12px] font-semibold text-foreground">{label}</span>
                        <span className="block text-[11px] text-foreground-muted">{hint}</span>
                      </span>
                      <input type="checkbox" checked={!!config[key]} onChange={(e) => setCfg(key, e.target.checked)} />
                    </label>
                  ))}
                </div>
                <label className="block rounded-[12px] border border-border p-4">
                  <span className="block text-[12px] font-semibold text-foreground">Text for a missing value</span>
                  <span className="block text-[11px] text-foreground-muted mb-2">
                    Printed where an employee has no amount for a component (for example no TDS) or an ID is blank.
                    Display only: totals and net pay never change.
                  </span>
                  <select value={config.emptyValue || "dash"} onChange={(e) => setCfg("emptyValue", e.target.value)}
                    className="w-full rounded-[8px] border border-border bg-surface px-2.5 py-1.5 text-[12px] text-foreground focus:outline-none focus:border-primary">
                    {EMPTY_VALUE_OPTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                  </select>
                </label>
                {countries.length > 1 && (
                  <div className="rounded-[12px] border border-border p-4">
                    <span className="block text-[12px] font-semibold text-foreground">Made for countries</span>
                    <span className="block text-[11px] text-foreground-muted mb-2">
                      Leave all unticked to use this template for any country. When ticked, payslips of other countries
                      skip it and use the next assignment (or the standard payslip).
                    </span>
                    <div className="flex flex-wrap gap-2">
                      {countries.map((c) => (
                        <label key={c.code} className={`flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] cursor-pointer ${
                          madeFor.includes(c.code) ? "border-primary bg-primary/10 text-primary" : "border-border text-foreground-muted"}`}>
                          <input type="checkbox" className="sr-only" checked={madeFor.includes(c.code)} onChange={() => toggleCountry(c.code)} />
                          {c.name || c.code}
                        </label>
                      ))}
                    </div>
                  </div>
                )}
                <label className="block">
                  <span className="block text-[11px] font-semibold text-foreground-muted mb-1">Footer text</span>
                  <textarea rows={3} maxLength={500} value={config.disclaimerText || ""} onChange={(e) => setCfg("disclaimerText", e.target.value)}
                    className="w-full rounded-[10px] border border-border bg-surface p-3 text-[12px] text-foreground focus:outline-none focus:border-primary" />
                </label>
                <PayslipTemplateFieldsPanel catalogue={fieldCatalogue} config={config}
                  onChange={(fields) => setCfg("fields", fields)} />
                <p className="text-[11px] text-foreground-muted">
                  These settings apply to layouts that use them (both built-in layouts do). Amounts and line items always
                  come from the payslip.
                </p>
              </div>
            )}
            {tab === "html" && (
              <div className="flex-1 flex flex-col min-h-0">
                <textarea value={html} onChange={(e) => edit(setHtml)(e.target.value)} spellCheck={false} aria-label="Template HTML"
                  className="flex-1 w-full p-4 font-mono text-[12px] leading-relaxed bg-[#1e1e1e] text-[#d4d4d4] resize-none focus:outline-none" />
                <div className="h-48 overflow-y-auto border-t border-border p-3 space-y-2">
                  <p className="text-[11px] text-foreground-muted">
                    Jinja2 placeholders (click to copy). Scripts, external images/links, &lt;style&gt; and <code>|safe</code> are not allowed.
                  </p>
                  {PLACEHOLDERS.map((g) => (
                    <div key={g.group}>
                      <p className="text-[10px] font-bold uppercase tracking-wider text-foreground-muted mb-1">{g.group}</p>
                      <div className="flex flex-wrap gap-1.5">
                        {g.items.map(([code, label]) => (
                          <button key={code} type="button" title={code} onClick={() => copy(code)}
                            className="flex items-center gap-1 rounded border border-border px-2 py-0.5 text-[11px] text-foreground hover:border-primary cursor-pointer">
                            {copied === code ? <Check size={11} className="text-success" /> : <Copy size={11} />} {label}
                          </button>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
            {tab === "css" && (
              <textarea value={css} onChange={(e) => edit(setCss)(e.target.value)} spellCheck={false} aria-label="Template CSS"
                placeholder="/* --ps-primary and --ps-accent hold the colours chosen under Style */"
                className="flex-1 w-full p-4 font-mono text-[12px] leading-relaxed bg-[#1e1e1e] text-[#9cdcfe] resize-none focus:outline-none" />
            )}
          </div>
          <div className="w-1/2 flex flex-col bg-surface-muted/30">
            <div className="flex items-center gap-1.5 px-4 py-2 border-b border-border text-[11px] text-foreground-muted">
              <Eye size={12} /> {testPayslipId ? `Live preview with payslip #${testPayslipId}` : "Live preview with sample data"}
              <label className="ml-auto flex items-center gap-1.5">
                Test with payslip #
                <input value={testPayslipId} inputMode="numeric" placeholder="ID" aria-label="Payslip number to test with"
                  onChange={(e) => setTestPayslipId(e.target.value.replace(/[^0-9]/g, "").slice(0, 10))}
                  className="w-20 rounded-[6px] border border-border bg-surface px-1.5 py-0.5 text-[11px] text-foreground focus:outline-none focus:border-primary" />
              </label>
            </div>
            <div className="flex-1 overflow-auto p-4">
              {doc && (
                <iframe srcDoc={doc} title="Live preview" sandbox="" referrerPolicy="no-referrer"
                  className="w-full h-[1000px] border-0 bg-white rounded-md shadow" />
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
