// Reads an attendance workbook (Day, Month, Year, clock and summary templates) into rows. Nothing here saves or calls the server.
import * as XLSX from "xlsx";
import { calculateDecimalHours, toLocalDateStr } from "./attendanceTime.js";

const ATTENDANCE_HEADER_MAP = {
  "employee": "employeeId",
  "employee id": "employeeId",
  "emp id": "employeeId",
  "emp no": "employeeId",
  "emp #": "employeeId",
  "id": "employeeId",
  "name": "name",
  "employee name": "name",
  "emp name": "name",
  "department": "department",
  "dept": "department",
  "date": "date",
  "date (yyyy-mm-dd)": "date",
  "attendance date": "date",
  "attendance date (yyyy-mm-dd)": "date",
  "date of attendance": "date",
  "check in": "checkIn",
  "checkin": "checkIn",
  "clock in": "checkIn",
  "clockin": "checkIn",
  "in time": "checkIn",
  "intime": "checkIn",
  "check out": "checkOut",
  "checkout": "checkOut",
  "clock out": "checkOut",
  "clockout": "checkOut",
  "out time": "checkOut",
  "outtime": "checkOut",
  "status": "status",
  "attendance": "status",
  "leave type": "leaveType",
  "leave_type": "leaveType",
  "leavetype": "leaveType",
  "leavecategory": "leaveType",
  "leave category": "leaveType",
  "notes": "notes",
  "remarks": "notes",
  "comment": "notes",
  "comments": "notes",
  "rewards": "rewards",
  "reward": "rewards",
  "incentive": "rewards",
  "bonus": "bonus",
  "performance bonus": "bonus",
  "other compensation": "otherCompensation",
  "other_compensation": "otherCompensation",
  "additional compensation": "otherCompensation",
  "extras": "otherCompensation",
  "break": "breakMinutes",
  "break (min)": "breakMinutes",
  "break minutes": "breakMinutes",
  "break min": "breakMinutes",
  "fixed break (min)": "breakMinutes",
  "fixed break": "breakMinutes",
  "lunch break": "breakMinutes",
  "hours": "hours",
  "total hours": "hours",
  "total working hours": "hours",
  "work hours": "hours",
  "worked hours": "hours",
  "duration": "hours",
  "ot hours": "otHours",
  "overtime hours": "otHours",
  "ot approved": "otApproved",
  "overtime approved": "otApproved",
  "total working days": "totalWorkingDays",
  "present days": "presentDays",
  "leave days": "leaveDays",
  "absent days": "absentDays",
};

function normalizeAttHeader(h) {
  return String(h || "").trim().toLowerCase().replace(/[-_]+/g, " ").replace(/\s+/g, " ").trim();
}

// The map's own keys go through the same normalization as uploaded
// headers — "Date (YYYY-MM-DD)" normalizes to "date (yyyy mm dd)", so the
// raw key "date (yyyy-mm-dd)" never matched and the template's own Date
// column was silently ignored ("Date is required" on every row). A header
// with a bracketed hint ("Break (min)") also matches by its plain name.
const ATTENDANCE_HEADER_LOOKUP = Object.fromEntries(
  Object.entries(ATTENDANCE_HEADER_MAP).map(([k, v]) => [normalizeAttHeader(k), v])
);
function attHeaderKey(h) {
  const n = normalizeAttHeader(h);
  return ATTENDANCE_HEADER_LOOKUP[n] || ATTENDANCE_HEADER_LOOKUP[n.replace(/\s*\(.*?\)\s*/g, " ").trim()];
}

function normalizeAttTime(val) {
  if (!val && val !== 0) return "";
  const s = String(val).trim();
  if (!s || s === "\u2014" || s === "-" || s === "--") return ""; // em-dash / blank punch placeholder
  if (/^\d{1,2}:\d{2}$/.test(s)) return s;
  // 12-hour with seconds and am/pm, e.g. "09:37:38 am" — not parseable by bare `new Date()`
  // since it has no date component.
  const twelveHourMatch = s.match(/^(\d{1,2}):(\d{2})(?::\d{2})?\s*([ap]m)$/i);
  if (twelveHourMatch) {
    let h = Number(twelveHourMatch[1]);
    const m = twelveHourMatch[2];
    const period = twelveHourMatch[3].toLowerCase();
    if (period === "pm" && h < 12) h += 12;
    if (period === "am" && h === 12) h = 0;
    return `${String(h).padStart(2, "0")}:${m}`;
  }
  const dateVal = val instanceof Date ? val : new Date(s);
  if (!isNaN(dateVal.getTime())) {
    const h = dateVal.getHours();
    const m = dateVal.getMinutes();
    return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
  }
  return "";
}

function normalizeAttDate(val) {
  if (!val) return "";
  if (val instanceof Date && !isNaN(val)) return toLocalDateStr(val);
  const s = String(val).trim();
  if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return s;
  const d = new Date(s);
  if (!isNaN(d.getTime()) && /\d{4}/.test(s)) return toLocalDateStr(d);
  return s;
}

