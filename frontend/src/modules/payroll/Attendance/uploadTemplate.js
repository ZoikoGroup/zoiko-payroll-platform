// Builds the attendance templates (Day, Month / Year with clock times, Month / Year summary).
import * as XLSX from "xlsx";
import { toLocalDateStr } from "./attendanceTime.js";

// Optional columns: a sheet without them is read exactly as before.
const OVERTIME_HEADERS = ["OT Hours", "OT Approved (Y/N)"];

// Summary sheet columns added 2026-12-24, after the old ones so older sheets read the same.
const SUMMARY_EXTRA_HEADERS = ["Half Days (unpaid)", "Overtime Hours (month)", "OT Approved (Y/N)"];

// The how-to sheet at the end of every template (the parser skips a sheet named "Instructions").
export const INSTRUCTION_LINES = {
  common: [
    "How payroll reads this sheet",
    "Pay is reduced only by Absent days and Unpaid Leave (a half day deducts half a day). Paid leave and present days are paid in full.",
    "Holidays and weekly offs don't need a row. If someone worked one, enter it and it is saved as holiday work: never deducted, paid as a normal working day or as overtime (choose in Attendance > Day overrides; the default is set in Payroll Policy > Leave & Overtime).",
    "Overtime is paid only for time beyond where overtime starts (Payroll Policy > Leave & Overtime: the standard working day, or each category's expected hours), above the minimum overtime, at your rate per hour for the employee's currency.",
    "Hours worked decide the day: the expected hours or more (less the grace time) = full day; the half-day hours to under the expected hours = half day (half a day unpaid); under the half-day hours = absent (the whole day unpaid). An admin can change a day in Attendance > Summary > Day overrides.",
  ],
  summary: [
    "Summary columns",
    "Total Working Days: optional check. Present + leave + absent + half days should add up to it; a difference is shown as a note.",
    "Leave is the total of all leave; Paid Leave and Unpaid Leave are the parts of it you know.",
    "Half Days (unpaid): days worked half; each deducts half a day's salary.",
    "Hours per Day: hours worked on each present day (the older heading Total Hours still works). Fixed Break (min): blank = 60, 0 = no break.",
    "Overtime Hours (month): the month's overtime in hours (12.5 or 12:30). It is added to the last present days (at most 8 h a day) on top of Hours per Day.",
    "OT Approved (Y/N): Y approves that overtime when the policy needs approval.",
  ],
  clock: [
    "Clock-in / clock-out columns",
    "One row per employee per day. Hours = Check Out - Check In - Break (min); blank break = 60, 0 = no break.",
    "OT Hours: optional limit for that day's overtime (blank = the policy decides, 0 = no overtime). OT Approved (Y/N): Y approves it.",
  ],
};

function appendInstructions(wb, kind) {
  const lines = [...INSTRUCTION_LINES.common, "", ...(INSTRUCTION_LINES[kind] || [])];
  const ws = XLSX.utils.aoa_to_sheet(lines.map((l) => [l]));
  ws["!cols"] = [{ wch: 140 }];
  XLSX.utils.book_append_sheet(wb, ws, "Instructions");
}

