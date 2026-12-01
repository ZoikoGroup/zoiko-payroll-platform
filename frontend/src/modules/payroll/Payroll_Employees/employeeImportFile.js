// Employee bulk import: which files are accepted, size/row limits,
// friendly read errors, and Text-formatted template columns.

export const ACCEPTED_EXTENSIONS = [".xlsx", ".xlsm", ".xls", ".csv", ".ods"];
export const ACCEPT_ATTRIBUTE = ACCEPTED_EXTENSIONS.join(",");
export const MAX_FILE_BYTES = 5 * 1024 * 1024;
export const MAX_ROWS = 5000;
// Rows pre-formatted as Text below the sample row in the downloaded template.
export const TEMPLATE_TEXT_ROWS = 500;

// null when the file may be read, else the message to show.
export function fileTypeError(name, sizeBytes) {
  const ext = String(name || "").toLowerCase().match(/\.[^.]+$/)?.[0] || "";
  if (!ACCEPTED_EXTENSIONS.includes(ext)) {
    return `"${name}" is not a spreadsheet. Upload an Excel (.xlsx, .xlsm, .xls), OpenDocument (.ods) or CSV file.`;
  }
  if (sizeBytes > MAX_FILE_BYTES) {
    const mb = (sizeBytes / (1024 * 1024)).toFixed(1);
    return `"${name}" is ${mb} MB. The limit is 5 MB - split the employees into smaller files.`;
  }
  return null;
}

// null when the row count is fine, else the message.
export function rowCountError(count) {
  if (count > MAX_ROWS) {
    return `This sheet has ${count} rows. The limit is 5,000 per import - split it into smaller files.`;
  }
  return null;
}

// A readable message for an error thrown while reading the workbook.
export function friendlyReadError(err) {
  const message = String(err?.message || "");
  if (/password|encrypt/i.test(message)) {
    return "This file is password-protected. Open it in Excel, remove the password (File > Info > Protect Workbook), save, and upload again.";
  }
  return err?.message || "Could not read this file. Please check it's a valid Excel, OpenDocument or CSV file.";
}

// Template columns whose cells are Text, so long numbers and leading zeros survive.
// Base headings + every statutory column of the country whose spec type is "text".
export const TEXT_BASE_HEADINGS = ["Employee ID", "Phone", "Bank Account Number", "IFSC Code", "PAN Number", "UAN"];

// Marks columns `textHeadings` of worksheet `ws` (header row = row 1) as Text ("@"):
// the existing data cells and TEMPLATE_TEXT_ROWS blank rows below them.
// Uses XLSX.utils.encode_cell / decode_range; extends ws["!ref"] to cover the blank rows.
export function applyTextFormat(XLSX, ws, headers, textHeadings, extraRows = TEMPLATE_TEXT_ROWS) {
  const wanted = new Set(textHeadings || []);
  const ref = ws["!ref"] || "A1:A1";
  const range = XLSX.utils.decode_range(ref);
  const lastDataRow = Math.max(range.e.r, 1);
  const lastRow = lastDataRow + extraRows;

  headers.forEach((header, c) => {
    if (!wanted.has(header)) return;
    for (let r = 1; r <= lastRow; r += 1) {
      const addr = XLSX.utils.encode_cell({ r, c });
      const cell = ws[addr];
      if (cell && cell.v !== undefined && cell.v !== null && cell.v !== "") {
        const value = cell.v instanceof Date ? cell.v.toISOString() : String(cell.v);
        ws[addr] = { t: "s", v: value, z: "@" };
      } else {
        // A blank cell that only carries the Text format ("stub"): an empty
        // TEXT cell ({ t: "s", v: "" }) would be read back as a data row,
        // so an untouched template would import 500 empty employees.
        ws[addr] = { t: "z", z: "@" };
      }
    }
  });

  if (lastRow > range.e.r) range.e.r = lastRow;
  if (headers.length - 1 > range.e.c) range.e.c = headers.length - 1;
  ws["!ref"] = XLSX.utils.encode_range(range);
  return ws;
}
