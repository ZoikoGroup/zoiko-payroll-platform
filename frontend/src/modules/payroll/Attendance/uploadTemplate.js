// Builds the attendance templates (Day, Month / Year with clock times, Month / Year summary).
import * as XLSX from "xlsx";
import { toLocalDateStr } from "./attendanceTime.js";

// Optional columns: a sheet without them is read exactly as before.
const OVERTIME_HEADERS = ["OT Hours", "OT Approved (Y/N)"];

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
      const headers = ["Employee Name", "Employee ID", "Department", "Total Working Days", "Present Days", "Paid Leave", "Unpaid Leave", "Leave", "Absent", "Total Hours", "Fixed Break (min)"];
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

  const clockTag = hasClockData ? "_with_clock" : "_summary";
  const fileName = mode === "month"
    ? `attendance_template_${monthNames[uploadMonth].toLowerCase()}_${uploadYear}${clockTag}${countrySuffix}.xlsx`
    : `attendance_template_${uploadYear}${clockTag}${countrySuffix}.xlsx`;
  return { workbook: wb, fileName };
}
