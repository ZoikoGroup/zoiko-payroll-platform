import { useRef, useState } from "react";
import { ArrowLeft, CheckCircle2, FileCode, UploadCloud, X } from "lucide-react";
import { analyzePayslipTemplateImport, importPayslipTemplate } from "../../../../service/payrollService";
import { useToast } from "../../ToastContext";

const MAX_HTML_BYTES = 200_000;
const MAX_DOCX_BYTES = 5_000_000;
// Mapping values with a special meaning (the server accepts these plus the listed fields only).
const KEEP_AS_TEXT = "__text__";

const groupChoices = (choices) => choices.reduce((acc, c) => {
  (acc[c.group] = acc[c.group] || []).push(c);
  return acc;
}, {});

/**
 * Import a Word (.docx) or HTML payslip. Step 1: the file. Step 2 (Phase 5):
 * the file's own placeholders — {{ x }}, [[x]] or <<x>> — each mapped to a
 * payslip field from the chosen country's list (its own line names: PAYE, CPP,
 * PCB / MTD ...), with a suggestion. Nothing is stored until Import.
 */
export default function PayslipTemplateImportModal({ isOpen, onClose, onImported, countries = [] }) {
  const { addToast } = useToast();
  const [file, setFile] = useState(null);
  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [description, setDescription] = useState("");
  const [country, setCountry] = useState("");
  const [busy, setBusy] = useState(false);
  // Step 2: tokens found in the file, the field list, and the user's choice per token.
  const [analysis, setAnalysis] = useState(null);
  const [mapping, setMapping] = useState({});
  const inputRef = useRef(null);

  if (!isOpen) return null;

  const listCountry = country || countries[0]?.code || "";
  const reset = () => {
    setFile(null); setName(""); setCode(""); setDescription(""); setAnalysis(null); setMapping({}); setCountry("");
  };
  const close = () => { reset(); onClose(); };

  const pick = (f) => {
    if (!f) return;
    const isWord = /\.docx$/i.test(f.name);
    if (/\.pdf$/i.test(f.name)) {
      addToast?.("PDF files are imported with \"Import PDF\", which builds a template from the design.", "error");
      return;
    }
    if (!isWord && !/\.html?$/i.test(f.name)) {
      addToast?.("Only Word (.docx) or HTML (.html/.htm) files can be imported here.", "error");
      return;
    }
    if (f.size > (isWord ? MAX_DOCX_BYTES : MAX_HTML_BYTES)) {
      addToast?.(isWord ? "The Word file is larger than 5 MB." : "The HTML file is larger than 200 KB.", "error");
      return;
    }
    setFile(f);
    setAnalysis(null);
    if (!name) setName(f.name.replace(/\.[^.]+$/, "").replace(/[-_]+/g, " "));
  };

  const analyze = async (forCountry = listCountry) => {
    if (!file) return;
    setBusy(true);
    try {
      const form = new FormData();
      form.append("file", file);
      if (forCountry) form.append("country", forCountry);
      const res = await analyzePayslipTemplateImport(form);
      setAnalysis(res);
      // Default: the suggestion; an unknown {{ ... }} with no suggestion is kept as plain text
      // (left as it is, it would stop the import).
      setMapping(Object.fromEntries((res.tokens || []).filter((t) => !t.known).map((t) => [
        t.token, t.suggestion || (t.token.startsWith("{{") ? KEEP_AS_TEXT : ""),
      ])));
    } catch (err) {
      addToast?.(err.message || "Could not read the file.", "error");
    } finally {
      setBusy(false);
    }
  };

  const submit = async (e) => {
    e.preventDefault();
    if (!file || !name.trim()) return;
    if (!analysis) { await analyze(); return; }
    setBusy(true);
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("name", name.trim());
      if (code.trim()) form.append("code", code.trim());
      if (description.trim()) form.append("description", description.trim());
      const chosen = Object.fromEntries(Object.entries(mapping).filter(([, v]) => v));
      if (Object.keys(chosen).length) form.append("mapping", JSON.stringify(chosen));
      const created = await importPayslipTemplate(form);
      addToast?.(`"${created.name}" imported as a draft.`, "success");
      if (created.warnings?.length) addToast?.(created.warnings.join(" "), "warning");
      reset();
      onClose();
      onImported?.(created);
    } catch (err) {
      addToast?.(err.message || "Import failed.", "error");
    } finally {
      setBusy(false);
    }
  };

  const field = "w-full rounded-[10px] border border-border bg-surface px-3 py-2 text-[13px] text-foreground focus:outline-none focus:border-primary";
  const tokens = analysis?.tokens || [];
  const toMap = tokens.filter((t) => !t.known);
  const grouped = groupChoices(analysis?.choices || []);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
      <div className="bg-surface border border-border rounded-[18px] shadow-2xl w-full max-w-2xl max-h-[92vh] flex flex-col overflow-hidden">
        <div className="flex items-center justify-between px-5 py-3 border-b border-border">
          <div>
            <h3 className="text-[15px] font-bold text-foreground">Import payslip template</h3>
            <p className="text-[12px] text-foreground-muted">
              {analysis ? "Step 2 of 2: choose the payslip field for each placeholder in your file."
                : "Step 1 of 2: a Word (.docx) or HTML file with your payslip design."}
            </p>
          </div>
          <button type="button" onClick={close} aria-label="Close"
            className="p-1.5 rounded-[10px] text-foreground-muted hover:bg-surface-muted hover:text-foreground cursor-pointer">
            <X size={18} />
          </button>
        </div>
        <form onSubmit={submit} className="p-5 space-y-4 overflow-y-auto">
          {!analysis ? (
            <>
              <button type="button" onClick={() => inputRef.current?.click()}
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => { e.preventDefault(); pick(e.dataTransfer.files?.[0]); }}
                className="w-full rounded-[14px] border-2 border-dashed border-border p-6 text-center hover:border-primary/50 cursor-pointer">
                <input ref={inputRef} type="file" accept=".docx,.html,.htm" className="hidden" onChange={(e) => pick(e.target.files?.[0])} />
                {file ? (
                  <span className="flex items-center justify-center gap-2 text-[13px] font-semibold text-foreground">
                    <FileCode size={20} className="text-primary" /> {file.name} ({(file.size / 1024).toFixed(1)} KB)
                  </span>
                ) : (
                  <span className="flex flex-col items-center gap-1 text-[13px] text-foreground-muted">
                    <UploadCloud size={26} /> Click or drop a .docx (max 5 MB) or .html file (max 200 KB)
                  </span>
                )}
              </button>
              <label className="block">
                <span className="block text-[11px] font-semibold text-foreground-muted mb-1">Name *</span>
                <input required value={name} onChange={(e) => setName(e.target.value)} className={field} />
              </label>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <label className="block">
                  <span className="block text-[11px] font-semibold text-foreground-muted mb-1">Code (optional)</span>
                  <input value={code} onChange={(e) => setCode(e.target.value)} placeholder="Generated if empty" className={`${field} font-mono`} />
                </label>
                <label className="block">
                  <span className="block text-[11px] font-semibold text-foreground-muted mb-1">Description</span>
                  <input value={description} onChange={(e) => setDescription(e.target.value)} className={field} />
                </label>
              </div>
              <div className="rounded-[10px] border border-border bg-surface-muted/40 p-3 text-[11px] text-foreground-muted space-y-1">
                <p className="font-semibold text-foreground">Preparing your file</p>
                <p>Mark where data goes in your own words, e.g. <code>[[Employee Name]]</code>, <code>{"<<Basic Salary>>"}</code>{" "}
                  or a payslip placeholder such as <code>{"{{ employee.name }}"}</code>. The next step lets you pick the
                  payslip field for each one.</p>
                <p>For the earnings table, make one row with <code>{"{{ earning.label }}"}</code> and{" "}
                  <code>{"{{ earning.amount_formatted }}"}</code> — it repeats for every earnings line. Same for{" "}
                  <code>{"{{ deduction.label }}"}</code> / <code>{"{{ deduction.amount_formatted }}"}</code>.</p>
                <p>Links become plain text. Scripts, external images/links and <code>|safe</code> are rejected. The import is
                  saved as a draft; preview and publish it from the editor.</p>
              </div>
            </>
          ) : (
            <>
              {countries.length > 1 && (
                <label className="block max-w-xs">
                  <span className="block text-[11px] font-semibold text-foreground-muted mb-1">Line names of</span>
                  <select value={listCountry} onChange={(e) => { setCountry(e.target.value); analyze(e.target.value); }}
                    className={field} disabled={busy}>
                    {countries.map((c) => <option key={c.code} value={c.code}>{c.name || c.code}</option>)}
                  </select>
                </label>
              )}
              {tokens.length === 0 ? (
                <p className="text-[12px] text-foreground-muted">
                  No placeholders were found in <strong>{file?.name}</strong>. You can import it and add placeholders in
                  the editor.
                </p>
              ) : (
                <div className="rounded-[12px] border border-border overflow-hidden">
                  <table className="w-full text-[12px]">
                    <thead className="bg-surface-muted/60 text-foreground-muted">
                      <tr>
                        <th className="text-left font-semibold px-3 py-2">In your file</th>
                        <th className="text-left font-semibold px-3 py-2">Payslip field</th>
                      </tr>
                    </thead>
                    <tbody>
                      {tokens.map((t) => (
                        <tr key={t.token} className="border-t border-border">
                          <td className="px-3 py-2 font-mono text-foreground break-all">{t.text}</td>
                          <td className="px-3 py-2">
                            {t.known ? (
                              <span className="inline-flex items-center gap-1 text-success">
                                <CheckCircle2 size={12} /> Already a payslip field
                              </span>
                            ) : (
                              <select aria-label={`Field for ${t.text}`} value={mapping[t.token] ?? ""}
                                onChange={(e) => setMapping((m) => ({ ...m, [t.token]: e.target.value }))}
                                className="w-full rounded-[8px] border border-border bg-surface px-2 py-1.5 text-[12px] text-foreground">
                                {!t.token.startsWith("{{") && <option value="">Leave as it is</option>}
                                <option value={KEEP_AS_TEXT}>Keep the words as plain text</option>
                                {Object.entries(grouped).map(([group, items]) => (
                                  <optgroup key={group} label={group}>
                                    {items.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
                                  </optgroup>
                                ))}
                              </select>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              {toMap.length > 0 && (
                <p className="text-[11px] text-foreground-muted">
                  Suggestions are pre-selected; check each one. Only payslip fields can be chosen — no formulas, and
                  amounts always come from the payslip.
                </p>
              )}
            </>
          )}
          <div className="flex justify-between gap-2 pt-2 border-t border-border">
            <div>
              {analysis && (
                <button type="button" onClick={() => setAnalysis(null)} disabled={busy}
                  className="inline-flex items-center gap-1 px-3 py-2 rounded-[10px] text-[13px] font-semibold text-foreground-muted hover:bg-surface-muted cursor-pointer">
                  <ArrowLeft size={14} /> Back
                </button>
              )}
            </div>
            <div className="flex gap-2">
              <button type="button" onClick={close} disabled={busy}
                className="px-4 py-2 rounded-[10px] text-[13px] font-semibold text-foreground-muted hover:bg-surface-muted cursor-pointer">Cancel</button>
              <button type="submit" disabled={busy || !file || !name.trim()}
                className="px-4 py-2 rounded-[10px] bg-primary text-white text-[13px] font-semibold hover:bg-primary/90 disabled:opacity-50 cursor-pointer">
                {busy ? "Working…" : analysis ? "Import" : "Next: map placeholders"}
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