function normalizeAttStatus(val) {
  const s = String(val || "").trim().toLowerCase();
  if (s === "present" || s === "p" || s === "1" || s === "yes" || s === "y" || s === "true") return "present";
  if (s === "absent" || s === "a" || s === "0" || s === "no" || s === "n" || s === "false") return "absent";
  if (s === "leave" || s === "l" || s === "pl" || s === "cl" || s === "sl" || s === "ul" || s === "lop" || s === "half day") return "leave";
  if (s) return "present";
  return "present";
}

// Month / Year sheet cells: blank, "off", weekend and holiday markers mean
// "no attendance that day" and are skipped, never saved as present.
const MATRIX_OFF_VALUES = new Set(["", "off", "o", "wo", "w/o", "weekend", "weekly off", "h", "hol", "holiday", "-"]);
const KNOWN_ATT_STATUS_VALUES = new Set([
  "present", "p", "1", "yes", "y", "true",
  "absent", "a", "0", "no", "n", "false",
  "leave", "l", "pl", "cl", "sl", "ul", "lop", "half day",
]);

function normalizeAttLeaveType(val) {
  const s = String(val || "").trim().toLowerCase();
  if (s === "paid" || s === "pl" || s === "paid leave") return "paid";
  if (s === "unpaid" || s === "ul" || s === "unpaid leave" || s === "lop") return "unpaid";
  if (s === "sick" || s === "sl" || s === "sick leave" || s === "medical") return "sick";
  if (s === "casual" || s === "cl" || s === "casual leave") return "casual";
  if (s === "compoff" || s === "comp off" || s === "comp-off" || s === "compensatory") return "compOff";
  return null;
}

// "OT hours" cell -> minutes. Blank = null (counted automatically), 0 = no overtime that day; NaN when it is not a number of hours.
export function overtimeCellMinutes(val) {
  if (val === "" || val === null || val === undefined) return null;
  if (val instanceof Date) return val.getHours() * 60 + val.getMinutes();
  const text = String(val).trim();
  if (!text) return null;
  const clock = text.match(/^(\d{1,2}):([0-5]\d)$/);
  const minutes = clock ? Number(clock[1]) * 60 + Number(clock[2]) : Math.round(Number(text) * 60);
  return minutes >= 0 && minutes <= 1440 ? minutes : NaN;
}

// "OT approved" cell -> true / false; null when it is neither yes nor no.
export function overtimeApprovedCell(val) {
  const text = String(val ?? "").trim().toLowerCase();
  if (["y", "yes", "true", "1"].includes(text)) return true;
  return ["", "n", "no", "false", "0"].includes(text) ? false : null;
}

// "Break" cell in minutes: blank = 60 (the app's default break), 0 = no break.
export function breakMinutesCell(val) {
  return val === "" || val === null || val === undefined || String(val).trim() === "" ? 60 : Number(val);
}

const problem = (field, reason) => ({ field, reason });

// Summary sheet "Overtime Hours (month)": the month's total; a day takes at most this much of it.
export const SUMMARY_OT_MAX_PER_DAY = 8 * 60;

// "Overtime Hours (month)" cell -> minutes (12.5 or 12:30); null when blank, NaN when not a number of hours.
export function summaryOvertimeMinutes(val) {
  if (val === "" || val === null || val === undefined) return null;
  const text = String(val).trim();
  if (!text) return null;
  const clock = text.match(/^(\d{1,3}):([0-5]\d)$/);
  const minutes = clock ? Number(clock[1]) * 60 + Number(clock[2]) : Math.round(Number(text) * 60);
  return Number.isFinite(minutes) && minutes >= 0 && minutes <= 744 * 60 ? minutes : NaN;
}

function isRealDate(text) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(text)) return false;
  const d = new Date(`${text}T00:00:00Z`);
  return !isNaN(d) && d.toISOString().slice(0, 10) === text;
}