// employees: [{ name, code, dept }] -> { workbook, fileName }
export function buildAttendanceTemplate({ employees, mode, uploadMonth, uploadYear, hasClockData, countrySuffix }) {
  const wb = XLSX.utils.book_new();

  if (mode === "day") {
    const headers = [
      "Employee Name", "Employee ID", "Department", "Date (YYYY-MM-DD)",
      "Check In", "Check Out", "Status", "Leave Type", "Break (min)",
      "Total Hours", "Rewards", "Bonus", "Other Compensation", "Notes", ...OVERTIME_HEADERS,
    ];
    const today = new Date();
    const dateStr = toLocalDateStr(today);
    const rows = employees.map((emp) => ({
      "Employee Name": emp.name,
      "Employee ID": emp.code,
      "Department": emp.dept,
      "Date (YYYY-MM-DD)": dateStr,
      "Check In": "",
      "Check Out": "",
      "Status": "",
      "Leave Type": "",
      "Break (min)": "",
      "Total Hours": "",
      "Rewards": "",
      "Bonus": "",
      "Other Compensation": "",
      "Notes": "",
      "OT Hours": "",
      "OT Approved (Y/N)": "",
    }));
    const ws = XLSX.utils.json_to_sheet(rows, { header: headers });
    ws["!cols"] = headers.map((h) => ({ wch: Math.max(h.length, 18) }));
    XLSX.utils.book_append_sheet(wb, ws, "Attendance");
    appendInstructions(wb, "clock");
    return { workbook: wb, fileName: `attendance_upload_template${countrySuffix}.xlsx` };
  }

  const monthNames = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
  const monthNamesFull = ["January","February","March","April","May","June","July","August","September","October","November","December"];
  const months = mode === "month" ? [uploadMonth] : [0,1,2,3,4,5,6,7,8,9,10,11];

  months.forEach((month) => {
    const daysInMonth = new Date(uploadYear, month + 1, 0).getDate();
    const periodLabel = `01 ${monthNames[month]} ${uploadYear} \u2013 ${daysInMonth} ${monthNames[month]} ${uploadYear}`;

    if (hasClockData) {
      const headers = [
        "Employee Name", "Employee ID", "Department", "Date",
        "Check In", "Check Out", "Break (min)", "Total Hours",
        "Status", "Leave Type", "Rewards", "Bonus", "Other Compensation", "Notes", ...OVERTIME_HEADERS,
      ];
      const dateList = [];
      for (let day = 1; day <= daysInMonth; day++) {
        dateList.push(toLocalDateStr(new Date(uploadYear, month, day)));
      }
      const rows = [];
      for (const emp of employees) {
        for (const d of dateList) {
          rows.push({
            "Employee Name": emp.name,
            "Employee ID": emp.code,
            "Department": emp.dept,
            "Date": d,
            "Check In": "",
            "Check Out": "",
            "Break (min)": "",
            "Total Hours": "",
            "Status": "",
            "Leave Type": "",
            "Rewards": "",
            "Bonus": "",
            "Other Compensation": "",
            "Notes": "",
            "OT Hours": "",
            "OT Approved (Y/N)": "",
          });
        }
      }
      const ws = XLSX.utils.json_to_sheet(rows, { header: headers });
      ws["!cols"] = headers.map((h) => ({ wch: Math.max(h.length, 18) }));
      XLSX.utils.book_append_sheet(wb, ws, monthNames[month]);
    } else {
      const headers = ["Employee Name", "Employee ID", "Department", "Total Working Days", "Present Days", "Paid Leave", "Unpaid Leave", "Leave", "Absent", "Hours per Day", "Fixed Break (min)", ...SUMMARY_EXTRA_HEADERS];
      const mergeCols = headers.length - 1;
      const blankRow = (fillIndex0) => {
        const row = new Array(headers.length).fill("");
        if (fillIndex0 !== undefined) row[0] = fillIndex0;
        return row;
      };
      const aoa = [
        blankRow(`Monthly Attendance Report \u2014 ${monthNamesFull[month]} ${uploadYear}`),
        blankRow(`Total Employees: ${employees.length} | Report Period: ${periodLabel}`),
        blankRow(),
        headers,
        ...employees.map((emp) => {
          const row = blankRow();
          row[0] = emp.name;
          row[1] = emp.code;
          row[2] = emp.dept;
          return row;
        }),
      ];
      const ws = XLSX.utils.aoa_to_sheet(aoa);
      ws["!merges"] = [
        { s: { r: 0, c: 0 }, e: { r: 0, c: mergeCols } },
        { s: { r: 1, c: 0 }, e: { r: 1, c: mergeCols } },
      ];
      ws["!cols"] = headers.map((h) => ({ wch: Math.max(h.length, 18) }));
      XLSX.utils.book_append_sheet(wb, ws, monthNames[month]);
    }
  });

  appendInstructions(wb, hasClockData ? "clock" : "summary");
  const clockTag = hasClockData ? "_with_clock" : "_summary";
  const fileName = mode === "month"
    ? `attendance_template_${monthNames[uploadMonth].toLowerCase()}_${uploadYear}${clockTag}${countrySuffix}.xlsx`
    : `attendance_template_${uploadYear}${clockTag}${countrySuffix}.xlsx`;
  return { workbook: wb, fileName };
}
