// Employee bulk import - finding the employee table inside a real workbook.
//
// HR / salary workbooks rarely look like the template: the first sheet may be
// a cover, summary or hidden sheet, and the headings may sit on row 2-5 under
// a company title, a month or a merged group band ("Employees Details"); the
// table often ends with Total rows. These helpers work on plain rows of cells
// (XLSX.utils.sheet_to_json(sheet, { header: 1 })) so they are tested without
// a browser (scripts/employee-import-headers-validation.mjs).
//
// scoreHeading(text) -> 1 when the import recognises the heading, else 0.

export const HEADER_SCAN_ROWS = 20;

const cellText = (v) => (v instanceof Date ? "" : String(v ?? "").trim());
// A heading is text: not a bare number, amount or date value.
const isHeadingLike = (v) => {
  const t = cellText(v);
  return t !== "" && !/^[\d\s.,:/\-+%₹$€£()]+$/.test(t);
};

// How strongly row `cells` looks like the table's heading row.
export function scoreHeaderRow(cells, scoreHeading) {
  const texts = (cells || []).filter(isHeadingLike).map(cellText);
  if (texts.length < 2) return 0;              // a title row ("Salary Sheet for Aug-2026") is one cell
  const recognised = texts.filter((t) => scoreHeading(t) > 0).length;
  return recognised * 10 + texts.length;
}

// The heading row among the first HEADER_SCAN_ROWS rows: most recognised
// headings first, then most text cells; the earliest row wins a tie.
// Returns { index, score } (index -1 when no row looks like headings).
export function findHeaderRow(aoa, scoreHeading) {
  let best = { index: -1, score: 0 };
  (aoa || []).slice(0, HEADER_SCAN_ROWS).forEach((cells, index) => {
    const score = scoreHeaderRow(cells, scoreHeading);
    if (score > best.score) best = { index, score };
  });
  return best;
}

// "Total", "Grand Total", "Sub-total", "Totals:" ... at the start of a row.
const TOTAL_RE = /^(grand\s*|sub[\s-]*)?totals?\b/i;
export function isTotalRow(cells) {
  const first = (cells || []).map(cellText).find((t) => t !== "");
  return !!first && TOTAL_RE.test(first);
}

// Rows hidden in the sheet (hidden by hand or by a filter), as indexes into
// the rows-of-cells array. sheet["!rows"] is indexed by absolute sheet row and
// is only filled when the workbook is read with { cellStyles: true }
// (.xlsx / .xlsm; other formats report none).
export function hiddenRowIndexes(sheet, XLSX) {
  const rows = sheet?.["!rows"] || [];
  const start = sheet?.["!ref"] ? XLSX.utils.decode_range(sheet["!ref"]).s.r : 0;
  const hidden = new Set();
  rows.forEach((props, absolute) => {
    if (props?.hidden && absolute >= start) hidden.add(absolute - start);
  });
  return hidden;
}

// The table under heading row `headerIndex`: its headings and one object per
// employee row (keyed by heading), with the row's number in the sheet.
// Columns without a heading are ignored; a repeated heading becomes
// "Heading (2)" so no column is lost. Blank and Total rows are skipped, and so
// are hidden rows (often leavers filtered out of view) unless includeHidden.
// firstRow: the sheet row number of aoa[0] (a sheet need not start at row 1).
export function tableFromHeaderRow(aoa, headerIndex, firstRow = 1, { hiddenRows = new Set(), includeHidden = false } = {}) {
  const headerCells = (aoa && aoa[headerIndex]) || [];
  const columns = [];
  const seen = {};
  headerCells.forEach((value, col) => {
    const text = value instanceof Date ? "" : cellText(value).replace(/\s+/g, " ");
    if (!text) return;
    seen[text] = (seen[text] || 0) + 1;
    columns.push({ col, header: seen[text] > 1 ? `${text} (${seen[text]})` : text });
  });
  const rows = [];
  const rowNumbers = [];
  let skippedTotals = 0;
  let skippedHidden = 0;
  for (let i = headerIndex + 1; i < (aoa || []).length; i += 1) {
    const cells = aoa[i] || [];
    const used = columns.some(({ col }) => cells[col] instanceof Date || cellText(cells[col]) !== "");
    if (!used) continue;
    if (isTotalRow(cells)) { skippedTotals += 1; continue; }
    if (!includeHidden && hiddenRows.has(i)) { skippedHidden += 1; continue; }
    const obj = {};
    for (const { col, header } of columns) obj[header] = cells[col] ?? "";
    rows.push(obj);
    rowNumbers.push(firstRow + i);
  }
  return { headers: columns.map((c) => c.header), rows, rowNumbers, skippedTotals, skippedHidden };
}

// The sheet to read: the visible, non-Instructions sheet whose best heading
// row scores highest; the first such sheet when none looks like a table.
// sheets: [{ name, aoa, hidden }]  ->  { name, headerIndex, score } | null
export function pickSheet(sheets, scoreHeading) {
  const candidates = (sheets || []).filter((s) => !s.hidden && !/^instructions?$/i.test(String(s.name).trim()));
  const pool = candidates.length ? candidates : (sheets || []);
  let best = null;
  for (const s of pool) {
    const { index, score } = findHeaderRow(s.aoa, scoreHeading);
    if (!best || score > best.score) best = { name: s.name, headerIndex: index, score };
  }
  return best;
}

// Short preview of a row for the "Headings on row" picker.
export function rowPreview(cells, max = 4) {
  const texts = (cells || []).map(cellText).filter(Boolean);
  if (!texts.length) return "(empty)";
  return texts.slice(0, max).join(", ") + (texts.length > max ? ", ..." : "");
}