// [{ record, errors: [{ field, reason }], notes: [text], sheet, rowNum, matchedExisting, overtimeApproved }]; throws when there is nothing to read.
// employees = the whole roster (every status and country), so a row for someone who can't be recorded says why.
export function parseAttendanceWorkbook(workbook, { employees, records, uploadMonth, uploadYear, weeklyOffFor, weeklyOffDays, isHolidayFor, scope }) {
  // weeklyOffFor(country): that employee's weekend (Saudi Arabia: Fri+Sat). weeklyOffDays: one list for everyone (older callers).
  const offDaysFor = weeklyOffFor || (() => weeklyOffDays || [0, 6]);
  const MONTH_MAP = {
    "jan": 0, "january": 0, "feb": 1, "february": 1, "mar": 2, "march": 2,
    "apr": 3, "april": 3, "may": 4, "jun": 5, "june": 5,
    "jul": 6, "july": 6, "aug": 7, "august": 7, "sep": 8, "september": 8,
    "oct": 9, "october": 9, "nov": 10, "november": 10, "dec": 11, "december": 11,
  };

  function detectMonthFromSheetName(name) {
    const lower = String(name).trim().toLowerCase();
    for (const [key, val] of Object.entries(MONTH_MAP)) {
      if (lower.includes(key)) return val;
    }
    return null;
  }

  const employeeLookup = employees.map((e) => ({
    id: e.employeeId,
    code: e.employeeCode || "",
    name: (e.name || "").trim().toLowerCase(),
    displayName: e.name || "",
    department: e.department || "",
    country: e.countryCode || "",
    countryCode: e.countryCode || "",
    employeeStatus: e.employeeStatus || "",
  }));

  function isMatrixSheet(headers) {
    const dayCount = headers.filter((h) => /^\d{1,2}$/.test(String(h).trim()) && Number(h) >= 1 && Number(h) <= 31).length;
    return dayCount >= 15;
  }

  // Locates the real header row inside a report-style sheet that has title/period
  // rows above it (e.g. "Monthly Attendance Report — July 2026", "Total Employees: ...").
  // Returns { headerRowIdx, colIdx } or null if this sheet isn't that format.
  function findSummaryHeaderRow(sheet) {
    const grid = XLSX.utils.sheet_to_json(sheet, { header: 1, defval: "" });
    for (let r = 0; r < Math.min(grid.length, 10); r++) {
      const row = grid[r].map((c) => normalizeAttHeader(c));
      const nameIdx = row.findIndex((c) => c === "employee name" || c === "employee" || c === "name");
      const workingIdx = row.findIndex((c) => c.includes("total working days") || c.includes("working days"));
      const presentIdx = row.findIndex((c) => c.includes("present days") || c === "present");
      if (nameIdx !== -1 && (workingIdx !== -1 || presentIdx !== -1)) {
        const leaveIdx = row.findIndex((c) => c.includes("leave days") || c === "leave");
        const paidLeaveIdx = row.findIndex((c) => c === "paid leave" || c === "paid leave days");
        const unpaidLeaveIdx = row.findIndex((c) => c === "unpaid leave" || c === "unpaid leave days");
        const absentIdx = row.findIndex((c) => c.includes("absent days") || c === "absent");
        const idIdx = row.findIndex((c) => c === "employee id" || c === "emp id" || c === "emp no" || c === "id");
        const deptIdx = row.findIndex((c) => c === "department" || c === "dept");
        const checkInIdx = row.findIndex((c) => c.includes("check in") || c.includes("clock in") || c.includes("in time"));
        const checkOutIdx = row.findIndex((c) => c.includes("check out") || c.includes("clock out") || c.includes("out time"));
        const breakIdx = row.findIndex((c) => c.includes("break"));
        // "Hours per Day" (template since 2026-12-24); "Total Hours" (older templates) means the same: hours worked each present day.
        const hoursIdx = row.findIndex((c) => c.includes("hours per day") || c.includes("total hours") || c.includes("total working hours") || c.includes("worked hours") || c === "hours");
        const halfDayIdx = row.findIndex((c) => c.includes("half day"));
        const otIdx = row.findIndex((c) => c.includes("overtime hours") || c === "ot hours" || c.startsWith("ot hours "));
        const otApprovedIdx = row.findIndex((c) => c.includes("ot approved") || c.includes("overtime approved"));
        return {
          grid, headerRowIdx: r, nameIdx, workingIdx, presentIdx, leaveIdx, paidLeaveIdx, unpaidLeaveIdx, absentIdx,
          idIdx, deptIdx, checkInIdx, checkOutIdx, breakIdx, hoursIdx, halfDayIdx, otIdx, otApprovedIdx,
        };
      }
    }
    return null;
  }

  // Parses the aggregate report format (Employee Name / Total Working Days / Present
  // Days / Leave Days / Absent Days). Two template variants are supported:
  //   1. With clock data: includes Check In, Check Out, Break (min)
  //   2. Without clock data: includes Total Hours, Fixed Break (min)
  // Employee ID and Department columns are used when present.
  // Synthesizes per-day records across the month's actual working days.
  function parseSummarySheet(headerInfo, sheetName, monthFromSheet) {
    const { grid, headerRowIdx, nameIdx, workingIdx, presentIdx, leaveIdx, paidLeaveIdx, unpaidLeaveIdx, absentIdx,
            idIdx, deptIdx, checkInIdx, checkOutIdx, breakIdx, hoursIdx, halfDayIdx = -1, otIdx = -1, otApprovedIdx = -1 } = headerInfo;
    const daysInMonth = new Date(uploadYear, monthFromSheet + 1, 0).getDate();
    // The month's working days for one country: weekends and that country's
    // holidays (or holidays with no country) left out — so an AU holiday is
    // still a working day for an India employee.
    const workingDatesByCountry = new Map();
    const workingDatesFor = (country) => {
      const key = String(country || "").trim().toUpperCase();
      if (!workingDatesByCountry.has(key)) {
        const dates = [];
        for (let day = 1; day <= daysInMonth; day++) {
          const d = new Date(uploadYear, monthFromSheet, day);
          const dow = d.getDay();
          // Weekly off days: the Payroll Policy's, else this country's weekend (as the payroll check).
          if (offDaysFor(key).includes(dow)) continue;
          if (isHolidayFor(toLocalDateStr(d), key)) continue;
          dates.push(toLocalDateStr(d));
        }
        workingDatesByCountry.set(key, dates);
      }
      return workingDatesByCountry.get(key);
    };

    const hasClockData = checkInIdx !== -1 && checkOutIdx !== -1;
    const hasFixedBreak = breakIdx !== -1 && hoursIdx !== -1;

    const results = [];
    for (let r = headerRowIdx + 1; r < grid.length; r++) {
      const row = grid[r];
      const empName = String(row[nameIdx] || "").trim();
      if (!empName) continue;
      const absentCount = Math.max(0, Number(row[absentIdx]) || 0);
      // "Leave" is the total of all leave days, as in the Records export: what is not in Paid or Unpaid Leave has no type.
      const countAt = (i) => (i === -1 ? 0 : Math.max(0, Number(row[i]) || 0));
      const paidLeaveCount = countAt(paidLeaveIdx);
      const unpaidLeaveCount = countAt(unpaidLeaveIdx);
      const leaveTotal = countAt(leaveIdx);
      const leaveMismatch = leaveTotal > 0 && leaveTotal < paidLeaveCount + unpaidLeaveCount;
      const untypedLeaveCount = Math.max(0, leaveTotal - paidLeaveCount - unpaidLeaveCount);
      const presentCount = Math.max(0, Number(row[presentIdx]) || 0);
      const halfDayCount = countAt(halfDayIdx);                 // unpaid half days: each takes a working day and deducts half of it
      const otTotal = otIdx === -1 ? null : summaryOvertimeMinutes(row[otIdx]);
      const otApproved = otApprovedIdx === -1 ? false : overtimeApprovedCell(row[otApprovedIdx]);

      const empNameLower = empName.toLowerCase();
      const empNameParts = empNameLower.split(/\s+/).filter(Boolean);
      const empNameReversed = empNameParts.length > 1 ? [...empNameParts].reverse().join(" ") : empNameLower;
      const matched = employeeLookup.find((emp) => {
        if (emp.name === empNameLower) return true;
        if (emp.name === empNameReversed) return true;
        const nameParts = emp.name.split(/\s+/).filter(Boolean);
        if (nameParts.length > 1 && empNameLower.includes(nameParts[0]) && empNameLower.includes(nameParts[nameParts.length - 1])) return true;
        return false;
      }) || records.find((rec) => {
        const recName = String(rec.name || "").trim().toLowerCase();
        if (recName === empNameLower) return true;
        if (recName === empNameReversed) return true;
        const recNameParts = recName.split(/\s+/).filter(Boolean);
        if (recNameParts.length > 1 && empNameLower.includes(recNameParts[0]) && empNameLower.includes(recNameParts[recNameParts.length - 1])) return true;
        return false;
      });
      const empIdFromSheet = idIdx !== -1 ? Number(row[idIdx]) || null : null;
      let empIdCode = null;
      let empIdFromCode = null;
      if (!empIdFromSheet && idIdx !== -1) {
        const rawIdVal = String(row[idIdx] || "").trim();
        if (rawIdVal) {
          const codeMatch = employeeLookup.find((e) => e.code && e.code.toLowerCase() === rawIdVal.toLowerCase());
          if (codeMatch) { empIdFromCode = codeMatch.id; empIdCode = codeMatch.code; }
        }
      }
      const empId = empIdFromSheet || empIdFromCode || (matched ? matched.employeeId || matched.id : null);
      const empIdCodeFinal = empIdCode || (matched ? employeeLookup.find((e) => e.id === (matched.employeeId || matched.id))?.code || null : null);
      const matchedEmpName = matched ? matched.name : "";
      const deptFromSheet = deptIdx !== -1 ? String(row[deptIdx] || "").trim() : "";
      const dept = deptFromSheet || (matched ? matched.department : "");

      let templateCheckIn = "";
      let templateCheckOut = "";
      let templateBreak = 60;
      let templateHours = "";

      if (hasClockData) {
        templateCheckIn = checkInIdx !== -1 ? normalizeAttTime(row[checkInIdx]) : "";
        templateCheckOut = checkOutIdx !== -1 ? normalizeAttTime(row[checkOutIdx]) : "";
        templateBreak = breakIdx !== -1 ? breakMinutesCell(row[breakIdx]) : 60;
        if (templateCheckIn && templateCheckOut) {
          let ciPeriod = "AM";
          let coPeriod = "PM";
          const ciH = templateCheckIn.split(":").map(Number)[0];
          const coH = templateCheckOut.split(":").map(Number)[0];
          if (ciH >= 12) ciPeriod = "PM";
          if (coH >= 12) coPeriod = "PM";
          templateHours = String(calculateDecimalHours(templateCheckIn, templateCheckOut, templateBreak, ciPeriod, coPeriod));
        }
      } else if (hasFixedBreak) {
        templateBreak = breakIdx !== -1 ? breakMinutesCell(row[breakIdx]) : 60;
        templateHours = hoursIdx !== -1 ? String(Number(row[hoursIdx]) || "") : "";
      }

      const empCountry = empId
        ? (records.find((rec) => String(rec.employeeId) === String(empId))?.countryCode
           || employeeLookup.find((e) => String(e.id) === String(empId))?.country)
        : null;
      const workingDates = workingDatesFor(empCountry);
      // Checks on the counts (notes, never a guess): they should add up to Total Working Days and fit the month's working days.
      const rowNotes = [];
      const rowErrors = [];
      const counted = presentCount + absentCount + halfDayCount + Math.max(leaveTotal, paidLeaveCount + unpaidLeaveCount);
      const declared = workingIdx === -1 ? 0 : countAt(workingIdx);
      if (declared > 0 && counted !== declared) {
        rowNotes.push(`Present + leave + absent + half days = ${counted}, but Total Working Days is ${declared}`);
      }
      if (counted > workingDates.length) {
        rowNotes.push(`${counted - workingDates.length} day(s) more than the month's ${workingDates.length} working days were left out (filled in order: absent, leave, half days, present)`);
      }
      if (Number.isNaN(otTotal)) rowErrors.push(problem("OT hours", `"${row[otIdx]}" is not a number of hours. Use 12.5 or 12:30`));
      if (otApproved === null) rowErrors.push(problem("OT approved", `"${row[otApprovedIdx]}" is not Y or N`));
      // Monthly overtime is put on the last present days (at most 8 h extra a day, split evenly), as hours per day + overtime.
      const otShares = [];
      if (otTotal > 0) {
        const perDay = Number(templateHours) || 0;
        if (!perDay && !hasClockData) rowErrors.push(problem("OT hours", "Overtime Hours needs Hours per Day, so the extra time can be added to it"));
        else if (presentCount === 0) rowErrors.push(problem("OT hours", "Overtime Hours needs at least one present day"));
        else {
          const days = Math.min(presentCount, Math.ceil(otTotal / SUMMARY_OT_MAX_PER_DAY));
          const base = Math.floor(otTotal / days);
          for (let i = 0; i < days; i++) otShares.push(base + (i < otTotal - base * days ? 1 : 0));
          if (otTotal > presentCount * SUMMARY_OT_MAX_PER_DAY) rowNotes.push(`Overtime above ${SUMMARY_OT_MAX_PER_DAY / 60} h a day on ${presentCount} present day(s) was capped`);
        }
      }
      let cursor = 0;
      let firstOfRow = true;
      const assign = (count, status, leaveType = null, extra = {}) => {
        for (let i = 0; i < count && cursor < workingDates.length; i++, cursor++) {
          const record = {
            employeeId: empId,
            name: empName,
            department: dept,
            date: workingDates[cursor],
            checkIn: templateCheckIn,
            checkOut: templateCheckOut,
            status,
            leaveType,
            breakMinutes: templateBreak,
            checkInPeriod: templateCheckIn ? (Number(templateCheckIn.split(":")[0]) >= 12 ? "PM" : "AM") : "AM",
            checkOutPeriod: templateCheckOut ? (Number(templateCheckOut.split(":")[0]) >= 12 ? "PM" : "PM") : "PM",
            hours: templateHours,
            rewards: 0,
            bonus: 0,
            otherCompensation: 0,
            notes: "",
          };
          const errors = [];
          if (!record.name && !record.employeeId) errors.push(problem("employee", "Employee name or ID is required"));
          if (!record.date) errors.push(problem("date", "Date is required"));
          if (leaveMismatch) errors.push(problem("leave", `Leave (${leaveTotal}) is the total and can't be less than Paid Leave + Unpaid Leave (${paidLeaveCount + unpaidLeaveCount})`));
          if (empIdFromSheet && empId && matchedEmpName) {
            const idFromSheet = employeeLookup.find((e) => e.id === empId);
            if (idFromSheet && idFromSheet.name !== matchedEmpName) {
              const idName = idFromSheet.name;
              const uploadedWords = matchedEmpName.split(/\s+/);
              const expectedWords = idName.split(/\s+/);
              const nameMismatch = !uploadedWords.some((w) => w.length >= 3 && expectedWords.includes(w));
              if (nameMismatch) errors.push(problem("employee", `ID ${empId} belongs to "${idName}" but name on sheet is "${empName}"`));
            }
          }
          Object.assign(record, extra);
          errors.push(...rowErrors);
          let approved = false;
          if (status === "present" && otShares.length && i >= count - otShares.length) {
            const share = otShares[i - (count - otShares.length)];
            record.hours = String(Math.round((Number(templateHours || 0) + share / 60) * 100) / 100);
            record.overtimeMinutes = share;
            approved = otApproved === true;
          }
          results.push({ record, errors, notes: firstOfRow ? rowNotes : [], overtimeApproved: approved, sheet: sheetName, rowNum: r + 1,
                         matchedExisting: existingEmpIds.has(String(empId)) || (empIdCodeFinal && existingEmpIds.has(empIdCodeFinal)) });
          firstOfRow = false;
        }
      };
      assign(absentCount, "absent");
      assign(paidLeaveCount, "leave", "paid");
      assign(unpaidLeaveCount, "leave", "unpaid");
      assign(untypedLeaveCount, "leave");
      assign(halfDayCount, "leave", "unpaid", { isHalfDay: true });
      assign(presentCount, "present");
    }
    return results;
  }

  // Declared here (outer scope of parseAttendanceFile) rather than inside reader.onload,
  // so it's in scope for parseMatrixSheet too — parseMatrixSheet is a sibling function
  // defined at this level, and JS closures resolve based on where a function is
  // *defined*, not where it's called from.
  const existingEmpIds = new Set([
    ...records.map((r) => String(r.employeeId)),
    ...employeeLookup.map((e) => String(e.id)),
    ...employeeLookup.filter((e) => e.code).map((e) => e.code),
  ]);

  function parseMatrixSheet(rawRows, sheetName, monthFromSheet) {
    const headers = Object.keys(rawRows[0] || {});
    const nameKey = headers.find((h) => attHeaderKey(h) === "name");
    const idKey = headers.find((h) => attHeaderKey(h) === "employeeId");
    const deptKey = headers.find((h) => attHeaderKey(h) === "department");
    const dayHeaders = headers.filter((h) => /^\d{1,2}$/.test(String(h).trim()) && Number(h) >= 1 && Number(h) <= 31);

    const results = [];
    rawRows.forEach((rawRow, idx) => {
      const empName = String(rawRow[nameKey] || "").trim();
      const rawIdVal = rawRow[idKey];
      let empId = rawIdVal ? Number(rawIdVal) : null;
      let empIdCode = null;
      let matchedEmpName = "";
      if (!empId && rawIdVal && String(rawIdVal).trim()) {
        const rawStr = String(rawIdVal).trim();
        const codeMatch = employeeLookup.find((e) => e.code && e.code.toLowerCase() === rawStr.toLowerCase());
        if (codeMatch) { empId = codeMatch.id; empIdCode = codeMatch.code; matchedEmpName = codeMatch.name; }
      } else if (empId) {
        const idMatch = employeeLookup.find((e) => e.id === empId);
        if (idMatch) { empIdCode = idMatch.code; matchedEmpName = idMatch.name; }
      }
      const dept = deptKey ? String(rawRow[deptKey] || "").trim() : "";
      dayHeaders.forEach((dh) => {
        const dayNum = Number(dh);
        const rawVal = String(rawRow[dh] ?? "").trim().toLowerCase();
        if (MATRIX_OFF_VALUES.has(rawVal)) return;
        const isHalfDay = rawVal === "half day";
        const statusVal = normalizeAttStatus(rawRow[dh]);
        const dateStr = toLocalDateStr(new Date(uploadYear, monthFromSheet, dayNum));
        const record = {
          employeeId: empId,
          name: empName,
          department: dept,
          date: dateStr,
          checkIn: "",
          checkOut: "",
          status: statusVal,
          // PL / UL / SL / CL name the kind of leave; a plain "leave" has no type.
          leaveType: statusVal === "leave" ? normalizeAttLeaveType(rawVal) : null,
          isHalfDay,
          breakMinutes: 60,
          checkInPeriod: "AM",
          checkOutPeriod: "PM",
          hours: "",
          rewards: 0,
          bonus: 0,
          otherCompensation: 0,
          notes: "",
        };
        const errors = [];
        if (!record.name && !record.employeeId) errors.push(problem("employee", "Employee name or ID is required"));
        if (!record.date) errors.push(problem("date", "Date is required"));
        if (!KNOWN_ATT_STATUS_VALUES.has(rawVal)) {
          errors.push(problem("status", `Day ${dayNum}: "${String(rawRow[dh]).trim()}" is not a status. Use present, absent, leave, half day or off`));
        }
        if (record.employeeId && record.name && matchedEmpName) {
          const uploadedName = record.name.toLowerCase().trim();
          if (!uploadedName.includes(matchedEmpName) && !matchedEmpName.includes(uploadedName)) {
            const uploadedWords = uploadedName.split(/\s+/);
            const expectedWords = matchedEmpName.split(/\s+/);
            const nameMismatch = !uploadedWords.some((w) => w.length >= 3 && expectedWords.includes(w));
            if (nameMismatch) errors.push(problem("employee", `Name mismatch: code ${empIdCode || record.employeeId} belongs to "${matchedEmpName}", not "${record.name}"`));
          }
        }
        results.push({ record, errors, notes: [], sheet: sheetName, rowNum: idx + 2, matchedExisting: existingEmpIds.has(String(record.employeeId)) || (empIdCode && existingEmpIds.has(empIdCode)) });
      });
    });
    return results;
  }

  if (workbook.SheetNames.length === 0) throw new Error("No sheets found in the file.");

  let allParsed = [];

  workbook.SheetNames.forEach((sName) => {
    if (String(sName).trim().toLowerCase() === "instructions") return;   // the template's how-to sheet holds no attendance
    const sheet = workbook.Sheets[sName];

    const summaryInfo = findSummaryHeaderRow(sheet);
    if (summaryInfo) {
      const monthFromSheet = detectMonthFromSheetName(sName);
      const month = monthFromSheet !== null ? monthFromSheet : uploadMonth;
      allParsed = allParsed.concat(parseSummarySheet(summaryInfo, sName, month));
      return;
    }

    const rawRows = XLSX.utils.sheet_to_json(sheet, { defval: "" });
    if (rawRows.length === 0) return;

    const headers = Object.keys(rawRows[0] || {});
    if (isMatrixSheet(headers)) {
      const monthFromSheet = detectMonthFromSheetName(sName);
      const month = monthFromSheet !== null ? monthFromSheet : uploadMonth;
      allParsed = allParsed.concat(parseMatrixSheet(rawRows, sName, month));
    } else {
      const seenEmpDatePairs = new Set();
      rawRows.forEach((rawRow, idx) => {
        const mapped = {};
        for (const [rawHeader, rawValue] of Object.entries(rawRow)) {
          const key = attHeaderKey(rawHeader);
          if (key) mapped[key] = rawValue;
        }
        const rawEmployeeVal = mapped.employeeId;
        const employeeIdNum = rawEmployeeVal ? Number(rawEmployeeVal) : null;
        let resolvedEmpId = !isNaN(employeeIdNum) && employeeIdNum ? employeeIdNum : null;
        let empCodeVal = null;
        let matchedEmpName = "";
        if (!resolvedEmpId && rawEmployeeVal && String(rawEmployeeVal).trim()) {
          const rawStr = String(rawEmployeeVal).trim();
          const codeMatch = employeeLookup.find((e) => e.code && e.code.toLowerCase() === rawStr.toLowerCase());
          if (codeMatch) {
            resolvedEmpId = codeMatch.id;
            empCodeVal = codeMatch.code;
            matchedEmpName = codeMatch.name;
          }
        } else if (resolvedEmpId) {
          const idMatch = employeeLookup.find((e) => e.id === resolvedEmpId);
          if (idMatch) { empCodeVal = idMatch.code; matchedEmpName = idMatch.name; }
        }
        const rawStatus = String(mapped.status || "").trim().toLowerCase();
        const isHalfDay = rawStatus === "half day";
        const looksLikeName = rawEmployeeVal && !resolvedEmpId && !mapped.name;
        const record = {
          employeeId: looksLikeName ? null : resolvedEmpId,
          employeeCode: empCodeVal || (!isNaN(employeeIdNum) ? null : (resolvedEmpId ? null : String(rawEmployeeVal || "").trim())),
          name: looksLikeName ? String(rawEmployeeVal).trim() : String(mapped.name || "").trim(),
          department: String(mapped.department || "").trim(),
          date: normalizeAttDate(mapped.date),
          checkIn: normalizeAttTime(mapped.checkIn),
          checkOut: normalizeAttTime(mapped.checkOut),
          status: normalizeAttStatus(mapped.status),
          isHalfDay,
          // Prefer an explicit "Leave Type" column, but most sheets encode the
          // sub-type directly in the Status cell instead (e.g. "PL"/"CL"/"SL"/"UL")
          // with no separate column at all — fall back to inferring it from
          // Status so that data isn't silently dropped.
          leaveType: normalizeAttLeaveType(mapped.leaveType) || normalizeAttLeaveType(mapped.status),
          breakMinutes: breakMinutesCell(mapped.breakMinutes),
          checkInPeriod: "AM",
          checkOutPeriod: "PM",
          hours: mapped.hours !== "" && mapped.hours != null ? String(mapped.hours) : "",
          rewards: Number(mapped.rewards) || 0,
          bonus: Number(mapped.bonus) || 0,
          otherCompensation: Number(mapped.otherCompensation) || 0,
          notes: String(mapped.notes || "").trim(),
        };
        if (record.checkIn) {
          const [h] = record.checkIn.split(":").map(Number);
          record.checkInPeriod = h >= 12 ? "PM" : "AM";
        }
        if (record.checkOut) {
          const [h] = record.checkOut.split(":").map(Number);
          record.checkOutPeriod = h >= 12 ? "PM" : "AM";
        }
        if (record.checkIn && record.checkOut) {
          record.hours = String(calculateDecimalHours(record.checkIn, record.checkOut, record.breakMinutes, record.checkInPeriod, record.checkOutPeriod));
        }
        if (record.status !== "leave") {
          record.leaveType = null;
        }
        const errors = [];
        if (!record.name && !record.employeeId) errors.push(problem("employee", "Employee name or ID is required"));
        if (!record.date) errors.push(problem("date", "Date is required"));
        if (record.employeeId && record.name && matchedEmpName) {
          const uploadedName = record.name.toLowerCase().trim();
          if (matchedEmpName && uploadedName && !uploadedName.includes(matchedEmpName) && !matchedEmpName.includes(uploadedName)) {
            const uploadedWords = uploadedName.split(/\s+/);
            const expectedWords = matchedEmpName.split(/\s+/);
            const nameMismatch = !uploadedWords.some((w) => w.length >= 3 && expectedWords.includes(w));
            if (nameMismatch) errors.push(problem("employee", `Name mismatch: code ${record.employeeCode || record.employeeId} belongs to "${matchedEmpName}", not "${record.name}"`));
          }
        }
        const notes = [];
        const otMinutes = overtimeCellMinutes(mapped.otHours);
        const otApproved = overtimeApprovedCell(mapped.otApproved);
        if (Number.isNaN(otMinutes)) errors.push(problem("OT hours", `"${mapped.otHours}" is not a number of hours. Use 1.5 or 1:30`));
        else if (otMinutes !== null && record.status === "present") record.overtimeMinutes = otMinutes;
        else if (otMinutes) notes.push("OT hours are ignored on a day that is not worked");
        if (otApproved === null) errors.push(problem("OT approved", `"${mapped.otApproved}" is not Y or N`));
        if (!rawStatus && !record.checkIn && !record.checkOut && !record.hours) notes.push("No status, times or hours: read as present");
        else if (rawStatus && !KNOWN_ATT_STATUS_VALUES.has(rawStatus)) notes.push(`"${String(mapped.status).trim()}" was read as present`);
        // Bug 3 (2027-01-01): a worked row on a public holiday or weekly off is kept, saved as holiday / off-day work (never deducted).
        if (record.status === "present" && record.date) {
          const country = String(employeeLookup.find((e) => e.id === record.employeeId)?.country || "").trim().toUpperCase();
          const onHoliday = typeof isHolidayFor === "function" && isHolidayFor(record.date, country);
          const onWeeklyOff = !onHoliday && offDaysFor(country).includes(new Date(`${record.date}T00:00:00`).getDay());
          if (onHoliday || onWeeklyOff) {
            record.offDayWork = onHoliday ? "holiday" : "weekly_off";
            notes.push(`${onHoliday ? "Public holiday" : "Weekly off"}: saved as ${onHoliday ? "holiday" : "off-day"} work (never deducted), paid as a normal working day. Set OT in Summary if this day should be paid extra.`);
          }
        }
        const empDateKey = `${record.employeeId || record.name}|${record.date}`;
        if (record.employeeId && record.date && seenEmpDatePairs.has(empDateKey)) {
          errors.push(problem("date", "Duplicate entry for this employee on this date"));
        }
        if (record.employeeId && record.date) seenEmpDatePairs.add(empDateKey);
        allParsed.push({ record, errors, notes, overtimeApproved: otApproved === true, sheet: sName, rowNum: idx + 2, matchedExisting: existingEmpIds.has(String(record.employeeId)) || (record.employeeCode && existingEmpIds.has(record.employeeCode)) });
      });
    }
  });

  if (allParsed.length === 0) {
    throw new Error("No data rows found. Make sure the first row has headers and there's at least one data row below it.");
  }
  // Attendance is only recorded for Active employees, and only for the
  // country selected at the top of the page — flag the rest here, before
  // saving, instead of letting the server skip them silently.
  const lookupById = new Map(employeeLookup.map((e) => [String(e.id), e]));
  allParsed.forEach((row) => {
    if (row.record.date && !isRealDate(row.record.date)) row.errors.push(problem("date", `"${row.record.date}" is not a date. Use YYYY-MM-DD`));
    if (!Number.isInteger(row.record.breakMinutes) || row.record.breakMinutes < 0) row.errors.push(problem("break", `"${row.record.breakMinutes}" is not a number of whole minutes`));
    if (row.record.status === "leave" && !row.record.leaveType && !row.record.isHalfDay) row.notes.push("Leave without a type is saved as unpaid leave");
    const emp = row.record.employeeId ? lookupById.get(String(row.record.employeeId)) : null;
    if (!emp) return;
    const who = emp.displayName || row.record.name || `Employee ${emp.code || emp.id}`;
    if (emp.employeeStatus && emp.employeeStatus !== "Active") {
      row.errors.push(problem("employee", `${who} is ${emp.employeeStatus} — attendance is only recorded for Active employees`));
    }
    if (scope.country && !scope.matches(emp)) {
      row.errors.push(problem("employee", `${who} is in ${emp.countryCode || "another country"}, not ${scope.label} — choose "All countries" at the top to upload them`));
    }
  });
  return allParsed;
}
