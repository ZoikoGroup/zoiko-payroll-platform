#!/usr/bin/env node
/**
 * Payslip templates — exact-layout import + field settings: UI validation.
 *
 * The rules live in the backend (payslip_template_service / _exact); these
 * checks prove the UI wires them: the import wizard offers Exact layout (the
 * default) and Same style, asks the server in that mode, sends the mapping
 * back with mode "exact" (without the page image), the Map fields step and
 * the editor's Fields panel lock required fields, and the dashboard hands the
 * field catalogue to both. Checked by source, like the other UI validations.
 */
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const SRC = resolve(__dirname, "..", "src");
const read = (p) => readFileSync(resolve(SRC, p), "utf-8");

let passed = 0;
const failures = [];
const check = (name, ok) => (ok ? (passed += 1) : failures.push(name));

const DIR = "modules/payroll/PaySlips/templates/";
const modal = read(`${DIR}PayslipTemplatePdfImportModal.jsx`);
const mapping = read(`${DIR}PayslipTemplateExactMapping.jsx`);
const fieldsPanel = read(`${DIR}PayslipTemplateFieldsPanel.jsx`);
const editor = read(`${DIR}PayslipTemplateEditorModal.jsx`);
const dashboard = read(`${DIR}PayslipTemplateDashboard.jsx`);
const service = read("service/payrollService.js");

// Import wizard: two modes, exact by default, mode sent to the server.
check("wizard offers Exact layout", modal.includes('"exact", Grid3x3, "Exact layout"'));
check("wizard offers Same style", modal.includes('"style", Palette, "Same style"'));
check("exact is the default mode", modal.includes('useState("exact")'));
check("analyse is called with the chosen mode", modal.includes("analyzePayslipPdf(formData, mode)"));
check("service puts the mode in the query (exact|style only)",
  service.includes('import-pdf/analyze?mode=${mode === "exact" ? "exact" : "style"}'));
check("create sends mode exact", /mode: "exact",\s*analysis:/.test(modal));
check("create drops the page image", modal.includes("const { pageImage: _pageImage, ...exactAnalysis } = analysis"));
check("exact analysis shows the Map fields step", modal.includes("<PayslipTemplateExactMapping"));
check("same-style form still there", modal.includes("Section wording"));

// Map fields step.
check("mapping lists every PDF label", mapping.includes("form.fields.map((row, i)"));
check("unmatched labels are flagged, not dropped", mapping.includes("Not matched") && mapping.includes("kept as plain text"));
check("fuzzy matches ask for a check", mapping.includes('row.match === "fuzzy"'));
check("required fields are locked on (mapping)", mapping.includes("f?.required") && mapping.includes("<Lock"));
check("column headings are choosable", ["col_particulars", "col_entitled", "col_earnings", "col_deductions"]
  .every((k) => mapping.includes(`"${k}"`)));
check("line rows get a code input", mapping.includes("f?.side") && mapping.includes("Line code for"));

// Editor Fields panel.
check("Fields panel only for field-aware templates", fieldsPanel.includes("if (!fields || catalogue.length === 0)"));
check("required fields are locked on (editor)", fieldsPanel.includes("f.required") && fieldsPanel.includes("<Lock"));
check("editor renders the Fields panel", editor.includes("<PayslipTemplateFieldsPanel"));
check("editor saves fields into configurationJson", editor.includes('setCfg("fields", fields)'));

// Diagnostics (P6): test with a real payslip; the reason is shown, never raw JSON.
const diag = read(`${DIR}PayslipTemplateDiagnostics.jsx`);
check("editor can test with a payslip number", editor.includes("Test with payslip #")
  && editor.includes("payslipId: Number(testPayslipId)"));
check("preview re-runs when the payslip number changes", editor.includes("[template, html, css, config, testPayslipId]"));
check("editor keeps the server's diagnostics", editor.includes("setDiagnostics(res?.diagnostics || null)"));
check("Sample PDF errors keep their diagnostic", editor.includes("if (err.diagnostics) setDiagnostics(err.diagnostics)")
  && service.includes("err.diagnostics = detail"));
