import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Eye, Globe2, LayoutTemplate, Paintbrush, Pencil, ShieldCheck } from "lucide-react";
import { TEMPLATE_SUBS } from "./payslipTabs";
import { getPayslipTemplates, previewPayslipTemplate } from "../../../../service/payrollService";
import { useToast } from "../../ToastContext";
import PayslipTemplateDashboard from "../templates/PayslipTemplateDashboard";
import PayslipTemplateEditorModal from "../templates/PayslipTemplateEditorModal";
import PayslipTemplatePreviewModal from "../templates/PayslipTemplatePreviewModal";
import PayslipTemplateAssignmentModal from "../templates/PayslipTemplateAssignmentModal";
import { countryLabel } from "../templates/templateCountries";
import { btnGhost, btnPrimary, cardCls, EmptyRow, SectionHeader, SubTabs } from "../PayslipsUi";

// Templates & Compliance — the existing payslip-template system, organised.
// Templates change how a payslip LOOKS; amounts and statutory figures always
// come from the payroll engine and the Compliance module, never from here.
export default function TemplatesComplianceTab({ sub, onSub }) {
  const { addToast } = useToast();
  const [data, setData] = useState(null);
  const [editing, setEditing] = useState(null);
  const [previewing, setPreviewing] = useState(null);
  const [assigning, setAssigning] = useState(null);

  const load = useCallback(() => getPayslipTemplates()
    .then(setData)
    .catch((err) => addToast?.(err.message || "Could not load payslip templates.", "error")), [addToast]);
  useEffect(() => { if (sub !== "management") load(); }, [sub, load]);

  const templates = (data?.templates || []).filter((t) => !t.isArchived);
  const published = templates.filter((t) => t.activeVersion);

  return (
    <div className="space-y-4">
      <SubTabs tabs={TEMPLATE_SUBS} active={sub} onChange={onSub} label="Templates and compliance sections" />

      {sub === "management" && <PayslipTemplateDashboard />}

      {sub === "designer" && (
        <div className={`${cardCls} p-5 space-y-4`}>
          <SectionHeader icon={Paintbrush} title="Template designer"
            description="Choose which fields appear (company logo and details, employee information, earnings, deductions, employer contributions, attendance, tax details, footer and disclaimer), rename them, set colours, or edit the HTML/CSS. Changes are saved as a draft and only used after publishing." />
          <TemplateRows templates={templates} empty="No templates yet — create one under Template Management."
            action={(t) => <button type="button" className={btnPrimary} onClick={() => setEditing(t)}><Pencil size={12} /> Open designer</button>} />
        </div>
      )}

      {sub === "preview" && (
        <div className={`${cardCls} p-5 space-y-4`}>
          <SectionHeader icon={Eye} title="Preview"
            description="See a template with sample data, or download the sample PDF — exactly what a downloaded payslip will look like. To check it against a real payslip, open the designer and use “Test with payslip #”." />
          <TemplateRows templates={templates} empty="No templates to preview."
            action={(t) => <button type="button" className={btnGhost} onClick={() => setPreviewing(t)}><Eye size={12} /> Preview</button>} />
        </div>
      )}

      {sub === "jurisdiction" && (
        <div className={`${cardCls} p-5 space-y-4`}>
          <SectionHeader icon={Globe2} title="Jurisdiction mapping"
            description="Which published template each of your payroll countries uses. A country without a template uses the standard statutory payslip. Currency and amounts always follow the employee's own country."
          >
            <button type="button" className={btnPrimary} disabled={published.length === 0}
              title={published.length === 0 ? "Publish a template first" : undefined} onClick={() => setAssigning({})}>
              <Globe2 size={12} /> Assign template
            </button>
          </SectionHeader>
          {!data ? <EmptyRow title="Loading…" /> : (
            <table className="w-full text-[12px]">
              <thead>
                <tr className="border-b border-border text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">
                  <th className="px-3 py-2">Country</th><th className="px-3 py-2">Template in use</th><th className="px-3 py-2">Version</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/50">
                {[{ code: "ALL", name: "All countries (default)" }, ...(data.countries || [])].map((c) => {
                  const a = (data.assignments || []).find((x) => x.country === c.code);
                  return (
                    <tr key={c.code}>
                      <td className="px-3 py-2 font-semibold text-foreground">{c.code === "ALL" ? c.name : countryLabel(c.code, data.countries)}</td>
                      <td className="px-3 py-2 text-foreground-muted">{a ? a.templateName : c.code === "ALL" ? "—" : "Standard statutory payslip"}</td>
                      <td className="px-3 py-2 text-foreground-muted">{a ? `v${a.versionNumber}` : "—"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
          <p className="text-[11px] text-foreground-muted">Assigning templates by employee category is not supported yet; assignment is per country.</p>
        </div>
      )}

      {sub === "compliance" && <ComplianceValidation templates={templates} data={data} />}

      {editing && (
        <PayslipTemplateEditorModal key={`edit-${editing.id}`} template={editing} fieldCatalogue={data?.fieldCatalogue || []}
          onClose={() => setEditing(null)} onSaved={load} />
      )}
      {previewing && (
        <PayslipTemplatePreviewModal key={`preview-${previewing.id}`} template={previewing} countries={data?.countries || []}
          onClose={() => setPreviewing(null)} />
      )}
      {assigning && (
        <PayslipTemplateAssignmentModal key="assign" request={assigning} templates={published} countries={data?.countries || []}
          singleCountry={data?.singleCountry} onClose={() => setAssigning(null)} onAssigned={() => { setAssigning(null); load(); }} />
      )}
    </div>
  );
}

function TemplateRows({ templates, action, empty }) {
  if (templates.length === 0) return <EmptyRow icon={LayoutTemplate} title={empty} />;
  return (
    <div className="divide-y divide-border/50 rounded-[12px] border border-border">
      {templates.map((t) => (
        <div key={t.id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
          <div>
            <p className="text-[13px] font-semibold text-foreground">{t.name}</p>
            <p className="text-[11px] text-foreground-muted">
              {t.activeVersion ? `Published v${t.activeVersion.versionNumber}` : "Draft"}
              {t.hasUnpublishedChanges && t.activeVersion ? " · unpublished changes" : ""}
              {t.assignedCountries?.length ? ` · used for ${t.assignedCountries.join(", ")}` : ""}
            </p>
          </div>
          {action(t)}
        </div>
      ))}
    </div>
  );
}

// Runs each template through the server's own validation (the preview
// endpoint: unsafe markup, unknown placeholders, required fields) and lists
// what each country is set up to use. Statutory rules themselves stay in the
// Compliance module and the payroll engine.
function ComplianceValidation({ templates, data }) {
  const [results, setResults] = useState({});
  const [running, setRunning] = useState(false);

  async function run() {
    setRunning(true);
    const out = {};
    for (const t of templates) {
      const v = t.latestVersion || {};
      try {
        const res = await previewPayslipTemplate({ htmlContent: v.htmlContent || "", cssContent: v.cssContent || "",
          configurationJson: v.configurationJson || {} });
        out[t.id] = { ok: (res?.warnings || []).length === 0, messages: res?.warnings || [] };
      } catch (err) {
        out[t.id] = { ok: false, messages: [err.message || "The template could not be validated."] };
      }
    }
    setResults(out);
    setRunning(false);
  }

  return (
    <div className={`${cardCls} p-5 space-y-4`}>
      <SectionHeader icon={ShieldCheck} title="Compliance validation"
        description="Checks every template: safe markup only, every placeholder known, and the fields a payslip must show (employee name, net pay, earnings and deduction lines) present. Statutory components, rates and the financial year come from the Compliance module and the finalised payroll run — never from a template.">
        <button type="button" className={btnPrimary} onClick={run} disabled={running || templates.length === 0}>
          <ShieldCheck size={12} /> {running ? "Validating…" : "Validate all templates"}
        </button>
      </SectionHeader>
      <TemplateRows templates={templates} empty="No templates to validate."
        action={(t) => {
          const r = results[t.id];
          if (!r) return <span className="text-[11px] text-foreground-muted">Not checked yet</span>;
          return r.ok ? (
            <span className="flex items-center gap-1 text-[12px] font-semibold text-success"><CheckCircle2 size={13} /> Valid</span>
          ) : (
            <span className="max-w-md text-[11px] text-warning"><AlertTriangle size={12} className="mr-1 inline" />{r.messages.join(" ")}</span>
          );
        }} />
      {data && (
        <p className="text-[11px] text-foreground-muted">
          Payroll countries: {(data.countries || []).map((c) => c.code).join(", ") || "—"}. Payslips that a template cannot
          show exactly (a country&apos;s own statutory breakdown, Belgium, blocked payslips) always use the standard statutory payslip.
        </p>
      )}
    </div>
  );
}
