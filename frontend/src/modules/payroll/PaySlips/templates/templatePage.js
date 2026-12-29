// The printable area of a template's PDF page in CSS pixels (96 per inch), from the same settings the PDF uses
// (payslip_template_service.page_css): layout.page size / orientation / margin, else A4 portrait with 10 mm margins.
const PAGE_MM = { A4: [210, 297], Letter: [215.9, 279.4] };
const PX_PER_MM = 96 / 25.4;

export function pageContentPx(config) {
  const page = config?.layout?.page || {};
  let [w, h] = PAGE_MM[page.size] || PAGE_MM.A4;
  if (page.orientation === "landscape") [w, h] = [h, w];
  const margin = Number.isFinite(Number(page.marginMm)) && page.marginMm !== null && page.marginMm !== "" ? Number(page.marginMm) : 10;
  return { width: Math.round((w - 2 * margin) * PX_PER_MM), height: Math.round((h - 2 * margin) * PX_PER_MM) };
}