check("Sample PDF shows the message, not JSON", service.includes("detail?.message || JSON.stringify(detail)"));
check("editor renders the diagnostics banner", editor.includes("<PayslipTemplateDiagnostics"));
check("every diagnostic code has a title", ["TIE_OUT_MISMATCH", "PAYSLIP_BLOCKED", "BELGIUM", "RENDER_ERROR",
  "ENGINE_FAILURE", "NOT_ASSIGNED"].every((c) => diag.includes(`${c}:`)));
check("tie-out shows both differences", diag.includes("d.earningsDifference") && diag.includes("d.deductionsDifference"));
check("banner says downloads are unaffected", diag.includes("Downloads and e-mails of this payslip are not affected"));

// Dashboard passes the catalogue to both.
check("dashboard keeps fieldCatalogue", dashboard.includes("fieldCatalogue: res?.fieldCatalogue || []"));
check("catalogue reaches the editor and the PDF import",
  (dashboard.match(/fieldCatalogue=\{data\.fieldCatalogue\}/g) || []).length === 2);

// Phase 1 (2026-12-26): assignment scopes, version history, duplicate, deactivate.
const assign = read(`${DIR}PayslipTemplateAssignmentModal.jsx`);
check("assignment offers default / country / category / employee",
  ["ORG_DEFAULT", "COUNTRY", "CATEGORY", "EMPLOYEE"].every((v) => assign.includes(`value: "${v}"`)));
check("assignment sends the scope", assign.includes("scopeType,") && assign.includes("employeeId: Number(employeeId)"));
check("employee search uses the existing employee list", assign.includes("getEmployees({ search:"));
check("assignment explains the priority order", assign.includes("one employee, then the employee&apos;s category"));
check("dashboard removes an assignment by its scope key", dashboard.includes("unassignPayslipTemplate(a.scopeKey)"));
check("dashboard has Duplicate, Deactivate and Versions",
  dashboard.includes("duplicatePayslipTemplate(t.id)") && dashboard.includes("deactivatePayslipTemplate(t.id)")
  && dashboard.includes("getPayslipTemplateVersions(template.id)"));
check("old versions can be previewed", dashboard.includes("onPreview({ id: `${template.id}-v${v.id}`"));
check("categories reach the assignment modal", dashboard.includes("categories={data.categories}"));
check("service exposes the new calls", ["getPayslipTemplateVersions", "duplicatePayslipTemplate",
  "deactivatePayslipTemplate"].every((f) => service.includes(`export const ${f}`)));

// Phase 2 (2026-12-26): section designer.
const layoutPanel = read(`${DIR}PayslipTemplateLayoutPanel.jsx`);
check("designer reorders by drag and by arrows", layoutPanel.includes("draggable") && layoutPanel.includes("onDrop=")
  && layoutPanel.includes('aria-label="Move up"') && layoutPanel.includes('aria-label="Move down"'));
check("mandatory sections show a lock, not a hide button", layoutPanel.includes("m.mandatory ? (") && layoutPanel.includes("<Lock size={13} />"));
check("designer edits headings, columns, font, spacing, borders, logo and page",
  ["columns", "fontFamily", "spacing", "borders", "align", "logoPosition", "fontSize", "amountWidth", "marginMm",
    "orientation", "notesText"].every((k) => layoutPanel.includes(k)));
check("editor has a Layout tab using the panel", editor.includes('setTab("layout")') && editor.includes("<PayslipTemplateLayoutPanel"));
check("non-designer templates explain the Zoiko Sections layout", editor.includes("Zoiko Sections"));
check("section metadata reaches the editor", dashboard.includes("layoutSections={data.layoutSections}"));

// Phase 3 (2026-12-26): read-only data sections and the country limit.
check("layout panel edits a payment note", layoutPanel.includes("paymentNote"));
check("editor offers 'Made for countries' from the organisation's countries",
  editor.includes("Made for countries") && editor.includes('setCfg("countries"') && dashboard.includes("countries={data.countries}"));
check("placeholder help lists employer contributions, payment status, notes and the declaration",
  ["employer.contributions", "payment.status", "notes.period", "statutory.declaration"].every((k) => editor.includes(k)));

// Phase 3b (2026-12-26): missing-value text.
check("editor offers the missing-value choice (Nil / dash / zero / blank)",
  editor.includes('setCfg("emptyValue"') && ["nil", "dash", "zero", "blank"].every((v) => editor.includes(`["${v}"`)));
check("placeholder help shows the empty_text fallback", editor.includes("or empty_text"));
check("designer can show Nil for an empty employer section", layoutPanel.includes("employerWhenEmpty"));

// Phase 4 (2026-12-26): mandatory content — the payslip says why the standard layout is shown.
const stub = read("modules/payroll/PaySlips/PayslipStub.jsx");
check("payslip window explains a template fallback (409) and stays quiet when none is assigned (404)",
  stub.includes("err?.status !== 409") && stub.includes("template-fallback-note") && stub.includes("Standard payslip layout shown."));

// Phase 5 (2026-12-26): Word / HTML placeholder mapping, gallery, sidebar shortcut.
const importModal = read(`${DIR}PayslipTemplateImportModal.jsx`);
const shell = read("components/PayrollShell.jsx");
check("Word / HTML import reads the file first and maps its placeholders",
  importModal.includes("analyzePayslipTemplateImport") && importModal.includes('form.append("mapping"')
  && importModal.includes("Keep the words as plain text") && importModal.includes("<optgroup"));
check("import mapping uses the organisation's countries' line names", importModal.includes("Line names of")
  && dashboard.includes("countries={data.countries}"));
check("gallery has status filters, thumbnails and the organisation-default badge",
  dashboard.includes("const FILTERS") && dashboard.includes("<TemplateThumbnail") && dashboard.includes("IntersectionObserver")
  && dashboard.includes("Organisation default"));
// 2026-12-28: templates are reached only through Payslips → Templates & Compliance (no duplicate sidebar item).
check("no separate Payslip Templates sidebar item; Payslips stays highlighted on every tab",
  !shell.includes('label: "Payslip Templates"') && !shell.includes("?tab=templates") && !shell.includes("unlessTab")
  && shell.includes('{ label: "Payslips", href: "/payroll/payslips", icon: FileText }'));
check("templates tab still in Payslips", read("modules/payroll/PaySlips/PayslipsPage.jsx").includes('{ id: "templates", label: "Templates & Compliance"'));

// 2026-12-29: previews are drawn at the PDF page's own width and scaled to fit, so a label wraps where the PDF wraps it.
{
  const page = read(`${DIR}PagePreview.jsx`);
  const preview = read(`${DIR}PayslipTemplatePreviewModal.jsx`);
  const { pageContentPx } = await import(new URL(`../src/${DIR}templatePage.js`, import.meta.url));
  check("A4 with 10 mm margins is 718 px wide", pageContentPx({}).width === 718 && pageContentPx(null).height === 1047);
  check("Letter landscape and margins are followed",
    pageContentPx({ layout: { page: { size: "Letter", orientation: "landscape", marginMm: 15 } } }).width === Math.round((279.4 - 30) * 96 / 25.4));
  check("preview iframe is page-width and scaled", page.includes("style={{ width, height: tall, transform: `scale(${scale})` }}")
    && page.includes("room / width") && page.includes("ResizeObserver"));
  check("editor live preview uses the page-width preview", editor.includes("<PagePreview doc={doc} config={config}") && !editor.includes('h-[1000px]'));
  check("preview window uses it too", preview.includes("<PagePreview") && !preview.includes("w-[820px]"));
  check("dashboard thumbnail is page-width", dashboard.includes("pageContentPx(version?.configurationJson).width") && !dashboard.includes("width: 800"));
}

if (failures.length) {
  console.error(`payslip-template UI validation: ${failures.length} failed, ${passed} passed`);
  for (const f of failures) console.error(`  ✗ ${f}`);
  process.exit(1);
}
console.log(`payslip-template UI validation: ${passed} checks passed`);
