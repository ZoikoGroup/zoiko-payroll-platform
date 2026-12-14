import { useState, useEffect, useCallback, useMemo, useRef } from "react";
import { CalendarCheck, Clock, Users, FileText, List, CalendarDays, Save, DollarSign, Gift, Plus, X, Search, CalendarRange, UserRoundCheck, BadgePlus, Trash2, Upload, FileSpreadsheet, Download, CheckCircle } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../../../context/AuthContext";
import { useToast } from "../ToastContext";
import { getEmployeeRoster, saveAttendanceRecordsInBatches, checkAttendanceConflicts, summariseAttendanceRecords, describeAttendanceSaveError, getAttendanceRecords, getAttendanceRecordsPaginated, getAttendanceSummaryByEmployee, getHolidays, getPayrollLeaveRequests, getActivePolicy } from "../../../service/payrollService";
import { useCountryScope } from "../useCountryScope";
import CountryScopeSelect from "../CountryScopeSelect";
import * as XLSX from "xlsx";
import PeriodSelector from "./PeriodSelector";
import RecordedAttendanceSection from "./RecordedAttendanceSection";
import { recordedIdSet, savedEmployeeIds, sortRecordedFirst } from "./recordedAttendance";
import AttendanceGrid, { MAX_GRID_DAYS } from "./AttendanceGrid";
import { cellEditRecord, coverageByDay, daysBetween, loadSavedPeriod, savePeriod } from "./periodPresets";
import OverwriteDialog from "./OverwriteDialog";
import EmployeeMultiSelect from "./EmployeeMultiSelect";
import OvertimeTab from "./OvertimeTab";
import { attendanceSourceFlags, noAttendanceSource, visibleAttendanceTabs, NO_SOURCE_BANNER, MANUAL_OFF_NOTE } from "./attendanceSources";
import { resolveBulkTargetIds, selectableEmployees } from "./employeeSelection";
import { conflictDecision, recalcBanner } from "./overwriteGuard";

function formatStandardDay(minutes) {
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m ? `${h} h ${m} min` : `${h} h`;
}

function lsKey(orgId) {
  return orgId ? `zoiko_payroll_attendance_${orgId}` : null;
}

function getLocalRecords(orgId) {
  const key = lsKey(orgId);
  if (!key) return {};
  try { return JSON.parse(localStorage.getItem(key) || "{}"); } catch { return {}; }
}

function setLocalRecords(map, orgId) {
  const key = lsKey(orgId);
  if (!key) return;
  try { localStorage.setItem(key, JSON.stringify(map)); } catch { /* storage unavailable — non-fatal */ }
}

function clearLocalRecords(orgId) {
  const key = lsKey(orgId);
  if (!key) return;
  try { localStorage.removeItem(key); } catch { /* storage unavailable — non-fatal */ }
}

// Attendance used to be written into this browser's localStorage on every
// save and kept there when the server save failed ("saved locally"). Payroll
// only ever reads the server, so those rows were invisible to it. Nothing
// writes this cache any more; it is only read once to find rows that never
// reached the server, so the user can sync or discard them.
function flattenLocalRecords(orgId) {
  const local = getLocalRecords(orgId);
  const rows = [];
  Object.entries(local).forEach(([d, list]) => {
    (Array.isArray(list) ? list : []).forEach((rec) => {
      if (rec && typeof rec === "object") rows.push({ ...rec, date: rec.date || d });
    });
  });
  return rows;
}

// A stable per-record identity for de-duping/merging. Falls back to name when
// employeeId is missing (e.g. a name-matched upload with no ID column) — using
// employeeId alone in that case would collapse every unmatched employee sharing
// a date into a single key, silently discarding all but the last one.
function recordKey(rec) {
  const id = rec.employeeId;
  const idPart = (id !== null && id !== undefined && id !== "") ? String(id) : `name:${String(rec.name || rec.employee || "unknown").trim().toLowerCase()}`;
  return `${idPart}-${rec.date}`;
}

function to24h(time, period) {
  if (!time) return "";
  const [h, m] = time.split(":").map(Number);
  if (isNaN(h) || isNaN(m)) return time;
  // If hour is already >= 13, it's likely already 24h format — skip AM/PM conversion
  if (h >= 13 || (h === 0 && period !== "AM")) {
    return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
  }
  let h24 = h;
  if (period === "PM" && h < 12) h24 = h + 12;
  if (period === "AM" && h === 12) h24 = 0;
  return `${String(h24).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
}

function calculateHours(checkIn, checkOut, breakMinutes, inPeriod, outPeriod) {
  const ci = inPeriod ? to24h(checkIn, inPeriod) : checkIn;
  const co = outPeriod ? to24h(checkOut, outPeriod) : checkOut;
  if (!ci || !co) return "";
  const [inH, inM] = ci.split(":").map(Number);
  const [outH, outM] = co.split(":").map(Number);
  if (isNaN(inH) || isNaN(inM) || isNaN(outH) || isNaN(outM)) return "";
  const inTotal = inH * 60 + inM;
  const outTotal = outH * 60 + outM;
  let diff = outTotal - inTotal;
  if (diff < 0) diff += 1440;
  const mins = Math.max(0, diff - (Number(breakMinutes) || 0));
  const hrs = Math.floor(mins / 60);
  const rem = mins % 60;
  return `${hrs}h ${rem}m`;
}

function calculateDecimalHours(checkIn, checkOut, breakMinutes, inPeriod, outPeriod) {
  const ci = inPeriod ? to24h(checkIn, inPeriod) : checkIn;
  const co = outPeriod ? to24h(checkOut, outPeriod) : checkOut;
  if (!ci || !co) return 0;
  const [inH, inM] = ci.split(":").map(Number);
  const [outH, outM] = co.split(":").map(Number);
  if (isNaN(inH) || isNaN(inM) || isNaN(outH) || isNaN(outM)) return 0;
  const inTotal = inH * 60 + inM;
  const outTotal = outH * 60 + outM;
  let diff = outTotal - inTotal;
  if (diff < 0) diff += 1440;
  const mins = Math.max(0, diff - (Number(breakMinutes) || 0));
  return Math.round((mins / 60) * 100) / 100;
}

function formatHours(hours) {
  if (!hours && hours !== 0) return "-";
  const h = Math.floor(Number(hours));
  const m = Math.round((Number(hours) - h) * 60);
  return `${h}h ${m}m`;
}

const tabs = [
  { id: "overview",      label: "Overview",      icon: CalendarCheck },
  { id: "bulk",          label: "Bulk Attendance", icon: BadgePlus },
  { id: "upload",        label: "Upload Sheet",   icon: Upload },
  { id: "records",       label: "Records",        icon: List },
  { id: "summary",       label: "Summary",        icon: FileText },
  { id: "overtime",      label: "Overtime",       icon: Clock },
];

const STATUS_OPTIONS = ["present", "absent", "leave"];

function toLocalDateStr(d) {
  return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
}

// Excel worksheet names are limited to 31 characters.
function safeSheetName(name) {
  const cleaned = name.replace(/[\\/?*[\]:]/g, "-");
  return cleaned.slice(0, 31);
}

// Single source of truth for how dates are *displayed* to the user (as plain text,
// e.g. next to <input type="date"> fields, which render in the browser's own
// locale format). Keeps text-based date displays consistent with the native
// date picker instead of leaking raw ISO (YYYY-MM-DD) strings into the UI.
function formatDisplayDate(dateStr) {
  if (!dateStr || dateStr === "all") return dateStr;
  const [y, m, d] = dateStr.split("-");
  if (!y || !m || !d) return dateStr;
  return `${d}-${m}-${y}`;
}

const MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

function formatMonthYear(dateStr) {
  const [y, m] = dateStr.split("-").map(Number);
  return `${MONTH_NAMES[m - 1]} ${y}`;
}

// Distinct "Month Year" labels covered by a set of saved-record dates,
// oldest first — used to name exactly which period(s) are protected from a
// reset (e.g. "July 2026" or "July 2026 and August 2026").
function monthYearLabelsForDates(dates) {
  const seen = new Set();
  const labels = [];
  [...dates].sort().forEach((d) => {
    const label = formatMonthYear(d);
    if (!seen.has(label)) { seen.add(label); labels.push(label); }
  });
  if (labels.length <= 1) return labels[0] || "";
  if (labels.length === 2) return `${labels[0]} and ${labels[1]}`;
  return `${labels.slice(0, -1).join(", ")}, and ${labels[labels.length - 1]}`;
}

// Last calendar day of the month containing the given date string — native
// Date rollover handles Feb 28/29, 30-day and 31-day months, and the
// December→January boundary without any manual month-length table.
function calendarMonthEnd(dateStr) {
  const d = new Date(dateStr + "T00:00:00");
  return toLocalDateStr(new Date(d.getFullYear(), d.getMonth() + 1, 0));
}

function getDateRange(days, startDate, calendarMonth = false) {
  const today = new Date();
  const start = startDate ? new Date(startDate + "T00:00:00") : today;
  if (days <= 0) {
    // "ALL" — from the picked start date through today
    return {
      start: toLocalDateStr(start),
      end: toLocalDateStr(today),
    };
  }
  let end;
  if (calendarMonth && days === 30) {
    // The "1M" preset is a real calendar month: a start of Jan 1 means
    // Jan 1–31 (28/29 in February), not a flat 30-day span ending Jan 30.
    end = new Date(calendarMonthEnd(toLocalDateStr(start)) + "T00:00:00");
  } else {
    end = new Date(start);
    end.setDate(end.getDate() + (days - 1));
  }
  return {
    start: toLocalDateStr(start),
    end: toLocalDateStr(end),
  };
}

// Payroll Policy stores weekly off days as 0 = Monday … 6 = Sunday (Python
// weekday()); Date.getDay() counts 0 = Sunday … 6 = Saturday.
const DEFAULT_WEEKLY_OFF_JS_DAYS = [0, 6];
const JS_DAY_NAMES = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
function policyOffDaysToJs(days) {
  if (!Array.isArray(days) || !days.length || days.some((d) => !Number.isInteger(d) || d < 0 || d > 6)) {
    return DEFAULT_WEEKLY_OFF_JS_DAYS;
  }
  return [...new Set(days.map((d) => (d + 1) % 7))].sort();
}

function countBusinessDays(start, end, excludeWknds, holidaySet, offDays = DEFAULT_WEEKLY_OFF_JS_DAYS) {
  let count = 0;
  const d = new Date(start + "T00:00:00");
  const endD = new Date(end + "T00:00:00");
  while (d <= endD) {
    const day = d.getDay();
    const ds = toLocalDateStr(d);
    if (excludeWknds && offDays.includes(day)) { d.setDate(d.getDate() + 1); continue; }
    if (holidaySet && holidaySet.has(ds)) { d.setDate(d.getDate() + 1); continue; }
    count++;
    d.setDate(d.getDate() + 1);
  }
  return count;
}

export default function AttendancePage() {
  const { addToast } = useToast();
  const navigate = useNavigate();
  const { user } = useAuth();
  const orgId = user?.organization_id;
  const [activeTab, setActiveTab] = useState("overview");
  // Active employees for `date`, merged with their saved attendance.
  const [records, setRecords] = useState([]);
  // Every employee (any status), each with their effective country — the
  // country dropdown and the employee counts come from this.
  const [allEmployees, setAllEmployees] = useState([]);
  const [loading, setLoading] = useState(true);
  // Weekly off days from Payroll Policy (the same setting the payroll run's
  // attendance check uses), in Date.getDay() numbering.
  const [weeklyOffDays, setWeeklyOffDays] = useState(DEFAULT_WEEKLY_OFF_JS_DAYS);
  const [saving, setSaving] = useState(false);
  const [date, setDate] = useState(toLocalDateStr(new Date()));
  const [timeRange, setTimeRange] = useState(30);
  const [monthRange, setMonthRange] = useState(false);
  // Span of the saved attendance in the selected range, which drives "Total
  // Working Days" for the ALL view. The tables themselves come from the
  // server-side aggregates below, so raw rows are no longer held in the
  // browser at all.
  const [historyTotal, setHistoryTotal] = useState(0);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyFirstDate, setHistoryFirstDate] = useState(null);
  const [historyLastDate, setHistoryLastDate] = useState(null);
  // Server-computed per-employee aggregates for the Summary tab. These used to
  // be counted in the browser from the full history fetch.
  const [summaryRows, setSummaryRows] = useState([]);
  const [summaryTotal, setSummaryTotal] = useState(0);
  const [summaryTotals, setSummaryTotals] = useState({
    totalDays: 0, present: 0, absent: 0, leave: 0, unpaidLeaves: 0, paidLeaves: 0,
  });
  const [summaryHasMore, setSummaryHasMore] = useState(false);
  const [summaryLoading, setSummaryLoading] = useState(false);
  const [summaryError, setSummaryError] = useState(false);
  const [employeeSearch, setEmployeeSearch] = useState("");
  const [filterStartDate, setFilterStartDate] = useState(() => {
    const d = new Date();
    d.setDate(d.getDate() - 29); // default 1M range, ending today
    return toLocalDateStr(d);
  });

  const [bulkSelectedIds, setBulkSelectedIds] = useState([]);
  const [bulkMode, setBulkMode] = useState("single"); // "single" (checklist) | "all" (every active employee)
  const [bulkStartDate, setBulkStartDate] = useState("");
  const [bulkEndDate, setBulkEndDate] = useState("");
  const [bulkClockIn, setBulkClockIn] = useState("");
  const [bulkClockOut, setBulkClockOut] = useState("");
  const [bulkClockInPeriod, setBulkClockInPeriod] = useState("AM");
  const [bulkClockOutPeriod, setBulkClockOutPeriod] = useState("PM");
  const [bulkBreak, setBulkBreak] = useState("");
  const [bulkGenerating, setBulkGenerating] = useState(false);
  const [bulkPreview, setBulkPreview] = useState([]);
  const [excludeWeekends, setExcludeWeekends] = useState(true);
  const [excludeHolidays, setExcludeHolidays] = useState(true);

  const uploadFileInputRef = useRef(null);
  const [uploadFileName, setUploadFileName] = useState("");
  const [uploadParsedRows, setUploadParsedRows] = useState([]);
  const [uploadParseError, setUploadParseError] = useState("");
  const [uploadSaving, setUploadSaving] = useState(false);
  const [uploadResult, setUploadResult] = useState(null);
  const [overwritePrompt, setOverwritePrompt] = useState(null);
  const [recalcNotice, setRecalcNotice] = useState("");
  const [uploadMode, setUploadMode] = useState("day");
  const [uploadMonth, setUploadMonth] = useState(new Date().getMonth());
  const [uploadYear, setUploadYear] = useState(new Date().getFullYear());
  // The standard working day comes from Payroll Policy only (read-only here).
  const [standardDayMinutes, setStandardDayMinutes] = useState(480);
  const [sourceFlags, setSourceFlags] = useState({ manual: true, csvImport: true });
  const [holidays, setHolidays] = useState([]);
  const [holidaysLoading, setHolidaysLoading] = useState(false);
  const [showClockChoice, setShowClockChoice] = useState(false);
  // Summary tab pagination
  const [summaryPage, setSummaryPage] = useState(0);
  // Item 7: period selection. The period is stored as (filterStartDate, timeRange = days) so every existing loader is unchanged.
  const periodRange = useMemo(() => {
    const r = timeRange > 0 ? getDateRange(timeRange, filterStartDate, monthRange) : { start: filterStartDate, end: toLocalDateStr(new Date()) };
    return r;
  }, [timeRange, filterStartDate, monthRange]);
  const applyPeriod = useCallback((r) => {
    setMonthRange(false);
    setTimeRange(daysBetween(r.start, r.end));
    setFilterStartDate(r.start);
    savePeriod(orgId ? `${orgId}_${user?.id ?? user?.email ?? ""}` : "", r);
  }, [orgId, user]);
  const periodRestoredRef = useRef(false);
  useEffect(() => {
    if (periodRestoredRef.current || !user) return;
    periodRestoredRef.current = true;
    const saved = loadSavedPeriod(orgId ? `${orgId}_${user?.id ?? user?.email ?? ""}` : "");
    if (saved) { setMonthRange(false); setTimeRange(daysBetween(saved.start, saved.end)); setFilterStartDate(saved.start); }
  }, [user, orgId]);
  const [gridRows, setGridRows] = useState([]);
  const [gridLoading, setGridLoading] = useState(false);
  const [gridVersion, setGridVersion] = useState(0);
  const [justSavedIds, setJustSavedIds] = useState([]);
  const [recordedScrollKey, setRecordedScrollKey] = useState(0);
  const SUMMARY_PAGE_SIZE = 50;

  const loadRecords = useCallback(async () => {
    const requestId = ++recordsRequestIdRef.current;
    setLoading(true);
    try {
      const [rosterData, savedRecords, leaveReqs] = await Promise.all([
        // Every status: Active rows are the attendance list; the rest only
        // count toward "Total Employees" and the country dropdown.
        getEmployeeRoster(),
        getAttendanceRecords({ startDate: date, endDate: date }),
        getPayrollLeaveRequests({ status: "approved" }),
      ]);
      const approvedList = Array.isArray(leaveReqs) ? leaveReqs : [];
      const leaveMap = new Map();
      approvedList.forEach((lr) => {
        if (!lr.startDate || !lr.endDate) return;
        if (date >= lr.startDate && date <= lr.endDate) {
          leaveMap.set(String(lr.employeeId), lr.leaveType || "paid");
        }
      });
      const savedMap = new Map(
        (Array.isArray(savedRecords) ? savedRecords : []).map((r) => [String(r.employeeId), r])
      );
      const roster = Array.isArray(rosterData) ? rosterData : [];
      let apiList = roster.filter((emp) => emp.employeeStatus === "Active").map((emp) => {
        const saved = savedMap.get(String(emp.employeeId));
        if (saved) {
          return {
            ...emp,
            ...saved,
            breakMinutes: saved.breakMinutes ?? 60,
            checkInPeriod: saved.checkInPeriod || "AM",
            checkOutPeriod: saved.checkOutPeriod || "PM",
          };
        }
        const approvedLeaveType = leaveMap.get(String(emp.employeeId));
        return {
          ...emp,
          breakMinutes: 60,
          checkInPeriod: "AM",
          checkOutPeriod: "PM",
          status: approvedLeaveType ? "leave" : "present",
          leaveType: approvedLeaveType || undefined,
        };
      });
      if (requestId === recordsRequestIdRef.current) {
        setRecords(apiList);
        setAllEmployees(roster);
      }
    } catch (err) {
      if (requestId === recordsRequestIdRef.current) {
        addToast?.(`Couldn't load attendance from the server: ${describeAttendanceSaveError(err)}`, "error");
      }
    } finally {
      if (requestId === recordsRequestIdRef.current) setLoading(false);
    }
  }, [addToast, date]);

  useEffect(() => {
    loadRecords();
  }, [loadRecords]);

  // ── Country filter (one for the whole page) ──
  const scope = useCountryScope({ employees: allEmployees, storageKey: `zoiko_attendance_country_${orgId || "x"}` });
  const countryParam = scope.serverCountry;
  const visibleRecords = useMemo(() => records.filter(scope.matches), [records, scope.matches]);
  const visibleEmployeeCount = useMemo(() => allEmployees.filter(scope.matches).length, [allEmployees, scope.matches]);
  const countrySuffix = scope.country ? `_${(scope.isOther ? "other" : scope.country).toLowerCase()}` : "";

  useEffect(() => {
    let cancelled = false;
    getActivePolicy()
      .then((policy) => {
        if (cancelled) return;
        setWeeklyOffDays(policyOffDaysToJs(policy?.attendanceWeeklyOffDays));
        if (policy?.standardDayEffectiveMinutes) setStandardDayMinutes(policy.standardDayEffectiveMinutes);
        setSourceFlags(attendanceSourceFlags(policy?.integrations));
      })
      .catch(() => { /* keep Sat/Sun, the policy default */ });
    return () => { cancelled = true; };
  }, []);
  const weeklyOffLabel = weeklyOffDays.map((d) => JS_DAY_NAMES[d]).join(" & ");

  function todayStr() {
    return toLocalDateStr(new Date());
  }

  function isFutureDate(dateStr) {
    return !!dateStr && dateStr > todayStr();
  }

  const recordsRequestIdRef = useRef(0);
  const historyRequestIdRef = useRef(0);
  const summaryRequestIdRef = useRef(0);

  // The History and Summary tabs both render per-employee aggregates, which the
  // server now computes. So the raw attendance rows are no longer needed to
  // build a table at all -- the only thing still needed from them is the span
  // of saved attendance in the selected range, which drives "Total Working
  // Days" for the ALL view. That is a single row fetch, not a full download.
  const loadHistory = useCallback(async (days) => {
    const requestId = ++historyRequestIdRef.current;
    setHistoryLoading(true);
    const range = days === 0 ? null : getDateRange(days, filterStartDate, monthRange);
    const params = { ...(range ? { startDate: range.start, endDate: range.end } : {}), country: countryParam };

    try {
      // limit=1: only the span and total are read from this response.
      const page = await getAttendanceRecordsPaginated(params, 1, 0);
      if (requestId !== historyRequestIdRef.current) return;
      if (page.error) {
        setHistoryTotal(0);
        setHistoryFirstDate(null);
        setHistoryLastDate(null);
        return;
      }
      setHistoryTotal(page.total);
      setHistoryFirstDate(page.firstDate || null);
      setHistoryLastDate(page.lastDate || null);
    } catch {
      // keep whatever span is already shown
    } finally {
      if (requestId === historyRequestIdRef.current) setHistoryLoading(false);
    }
  }, [filterStartDate, monthRange, countryParam]);

  // Per-employee aggregates for the Summary tab, computed by the server.
  // `summaryPage` is server-side, and `employeeSearch` is sent to the server so
  // it matches every employee rather than only the page that happens to be
  // loaded.
  const loadSummary = useCallback(async (page = 0, search = "") => {
    const requestId = ++summaryRequestIdRef.current;
    const days = timeRange;
    const range = days === 0 ? null : getDateRange(days, filterStartDate, monthRange);
    const params = {
      startDate: range?.start,
      endDate: range?.end,
      search: search?.trim() || undefined,
      country: countryParam,
    };
    setSummaryLoading(true);
    try {
      const res = await getAttendanceSummaryByEmployee({
        ...params, limit: SUMMARY_PAGE_SIZE, offset: page * SUMMARY_PAGE_SIZE,
      });
      if (requestId !== summaryRequestIdRef.current) return;
      if (res.error) {
        setSummaryError(true);
        setSummaryRows([]);
        setSummaryTotal(0);
        setSummaryHasMore(false);
        return;
      }
      setSummaryError(false);
      setSummaryRows(res.items);
      setSummaryTotal(res.total);
      setSummaryTotals(res.totals || {
        totalDays: 0, present: 0, absent: 0, leave: 0, unpaidLeaves: 0, paidLeaves: 0,
      });
      setSummaryHasMore(res.hasMore);
    } catch {
      setSummaryError(true);
    } finally {
      if (requestId === summaryRequestIdRef.current) setSummaryLoading(false);
    }
  }, [timeRange, filterStartDate, monthRange, countryParam]);

  // Day-by-day rows for the period grid + coverage heatmap (capped: long periods are not drawn).
  useEffect(() => {
    if (activeTab !== "records") return undefined;
    if (daysBetween(periodRange.start, periodRange.end) > MAX_GRID_DAYS) { setGridRows([]); return undefined; }
    let cancelled = false;
    setGridLoading(true);
    (async () => {
      const out = [];
      for (let offset = 0; offset < 5000; offset += 500) {
        const page = await getAttendanceRecordsPaginated({ startDate: periodRange.start, endDate: periodRange.end, country: countryParam }, 500, offset);
        if (page.error) break;
        out.push(...page.items);
        if (!page.hasMore || !page.items.length) break;
      }
      if (!cancelled) { setGridRows(out); setGridLoading(false); }
    })();
    return () => { cancelled = true; };
  }, [activeTab, periodRange, countryParam, historyTotal, gridVersion]);
  const coverage = useMemo(() => coverageByDay(gridRows, summaryTotal), [gridRows, summaryTotal]);

  useEffect(() => {
    loadHistory(timeRange);
    resetSummaryPagination();
  }, [timeRange, loadHistory]);

  // Clean up old unscoped localStorage keys from prior sessions
  useEffect(() => {
    if (!orgId) return;
    const prefix = "zoiko_payroll_attendance";
    const currentKey = lsKey(orgId);
    const toRemove = [];
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i);
      if (key && key.startsWith(prefix) && key !== currentKey) {
        toRemove.push(key);
      }
    }
    toRemove.forEach((key) => { try { localStorage.removeItem(key); } catch { /* storage unavailable — non-fatal */ } });
  }, [orgId]);

  // Rows left in this browser by the old "saved locally" fallback that the
  // server doesn't have. Compared against the server (not just "the cache is
  // non-empty") because the old code also mirrored every SUCCESSFUL save
  // into the cache. Anything already on the server is dropped silently.
  const [localOnly, setLocalOnly] = useState(null);
  const [localOnlySyncing, setLocalOnlySyncing] = useState(false);

  const findLocalOnlyRecords = useCallback(async () => {
    if (!orgId) return;
    const rows = flattenLocalRecords(orgId).filter((r) => r.date);
    if (!rows.length) { setLocalOnly(null); return; }
    const dates = rows.map((r) => r.date).sort();
    const firstDate = dates[0];
    const lastDate = dates[dates.length - 1];
    const serverById = new Set();
    const serverByName = new Set();
    const PAGE = 1000;
    for (let offset = 0; ; offset += PAGE) {
      const page = await getAttendanceRecordsPaginated({ startDate: firstDate, endDate: lastDate }, PAGE, offset);
      if (page.error) return;   // can't compare — leave the cache alone, try again next visit
      page.items.forEach((r) => {
        serverById.add(`${r.employeeId}-${r.date}`);
        if (r.name) serverByName.add(`${String(r.name).trim().toLowerCase()}-${r.date}`);
      });
      if (!page.hasMore) break;
    }
    const seen = new Set();
    const missing = rows.filter((r) => {
      const key = recordKey(r);
      if (seen.has(key)) return false;
      seen.add(key);
      const hasId = r.employeeId !== null && r.employeeId !== undefined && r.employeeId !== "";
      if (hasId) return !serverById.has(`${r.employeeId}-${r.date}`);
      return !serverByName.has(`${String(r.name || "").trim().toLowerCase()}-${r.date}`);
    });
    if (!missing.length) {
      clearLocalRecords(orgId);
      setLocalOnly(null);
      return;
    }
    const missingDates = missing.map((r) => r.date).sort();
    setLocalOnly({ records: missing, firstDate: missingDates[0], lastDate: missingDates[missingDates.length - 1] });
  }, [orgId]);

  useEffect(() => { findLocalOnlyRecords(); }, [findLocalOnlyRecords]);

  async function handleSyncLocalOnly() {
    if (!localOnly?.records.length) return;
    setLocalOnlySyncing(true);
    try {
      // eslint-disable-next-line no-unused-vars
      const payload = localOnly.records.map(({ id, ...rec }) => rec);
      const result = await saveAttendanceRecordsInBatches(payload);
      clearLocalRecords(orgId);
      setLocalOnly(null);
      addToast?.(
        result.skipped > 0
          ? `Synced ${result.saved} record(s) to the server. ${result.skipped} skipped (e.g. employee no longer active).`
          : `Synced ${result.saved} record(s) to the server.`,
        result.skipped > 0 ? "warning" : "success"
      );
      await loadRecords();
      await loadHistory(timeRange);
      await loadSummary(0, employeeSearch);
    } catch (err) {
      const partial = err?.savedCount ? ` ${err.savedCount} of ${err.totalCount} were synced before the error.` : "";
      addToast?.(`Sync failed: ${describeAttendanceSaveError(err)}${partial}`, "error");
      if (err?.savedCount) await findLocalOnlyRecords();
    } finally {
      setLocalOnlySyncing(false);
    }
  }

  function handleDiscardLocalOnly() {
    if (!window.confirm(`Discard ${localOnly?.records.length || 0} attendance record(s) that exist only in this browser? They were never saved to the server and cannot be recovered.`)) return;
    clearLocalRecords(orgId);
    setLocalOnly(null);
    addToast?.("Browser-only attendance discarded.", "success");
  }

  const loadHolidays = useCallback(async () => {
    setHolidaysLoading(true);
    try {
      const data = await getHolidays();
      setHolidays(Array.isArray(data) ? data : data?.items || []);
    } catch {
      setHolidays([]);
    } finally {
      setHolidaysLoading(false);
    }
  }, []);

  useEffect(() => { loadHolidays(); }, [loadHolidays]);

  // date -> countries the holiday applies to ("" = every country). The org's
  // holiday list holds every country it pays in (IN, AU, IT, ...); a holiday
  // is a day off only for employees of its own country — the same rule as the
  // payroll run's attendance check (service.check_attendance_readiness).
  // Skipping AU's New Year's Day for India employees left 1 January
  // unrecorded and blocked the run.
  const holidayCountriesByDate = useMemo(() => {
    const map = new Map();
    holidays.forEach((h) => {
      if (!h.date) return;
      if (!map.has(h.date)) map.set(h.date, new Set());
      map.get(h.date).add(String(h.country || "").trim().toUpperCase());
    });
    return map;
  }, [holidays]);

  function isHolidayFor(dateStr, country) {
    const countries = holidayCountriesByDate.get(dateStr);
    if (!countries) return false;
    const c = String(country || "").trim().toUpperCase();
    return countries.has("") || !c || countries.has(c);
  }

  // country: the employee's (effective) country. Without one, a holiday of
  // any country counts, as before.
  function isWorkingDay(dateStr, country) {
    const d = new Date(dateStr + "T00:00:00");
    const day = d.getDay();
    if (excludeWeekends && weeklyOffDays.includes(day)) return false;
    if (excludeHolidays && isHolidayFor(dateStr, country)) return false;
    return true;
  }

  // Holidays of the selected country (plus those with no country). With
  // "All countries" and several countries it is null: working days differ
  // per country, so no single number is shown.
  const scopeCountries = useMemo(() => {
    if (scope.country && !scope.isOther) return [scope.country];
    const present = [...new Set(allEmployees.map(scope.countryOf).filter(Boolean))];
    return present.length <= 1 ? present : null;
  }, [scope.country, scope.isOther, scope.countryOf, allEmployees]);
  const scopeHolidays = useMemo(() => {
    if (!scopeCountries) return holidays;
    const wanted = new Set(scopeCountries.flatMap((c) => (c === "UK" || c === "GB" ? ["UK", "GB"] : [c])));
    return holidays.filter((h) => {
      const c = String(h.country || "").trim().toUpperCase();
      return !c || wanted.has(c);
    });
  }, [holidays, scopeCountries]);
  const scopeHolidayDates = useMemo(() => new Set(scopeHolidays.map((h) => h.date).filter(Boolean)), [scopeHolidays]);

  // Real working days in the selected period (weekly off days and the
  // country's holidays left out). null = depends on the country.
  const totalBusinessDaysInRange = useMemo(() => {
    if (!scopeCountries) return null;
    const holidaySet = excludeHolidays ? scopeHolidayDates : null;
    if (timeRange === 0) {
      // Span comes from the server, not from the loaded rows. With paged
      // history only one page is in memory, so min/max over what is loaded
      // would shrink the reported range to whichever page happens to be held.
      if (!historyFirstDate) return 0;
      return countBusinessDays(historyFirstDate, historyLastDate || todayStr(), excludeWeekends, holidaySet, weeklyOffDays);
    }
    const { start, end } = getDateRange(timeRange, filterStartDate, monthRange);
    return countBusinessDays(start, end, excludeWeekends, holidaySet, weeklyOffDays);
  }, [scopeCountries, timeRange, filterStartDate, historyFirstDate, historyLastDate, excludeWeekends, excludeHolidays, scopeHolidayDates, weeklyOffDays, monthRange]);

  // Per-employee attendance aggregates. These now come from the server
  // (/attendance/summary/by-employee), which counts in SQL. The previous
  // implementation aggregated the full history fetch in the browser, so every
  // attendance row in range had to be downloaded just to count days per
  // employee. Future-dated rows are already excluded server-side.
  const employeeAttendanceSummary = useMemo(() => {
    // A failed aggregate must not fall back to counting a partial page, which
    // would under-report; show nothing rather than a wrong payroll number.
    if (summaryError) return [];

    const rows = Array.isArray(summaryRows) ? summaryRows : [];
    if (rows.length) {
      return rows.map((row) => ({
        ...row,
        // Every field is a direct, read-only derivation of the rows the server
        // actually aggregated, so the table cannot drift from what was saved.
        totalDays: row.totalDays || 0,
        present: row.present || 0,
        absent: row.absent || 0,
        leave: row.leave || 0,
        unpaidLeaves: row.unpaidLeaves || 0,
        paidLeaves: row.paidLeaves || 0,
        totalHours: row.totalHours || 0,
        avgCheckIn: row.avgCheckIn || "",
        avgCheckOut: row.avgCheckOut || "",
        // payroll_attendance_records has no break_minutes column, so there is
        // no data source for a break average. The server reports 0; the old
        // client code read a field that never existed and also rendered 0.
        avgBreak: row.avgBreak || 0,
      }));
    }

    // If the selected range has no saved attendance at all, fall back to
    // today's in-progress rows so the per-employee view is not simply blank.
    if (Array.isArray(visibleRecords) && visibleRecords.length) {
      const map = new Map();
      visibleRecords.forEach((r) => {
        const key = r.employeeId || r.name || "unknown";
        if (map.has(key)) return;
        const isLeave = r.status === "leave";
        map.set(key, {
          employeeId: r.employeeId,
          name: r.name || r.employee || "Unknown",
          department: r.department || "",
          totalDays: 1,
          present: r.status === "present" ? 1 : 0,
          absent: r.status === "absent" ? 1 : 0,
          leave: isLeave ? 1 : 0,
          // Same convention as the server and as _count_unpaid_leave_days:
          // "unpaid" or missing/legacy null is unpaid, "paid" is paid, and
          // sick/casual count toward Leave Days only.
          unpaidLeaves: isLeave && (r.leaveType == null || r.leaveType === "unpaid") ? 1 : 0,
          paidLeaves: isLeave && r.leaveType === "paid" ? 1 : 0,
          totalHours: Number(r.hours || 0),
          avgCheckIn: r.checkIn || "",
          avgCheckOut: r.checkOut || "",
          avgBreak: 0,
        });
      });
      return [...map.values()];
    }

    return [];
  }, [summaryRows, summaryError, visibleRecords]);

  // Search is applied server-side (see loadSummary), so these rows are already
  // filtered. The name is kept because the stat cards and both XLSX exports
  // read it, and exports need every matching employee, not just this page.
  const filteredSummary = employeeAttendanceSummary;

  // Paging is server-side, so a range or search change has to re-fetch page 0.
  useEffect(() => {
    loadSummary(0, employeeSearch);
  }, [loadSummary, employeeSearch]);

  const paginatedSummary = filteredSummary;
  const hasMoreSummary = summaryHasMore;

  function loadMoreSummary() {
    const next = summaryPage + 1;
    setSummaryPage(next);
    loadSummary(next, employeeSearch);
  }

  function resetSummaryPagination() {
    setSummaryPage(0);
  }

  // By employee id: the table shows a filtered list, so a row position
  // would point at a different employee in `records`.
  function updateRecord(employeeId, field, value) {
    setRecords((prev) => prev.map((r) => (r.employeeId === employeeId ? { ...r, [field]: value } : r)));
  }

  // Permanently wipes UNSAVED draft edits (the local-storage cache used
  // before Save is clicked) for the selected range — but first checks
  // whether any of that range is already saved to the backend. If so, the
  // whole reset is refused with a clear explanation instead of silently
  // skipping or partially clearing — saved attendance is never deleted by
  // this button; that would need its own separate, deliberate action.
  async function handleResetAll() {
    const range = timeRange === 0 ? null : getDateRange(timeRange, filterStartDate, monthRange);

    let existing = [];
    try {
      existing = await getAttendanceRecords(range ? { startDate: range.start, endDate: range.end } : {});
    } catch {
      addToast?.("Could not verify saved records — try again before resetting.", "error");
      return;
    }

    if (Array.isArray(existing) && existing.length > 0) {
      const savedDates = existing.map((r) => r.date).filter(Boolean);
      const periodLabel = monthYearLabelsForDates(savedDates);
      addToast?.(
        `Sorry, ${periodLabel} data is already saved — we can't wipe it out. Only unsaved edits can be reset.`,
        "error"
      );
      return;
    }

    const rangeLabel = timeRange === 0 ? "all unsaved edits" : "unsaved edits for the selected range";
    if (!window.confirm(`Permanently clear ${rangeLabel}? This cannot be undone.`)) return;

    // Scope localStorage clearing: remove only dates within the selected range
    try {
      if (range) {
        const local = getLocalRecords(orgId);
        const filtered = {};
        Object.keys(local).forEach((d) => {
          if (d < range.start || d > range.end) filtered[d] = local[d];
        });
        setLocalRecords(filtered, orgId);
      } else {
        localStorage.removeItem(lsKey(orgId));
      }
    } catch { /* storage unavailable — non-fatal */ }

    // Re-fetch from the backend, so the UI shows exactly what's actually saved
    // (with unsaved edits now gone) instead of blanking state that may still
    // hold real saved data.
    loadHistory(timeRange);
    loadSummary(0, employeeSearch);
    if (!range || (date >= range.start && date <= range.end)) {
      loadRecords();
    }
    addToast?.(`Unsaved edits permanently cleared for ${range ? `${range.start} to ${range.end}` : "all dates"}.`, "success");
  }

  // Saves attendance through the server's overwrite check. Returns the batch
  // result, or null when the user cancelled / an approved run blocks it.
  // promptOnOverwrite=false skips the question (the caller already asked, or the
  // screen is a plain edit of existing days) but still honours the hard block.
  async function saveWithOverwriteGuard(records, { promptOnOverwrite = true, reason = "bulk overwrite", source = "manual" } = {}) {
    const { employeeIds, startDate, endDate, dates } = summariseAttendanceRecords(records);
    let mode = "overwrite";
    if (employeeIds.length && startDate) {
      let summary = null;
      try {
        summary = await checkAttendanceConflicts(employeeIds, startDate, endDate, dates);
      } catch {
        summary = null; // the save itself re-checks on the server
      }
      const decision = summary ? conflictDecision(summary) : "none";
      if (decision === "block" || (decision === "ask" && promptOnOverwrite)) {
        const choice = await new Promise((resolve) => {
          setOverwritePrompt({ summary, startDate, endDate, resolve: (c) => { setOverwritePrompt(null); resolve(c); } });
        });
        if (choice === "cancel") return null;
        mode = choice;
      }
    }
    const result = await saveAttendanceRecordsInBatches(records, { mode, reason, source });
    setRecalcNotice(recalcBanner(result.recalculateRuns));
    // Item 6: scroll to / highlight the rows that were just written (the section above the form).
    setJustSavedIds(savedEmployeeIds(records));
    setRecordedScrollKey((k) => k + 1);
    setTimeout(() => setJustSavedIds([]), 8000);
    setTimeout(() => loadSummary(0, employeeSearch), 300);
    return result;
  }

  const handleSave = async () => {
    setSaving(true);
    try {
      // Only the employees on screen (the selected country): never write
      // default "present" rows for employees the user can't see.
      const payload = visibleRecords.map((r) => ({
        employeeId: r.employeeId,
        name: r.name,
        date: date,
        checkIn: r.checkIn,
        checkOut: r.checkOut,
        checkInPeriod: r.checkInPeriod || "AM",
        checkOutPeriod: r.checkOutPeriod || "PM",
        breakMinutes: Number(r.breakMinutes) || 0,
        hours: String(calculateDecimalHours(r.checkIn, r.checkOut, r.breakMinutes, r.checkInPeriod, r.checkOutPeriod)),
        status: r.status,
        leaveType: r.status === "leave" ? (r.leaveType || null) : null,
        isHalfDay: !!r.isHalfDay,
        rewards: Number(r.rewards) || 0,
        bonus: Number(r.bonus) || 0,
        otherCompensation: Number(r.otherCompensation) || 0,
        notes: r.notes,
      }));
      const result = await saveWithOverwriteGuard(payload, { reason: "records grid overwrite" });
      if (!result) { setSaving(false); return; }
      const savedCount = result.saved;
      const skippedCount = result.skipped;
      const where = scope.label ? ` for ${scope.label}` : "";
      if (skippedCount > 0) {
        addToast?.(`Saved ${savedCount} record(s)${where}. ${skippedCount} skipped.`, "warning");
      } else {
        addToast?.(`Attendance records saved${where}.`, "success");
      }
      await loadHistory(timeRange);
    } catch (err) {
      // Nothing is kept in the browser as a fallback — the edits stay on
      // screen so the user can retry, but they are NOT saved until the server
      // confirms it.
      const partial = err?.savedCount ? ` ${err.savedCount} of ${err.totalCount} were saved before the error.` : "";
      addToast?.(`Attendance was NOT saved: ${describeAttendanceSaveError(err)}${partial}`, "error");
    } finally {
      setSaving(false);
    }
  };

  // Clicking a grid cell changes that employee's status for that day through the SAME conflict / overwrite / audit path as every other save.
  async function handleGridCellEdit(employee, cellDate, status, existing) {
    try {
      const record = cellEditRecord(employee, cellDate, status, existing, standardDayMinutes);
      const result = await saveWithOverwriteGuard([record], { reason: "records grid cell edit" });
      if (!result) return; // cancelled in the dialog
      addToast?.(`${employee.name}: ${cellDate} set to ${status}.`, "success");
      setGridVersion((v) => v + 1);
      await loadHistory(timeRange);
      loadSummary(summaryPage, employeeSearch);
    } catch (err) {
      addToast?.(`Not saved: ${describeAttendanceSaveError(err)}`, "error");
    }
  }

  const recordedIds = useMemo(() => recordedIdSet(summaryRows), [summaryRows]);
  const sortedVisibleRecords = useMemo(() => sortRecordedFirst(visibleRecords, recordedIds), [visibleRecords, recordedIds]);
  const periodLabel = `${formatDisplayDate(periodRange.start)} → ${formatDisplayDate(periodRange.end)}`;
  const bulkTargetIds = resolveBulkTargetIds(bulkMode, bulkSelectedIds, visibleRecords);

  const handleBulkGenerate = async () => {
    if (!bulkStartDate || !bulkEndDate || !bulkClockIn || !bulkClockOut) {
      addToast?.("Please fill in start date, end date, clock in, and clock out.", "error");
      return;
    }
    if (bulkStartDate > bulkEndDate) {
      addToast?.("Start date must be before end date.", "error");
      return;
    }
    if (bulkTargetIds.length === 0) {
      addToast?.(bulkMode === "all" ? "There are no active employees." : "Select at least one employee.", "error");
      return;
    }
    setBulkGenerating(true);
    try {
      const ci24 = to24h(bulkClockIn, bulkClockInPeriod);
      const co24 = to24h(bulkClockOut, bulkClockOutPeriod);
      const breakMins = Number(bulkBreak) || 0;
      const hrs = calculateDecimalHours(bulkClockIn, bulkClockOut, bulkBreak, bulkClockInPeriod, bulkClockOutPeriod);

      // Determine which employees to generate for
      // Only the selected employees, and only Active ones: `visibleRecords`
      // is the active roster, so anyone since set Inactive drops out here.
      const selectedSet = new Set(bulkTargetIds);
      const targetEmployees = visibleRecords.filter((r) => selectedSet.has(Number(r.employeeId)));
      if (targetEmployees.length === 0) {
        addToast?.("None of the selected employees is Active in the selected country — attendance can only be recorded for Active employees.", "error");
        setBulkGenerating(false);
        return;
      }

      // Generate records for each working day
      const toSave = [];
      const start = new Date(bulkStartDate + "T00:00:00");
      const end = new Date(bulkEndDate + "T00:00:00");
      for (let d = new Date(start); d <= end; d.setDate(d.getDate() + 1)) {
        const dateStr = toLocalDateStr(d);
        targetEmployees.forEach((emp) => {
          // Per employee: another country's holiday is a working day here.
          if (!isWorkingDay(dateStr, emp.countryCode)) return;
          toSave.push({
            employeeId: emp.employeeId,
            name: emp.name,
            date: dateStr,
            checkIn: ci24,
            checkOut: co24,
            checkInPeriod: bulkClockInPeriod,
            checkOutPeriod: bulkClockOutPeriod,
            breakMinutes: breakMins,
            hours: String(hrs),
            status: "present",
            rewards: 0,
            bonus: 0,
            otherCompensation: 0,
            notes: "",
          });
        });
      }

      if (toSave.length === 0) {
        addToast?.("No working days found in the selected range.", "info");
        setBulkGenerating(false);
        return;
      }

      // Server only, in batches. The backend upserts on (employee, date), so
      // only the generated rows are sent — re-sending the range's existing
      // rows (as this used to) just inflated the request past the proxy's
      // size limit. Nothing is written to the browser as a fallback: a row
      // only counts as attendance once the server has it.
      try {
        const result = await saveWithOverwriteGuard(toSave);
        if (!result) { setBulkGenerating(false); return; }
        const savedCount = result.saved;
        const skippedCount = result.skipped;
        if (skippedCount > 0) {
          addToast?.(`Created ${savedCount} attendance record(s). ${skippedCount} skipped.`, "warning");
        } else {
          addToast?.(`Created ${savedCount} attendance record(s).`, "success");
        }
      } catch (err) {
        const partial = err?.savedCount ? ` ${err.savedCount} of ${err.totalCount} were saved before the error.` : " Nothing was saved.";
        addToast?.(`Bulk attendance failed: ${describeAttendanceSaveError(err)}${partial}`, "error");
      }
      setBulkPreview([]);
      await loadRecords();
      await loadHistory(timeRange);
      await loadSummary(0, employeeSearch);
    } catch {
      addToast?.("Failed to generate bulk attendance.", "error");
    } finally {
      setBulkGenerating(false);
    }
  };

  const handleBulkPreview = () => {
    if (bulkTargetIds.length === 0) {
      addToast?.(bulkMode === "all" ? "There are no active employees." : "Select at least one employee.", "error");
      return;
    }
    if (!bulkStartDate || !bulkEndDate || !bulkClockIn || !bulkClockOut) {
      addToast?.("Please fill in start date, end date, clock in, and clock out.", "error");
      return;
    }
    if (bulkStartDate > bulkEndDate) {
      addToast?.("Start date must be before end date.", "error");
      return;
    }
    const preview = [];
    const start = new Date(bulkStartDate + "T00:00:00");
    const end = new Date(bulkEndDate + "T00:00:00");
    const ci24 = to24h(bulkClockIn, bulkClockInPeriod);
    const co24 = to24h(bulkClockOut, bulkClockOutPeriod);
    const totalHours = calculateHours(bulkClockIn, bulkClockOut, bulkBreak, bulkClockInPeriod, bulkClockOutPeriod);
    const decimalHours = calculateDecimalHours(bulkClockIn, bulkClockOut, bulkBreak, bulkClockInPeriod, bulkClockOutPeriod);
    // Countries of the employees being generated for: a date is left out only
    // if it is a day off for all of them (generation itself checks each one).
    const targets = visibleRecords.filter((r) => bulkTargetIds.includes(Number(r.employeeId)));
    const countries = [...new Set(targets.map((r) => r.countryCode || ""))];
    if (countries.length === 0) countries.push("");
    let skipped = 0;
    for (let d = new Date(start); d <= end; d.setDate(d.getDate() + 1)) {
      const dateStr = toLocalDateStr(d);
      if (countries.every((c) => !isWorkingDay(dateStr, c))) { skipped++; continue; }
      preview.push({ date: dateStr, clockIn: ci24, clockOut: co24, break: bulkBreak || "0", hours: totalHours, decimalHours });
    }
    setBulkPreview(preview);
    if (skipped > 0) {
      addToast?.(`${skipped} non-working day(s) excluded (weekends/holidays).`, "info");
    }
  };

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

  async function parseAttendanceFile(e) {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadFileName(file.name);
    setUploadParseError("");
    setUploadParsedRows([]);
    setUploadResult(null);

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

    // Every status, so a row for an Inactive employee or one in another
    // country gets a clear reason instead of "not found". The roster gives
    // each employee's effective country (own, else the organisation's).
    let payrollEmpList = [];
    try {
      payrollEmpList = await getEmployeeRoster();
    } catch { payrollEmpList = []; }
    const employeeLookup = payrollEmpList.map((e) => ({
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
          const absentIdx = row.findIndex((c) => c.includes("absent days") || c === "absent");
          const idIdx = row.findIndex((c) => c === "employee id" || c === "emp id" || c === "emp no" || c === "id");
          const deptIdx = row.findIndex((c) => c === "department" || c === "dept");
          const checkInIdx = row.findIndex((c) => c.includes("check in") || c.includes("clock in") || c.includes("in time"));
          const checkOutIdx = row.findIndex((c) => c.includes("check out") || c.includes("clock out") || c.includes("out time"));
          const breakIdx = row.findIndex((c) => c.includes("break"));
          const hoursIdx = row.findIndex((c) => c.includes("total hours") || c.includes("total working hours") || c.includes("worked hours") || c === "hours");
          return {
            grid, headerRowIdx: r, nameIdx, workingIdx, presentIdx, leaveIdx, absentIdx,
            idIdx, deptIdx, checkInIdx, checkOutIdx, breakIdx, hoursIdx,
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
      const { grid, headerRowIdx, nameIdx, workingIdx, presentIdx, leaveIdx, absentIdx,
              idIdx, deptIdx, checkInIdx, checkOutIdx, breakIdx, hoursIdx } = headerInfo;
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
            // Weekly off days from Payroll Policy (Sat/Sun unless changed).
            if (weeklyOffDays.includes(dow)) continue;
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
        const leaveCount = Math.max(0, Number(row[leaveIdx]) || 0);
        const presentCount = Math.max(0, Number(row[presentIdx]) || 0);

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
          templateBreak = breakIdx !== -1 ? (Number(row[breakIdx]) || 60) : 60;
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
          templateBreak = breakIdx !== -1 ? (Number(row[breakIdx]) || 60) : 60;
          templateHours = hoursIdx !== -1 ? String(Number(row[hoursIdx]) || "") : "";
        }

        const empCountry = empId
          ? (records.find((rec) => String(rec.employeeId) === String(empId))?.countryCode
             || employeeLookup.find((e) => String(e.id) === String(empId))?.country)
          : null;
        const workingDates = workingDatesFor(empCountry);
        let cursor = 0;
        const assign = (count, status) => {
          for (let i = 0; i < count && cursor < workingDates.length; i++, cursor++) {
            const record = {
              employeeId: empId,
              name: empName,
              department: dept,
              date: workingDates[cursor],
              checkIn: templateCheckIn,
              checkOut: templateCheckOut,
              status,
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
            if (!record.name && !record.employeeId) errors.push("Employee name or ID is required");
            if (!record.date) errors.push("Date is required");
            if (empIdFromSheet && empId && matchedEmpName) {
              const idFromSheet = employeeLookup.find((e) => e.id === empId);
              if (idFromSheet && idFromSheet.name !== matchedEmpName) {
                const idName = idFromSheet.name;
                const uploadedWords = matchedEmpName.split(/\s+/);
                const expectedWords = idName.split(/\s+/);
                const nameMismatch = !uploadedWords.some((w) => w.length >= 3 && expectedWords.includes(w));
                if (nameMismatch) errors.push(`ID ${empId} belongs to "${idName}" but name on sheet is "${empName}"`);
              }
            }
            results.push({ record, errors, rowNum: r + 1, matchedExisting: existingEmpIds.has(String(empId)) || (empIdCodeFinal && existingEmpIds.has(empIdCodeFinal)) });
          }
        };
        assign(absentCount, "absent");
        assign(leaveCount, "leave");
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
          if (!record.name && !record.employeeId) errors.push("Employee name or ID is required");
          if (!record.date) errors.push("Date is required");
          if (!KNOWN_ATT_STATUS_VALUES.has(rawVal)) {
            errors.push(`Day ${dayNum}: "${String(rawRow[dh]).trim()}" is not a status. Use present, absent, leave, half day or off`);
          }
          if (record.employeeId && record.name && matchedEmpName) {
            const uploadedName = record.name.toLowerCase().trim();
            if (!uploadedName.includes(matchedEmpName) && !matchedEmpName.includes(uploadedName)) {
              const uploadedWords = uploadedName.split(/\s+/);
              const expectedWords = matchedEmpName.split(/\s+/);
              const nameMismatch = !uploadedWords.some((w) => w.length >= 3 && expectedWords.includes(w));
              if (nameMismatch) errors.push(`Name mismatch: code ${empIdCode || record.employeeId} belongs to "${matchedEmpName}", not "${record.name}"`);
            }
          }
          results.push({ record, errors, rowNum: idx + 2, matchedExisting: existingEmpIds.has(String(record.employeeId)) || (empIdCode && existingEmpIds.has(empIdCode)) });
        });
      });
      return results;
    }

    const reader = new FileReader();
    reader.onload = (evt) => {
      try {
        const data = new Uint8Array(evt.target.result);
        const workbook = XLSX.read(data, { type: "array", cellDates: true });
        if (workbook.SheetNames.length === 0) throw new Error("No sheets found in the file.");

        let allParsed = [];

        workbook.SheetNames.forEach((sName) => {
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
                breakMinutes: mapped.breakMinutes !== "" && mapped.breakMinutes != null ? Number(mapped.breakMinutes) || 60 : 60,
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
              if (!record.name && !record.employeeId) errors.push("Employee name or ID is required");
              if (!record.date) errors.push("Date is required");
              if (record.employeeId && record.name && matchedEmpName) {
                const uploadedName = record.name.toLowerCase().trim();
                if (matchedEmpName && uploadedName && !uploadedName.includes(matchedEmpName) && !matchedEmpName.includes(uploadedName)) {
                  const uploadedWords = uploadedName.split(/\s+/);
                  const expectedWords = matchedEmpName.split(/\s+/);
                  const nameMismatch = !uploadedWords.some((w) => w.length >= 3 && expectedWords.includes(w));
                  if (nameMismatch) errors.push(`Name mismatch: code ${record.employeeCode || record.employeeId} belongs to "${matchedEmpName}", not "${record.name}"`);
                }
              }
              const empDateKey = `${record.employeeId || record.name}|${record.date}`;
              if (record.employeeId && record.date && seenEmpDatePairs.has(empDateKey)) {
                errors.push("Duplicate entry for this employee on this date");
              }
              if (record.employeeId && record.date) seenEmpDatePairs.add(empDateKey);
              allParsed.push({ record, errors, rowNum: idx + 2, matchedExisting: existingEmpIds.has(String(record.employeeId)) || (record.employeeCode && existingEmpIds.has(record.employeeCode)) });
            });
          }
        });

        if (allParsed.length === 0) {
          setUploadParseError("No data rows found. Make sure the first row has headers and there's at least one data row below it.");
          return;
        }
        // Attendance is only recorded for Active employees, and only for the
        // country selected at the top of the page — flag the rest here, before
        // saving, instead of letting the server skip them silently.
        const lookupById = new Map(employeeLookup.map((e) => [String(e.id), e]));
        allParsed.forEach((row) => {
          const emp = row.record.employeeId ? lookupById.get(String(row.record.employeeId)) : null;
          if (!emp) return;
          const who = emp.displayName || row.record.name || `Employee ${emp.code || emp.id}`;
          if (emp.employeeStatus && emp.employeeStatus !== "Active") {
            row.errors.push(`${who} is ${emp.employeeStatus} — attendance is only recorded for Active employees`);
          }
          if (scope.country && !scope.matches(emp)) {
            row.errors.push(`${who} is in ${emp.countryCode || "another country"}, not ${scope.label} — choose "All countries" at the top to upload them`);
          }
        });
        setUploadParsedRows(allParsed);
      } catch (err) {
        setUploadParseError(err.message || "Could not read this file. Please ensure it's a valid .xlsx file.");
      }
    };
    reader.onerror = () => setUploadParseError("Failed to read the file. Please try again.");
    reader.readAsArrayBuffer(file);
  }

  function handleUploadDragOver(e) { e.preventDefault(); e.stopPropagation(); }
  function handleUploadDrop(e) {
    e.preventDefault(); e.stopPropagation();
    const file = e.dataTransfer?.files?.[0];
    if (file && uploadFileInputRef.current) {
      const dt = new DataTransfer();
      dt.items.add(file);
      uploadFileInputRef.current.files = dt.files;
      parseAttendanceFile({ target: { files: [file] } });
    }
  }

  async function handleUploadSave() {
    const validRows = uploadParsedRows.filter((r) => r.errors.length === 0).map((r) => r.record);
    if (validRows.length === 0) {
      addToast?.("No valid rows to save.", "error");
      return;
    }

    await performUploadSave(validRows);
  }

  async function performUploadSave(validRows) {
    setUploadSaving(true);
    try {
      let backendResult;
      try {
        const merged = new Map();
        for (const rec of validRows) {
          merged.set(recordKey(rec), rec);
        }
        backendResult = await saveWithOverwriteGuard([...merged.values()], { reason: "upload sheet overwrite", source: "csv_import" });
        if (!backendResult) return;
      } catch (err) {
        // Report the failure as a failure — the old fallback claimed
        // "Imported N record(s)" even when the server had saved none.
        const partial = err?.savedCount ? ` ${err.savedCount} of ${err.totalCount} were saved before the error.` : " Nothing was saved.";
        addToast?.(`Upload failed: ${describeAttendanceSaveError(err)}${partial}`, "error");
        if (err?.savedCount) {
          await loadHistory(timeRange);
          await loadSummary(0, employeeSearch);
        }
        return;
      }

      const savedCount = backendResult.saved;
      const skippedCount = backendResult.skipped;
      const skippedDetails = backendResult.skippedDetails;

      if (skippedCount > 0) {
        const reasons = skippedDetails.slice(0, 5).map((s) => {
          const label = s.rowName || s.rowId || "Unknown";
          return `${label}: ${s.reason}`;
        }).join("; ");
        const suffix = skippedCount > 5 ? ` …and ${skippedCount - 5} more` : "";
        addToast?.(
          `Imported ${savedCount} record(s). Skipped ${skippedCount}: ${reasons}${suffix}`,
          savedCount > 0 ? "warning" : "error"
        );
      } else {
        addToast?.(`Imported ${savedCount} attendance record(s) from sheet.`, "success");
      }

      setUploadResult({ savedCount, skippedCount, skippedDetails });

      // Merge the bulk-save API's own returned records directly into state
      // instead of an unconditional refetch — mirrors the pattern already
      // used by EmployeeBulkImportModal/EmployeeListPage. The endpoint
      // already returns everything needed (id, status, hours, etc.) for
      // every saved row, so a second round trip to re-fetch the same data
      // back from the server is pure waste, especially on large sheets.
      const savedRecords = backendResult?.records || [];
      if (savedRecords.length) {
        const savedByKey = new Map(savedRecords.map((r) => [recordKey(r), r]));
        setRecords((prev) => {
          const existingKeys = new Set(prev.map(recordKey));
          const merged = prev.map((r) => {
            const saved = savedByKey.get(recordKey(r));
            return saved
              ? { ...r, ...saved, breakMinutes: r.breakMinutes ?? 60, checkInPeriod: r.checkInPeriod || "AM", checkOutPeriod: r.checkOutPeriod || "PM" }
              : r;
          });
          savedRecords
            .filter((r) => r.date === date && !existingKeys.has(recordKey(r)))
            .forEach((r) => merged.push({ ...r, breakMinutes: 60, checkInPeriod: "AM", checkOutPeriod: "PM" }));
          return merged;
        });

        // Re-fetch history and the summary aggregates after a save. The old
        // 60s "ALL" full-dataset cache is gone, so there is nothing to patch in
        // place; the server now owns both the rows and the per-employee totals,
        // and a stale local patch could drift from them.
        await loadHistory(timeRange);
        await loadSummary(0, employeeSearch);
      } else {
        await loadRecords();
        await loadHistory(timeRange);
      }
    } catch {
      addToast?.("Failed to save uploaded attendance.", "error");
    } finally {
      setUploadSaving(false);
    }
  }

  function handleUploadReset() {
    setUploadFileName("");
    setUploadParsedRows([]);
    setUploadParseError("");
    setUploadResult(null);
    if (uploadFileInputRef.current) uploadFileInputRef.current.value = "";
  }

  async function downloadAttendanceTemplate(hasClockData) {
    if (uploadMode !== "day" && hasClockData === undefined) {
      setShowClockChoice(true);
      return;
    }
    setShowClockChoice(false);

    // Active employees only — the upload skips inactive ones anyway.
    // (getEmployees was used here without being imported from 2026-08-17
    // until 2026-10-06; the ReferenceError was swallowed by this catch and
    // surfaced as "No employees found", so the template never downloaded.)
    let templateEmployees = [];
    try {
      const list = await getEmployeeRoster({ status: "Active" });
      templateEmployees = (Array.isArray(list) ? list : []).filter(scope.matches).map((e) => ({
        name: e.name || `Employee ${e.employeeCode || e.employeeId}`,
        id: e.employeeId,
        code: e.employeeCode || "",
        dept: e.department || "",
      }));
    } catch (err) {
      addToast?.(`Couldn't build the template: ${err?.message || "the employee list failed to load"}.`, "error");
      return;
    }
    if (templateEmployees.length === 0) {
      addToast?.(`No active employees${scope.label ? ` in ${scope.label}` : ""} found (or the employee list couldn't be loaded). Add active employees before downloading the template.`, "error");
      return;
    }

    const wb = XLSX.utils.book_new();

    if (uploadMode === "day") {
      const headers = [
        "Employee Name", "Employee ID", "Department", "Date (YYYY-MM-DD)",
        "Check In", "Check Out", "Status", "Leave Type", "Break (min)",
        "Total Hours", "Rewards", "Bonus", "Other Compensation", "Notes",
      ];
      const today = new Date();
      const dateStr = toLocalDateStr(today);
      const rows = templateEmployees.map((emp) => ({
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
      }));
      const ws = XLSX.utils.json_to_sheet(rows, { header: headers });
      ws["!cols"] = headers.map((h) => ({ wch: Math.max(h.length, 18) }));
      XLSX.utils.book_append_sheet(wb, ws, "Attendance");
      XLSX.writeFile(wb, `attendance_upload_template${countrySuffix}.xlsx`);
      return;
    }

    const monthNames = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
    const monthNamesFull = ["January","February","March","April","May","June","July","August","September","October","November","December"];
    const months = uploadMode === "month" ? [uploadMonth] : [0,1,2,3,4,5,6,7,8,9,10,11];

    months.forEach((month) => {
      const daysInMonth = new Date(uploadYear, month + 1, 0).getDate();
      const periodLabel = `01 ${monthNames[month]} ${uploadYear} \u2013 ${daysInMonth} ${monthNames[month]} ${uploadYear}`;

      if (hasClockData) {
        const headers = [
          "Employee Name", "Employee ID", "Department", "Date",
          "Check In", "Check Out", "Break (min)", "Total Hours",
          "Status", "Leave Type", "Rewards", "Bonus", "Other Compensation", "Notes",
        ];
        const dateList = [];
        for (let day = 1; day <= daysInMonth; day++) {
          dateList.push(toLocalDateStr(new Date(uploadYear, month, day)));
        }
        const rows = [];
        for (const emp of templateEmployees) {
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
          blankRow(`Total Employees: ${templateEmployees.length} | Report Period: ${periodLabel}`),
          blankRow(),
          headers,
          ...templateEmployees.map((emp) => {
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
    const fileName = uploadMode === "month"
      ? `attendance_template_${monthNames[uploadMonth].toLowerCase()}_${uploadYear}${clockTag}${countrySuffix}.xlsx`
      : `attendance_template_${uploadYear}${clockTag}${countrySuffix}.xlsx`;
    XLSX.writeFile(wb, fileName);
  }

  // Exports must contain EVERY matching employee, not just the page the table
  // happens to be showing, so they walk the server pages explicitly rather than
  // reusing filteredSummary.
  async function fetchAllSummaryRows() {
    const days = timeRange;
    const range = days === 0 ? null : getDateRange(days, filterStartDate, monthRange);
    const search = employeeSearch?.trim() || undefined;
    const out = [];
    const pageSize = 200;
    for (let offset = 0; ; offset += pageSize) {
      const res = await getAttendanceSummaryByEmployee({
        startDate: range?.start, endDate: range?.end,
        country: countryParam, search, limit: pageSize, offset,
      });
      if (res.error) break;
      out.push(...res.items);
      if (!res.hasMore) break;
      if (res.items.length === 0) break;
    }
    return out;
  }

  async function exportAttendance() {
    const wb = XLSX.utils.book_new();
    const now = new Date();
    const dateStamp = toLocalDateStr(now);

    if (activeTab === "overview") {
      const rows = visibleRecords.map((r) => ({
        "Employee ID": r.employeeId || "",
        "Employee Name": r.name || "",
        "Department": r.department || "",
        "Date": date,
        "Status": r.status || "",
        "Leave Type": r.leaveType || "",
        "Check In": r.checkIn ? `${r.checkIn} ${r.checkInPeriod || ""}`.trim() : "",
        "Check Out": r.checkOut ? `${r.checkOut} ${r.checkOutPeriod || ""}`.trim() : "",
        "Break (min)": r.breakMinutes || 0,
        "Hours": calculateHours(r.checkIn, r.checkOut, r.breakMinutes, r.checkInPeriod, r.checkOutPeriod) || "",
      }));
      const headers = Object.keys(rows[0] || {});
      const ws = XLSX.utils.json_to_sheet(rows.length ? rows : [{ "Employee ID": "" }], { header: headers });
      ws["!cols"] = headers.map((h) => ({ wch: Math.max(h.length, 16) }));
      XLSX.utils.book_append_sheet(wb, ws, safeSheetName(`Daily ${date}`));
      XLSX.writeFile(wb, `attendance_daily_${date}${countrySuffix}.xlsx`);
      addToast?.(`Exported daily attendance for ${date}`, "success");
      return;
    }

    if (activeTab === "records") {
      const rangeLabel = timeRange === 0 ? "all" : `${timeRange}d`;
      const { start, end } = timeRange > 0 ? getDateRange(timeRange, filterStartDate, monthRange) : { start: "all", end: "all" };
      const allRows = await fetchAllSummaryRows();
      const rows = allRows.map((emp) => ({
        "Employee ID": emp.employeeId || "",
        "Employee Name": emp.name || "",
        "Department": emp.department || "",
        "Period Start": start,
        "Period End": end,
        "Days Recorded": emp.totalDays || 0,
        "Present Days": emp.present,
        "Paid Leave": Number(emp.paidLeaves) || 0,
        "Unpaid Leave": Number(emp.unpaidLeaves) || 0,
        "Leave": emp.leave,
        "Absent": emp.absent,
      }));
      const headers = Object.keys(rows[0] || {});
      const ws = XLSX.utils.json_to_sheet(rows.length ? rows : [{ "Employee ID": "" }], { header: headers });
      ws["!cols"] = headers.map((h) => ({ wch: Math.max(h.length, 16) }));
      XLSX.utils.book_append_sheet(wb, ws, safeSheetName(`Records ${start} to ${end}`));
      XLSX.writeFile(wb, `attendance_records_${rangeLabel}${countrySuffix}_${dateStamp}.xlsx`);
      addToast?.(`Exported attendance records (${start} → ${end})`, "success");
      return;
    }

    if (activeTab === "summary") {
      const summaryRows = [
        ...(scope.label ? [{ Metric: "Country", Value: scope.label }] : []),
        { Metric: "Total Employees", Value: visibleEmployeeCount },
        { Metric: "Active Employees", Value: visibleRecords.length },
        { Metric: "Present Days", Value: rangePresent },
        { Metric: "Absent Days", Value: rangeAbsent },
        { Metric: "Leave Days", Value: rangeOnLeave },
        { Metric: "Days Recorded", Value: daysRecorded },
        { Metric: "Working Days in Period", Value: totalBusinessDaysInRange ?? "Varies by country" },
      ];
      const wsSummary = XLSX.utils.json_to_sheet(summaryRows);
      wsSummary["!cols"] = [{ wch: 28 }, { wch: 14 }];
      XLSX.utils.book_append_sheet(wb, wsSummary, "Summary");

      const detailRows = (await fetchAllSummaryRows()).map((emp) => ({
        "Employee ID": emp.employeeId || "",
        "Employee Name": emp.name || "",
        "Department": emp.department || "",
        "Days Recorded": emp.totalDays || 0,
        "Present Days": emp.present || 0,
        "Absent Days": emp.absent || 0,
        "Leave Days": emp.leave || 0,
        "Total Hours": emp.totalHours || 0,
      }));
      const detailHeaders = Object.keys(detailRows[0] || {});
      const wsDetail = XLSX.utils.json_to_sheet(detailRows.length ? detailRows : [{ "Employee ID": "" }], { header: detailHeaders });
      wsDetail["!cols"] = detailHeaders.map((h) => ({ wch: Math.max(h.length, 16) }));
      XLSX.utils.book_append_sheet(wb, wsDetail, "Detail");
      XLSX.writeFile(wb, `attendance_summary${countrySuffix}_${dateStamp}.xlsx`);
      addToast?.("Exported attendance summary", "success");
      return;
    }

    addToast?.("No data to export for this tab", "error");
  }

  const present = visibleRecords.filter((r) => r.status === "present").length;
  const absent = visibleRecords.filter((r) => r.status === "absent").length;
  const onLeave = visibleRecords.filter((r) => r.status === "leave").length;

  // Range-based summary metrics. These are org-wide sums computed by the server
  // across EVERY employee, not sums over the loaded page — the table is paged,
  // so summing filteredSummary would under-report as soon as a second page
  // exists.
  // Recorded attendance days (every status) — not calendar working days,
  // which is totalBusinessDaysInRange.
  const daysRecorded = summaryTotals.totalDays || 0;
  const rangePresent = summaryTotals.present || 0;
  const rangeAbsent = summaryTotals.absent || 0;
  const rangeOnLeave = summaryTotals.leave || 0;

  return (
    <div className="bg-background min-h-screen p-6 lg:p-8 space-y-6">
      <OverwriteDialog state={overwritePrompt} />
      {recalcNotice && (
        <div role="status" className="rounded-[12px] bg-warning/10 border border-warning/30 px-4 py-3 text-[13px] text-foreground flex items-center justify-between gap-3">
          <span>{recalcNotice}</span>
          <button onClick={() => setRecalcNotice("")} className="text-[12px] font-semibold text-primary">Dismiss</button>
        </div>
      )}
      <div className="flex items-center justify-between flex-wrap gap-4">
        <div className="flex items-center gap-3">
          <div className="h-10 w-10 rounded-[12px] bg-primary flex items-center justify-center shadow-[0_2px_8px_rgba(25,197,138,0.3)]">
            <CalendarCheck size={20} className="text-white" />
          </div>
          <div>
            <h1 className="text-[28px] font-extrabold tracking-tight text-foreground">Attendance & Compensation</h1>
            <p className="text-[13px] font-medium text-foreground-muted">Track attendance, rewards, and bonuses for payroll</p>
          </div>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <div className="flex items-center gap-2">
            <span className="rounded-[12px] border border-border bg-background px-3.5 py-2.5 text-[13px] font-semibold text-foreground" data-testid="overview-date-label">{formatDisplayDate(date)}</span>
            {isFutureDate(date) && (
              <span className="text-[10px] font-bold uppercase tracking-widest text-warning bg-warning/10 rounded-full px-3 py-1">
                Scheduled — upcoming day
              </span>
            )}
          </div>
          <div className="flex items-center gap-1 bg-surface border border-border rounded-[12px] p-1">
            <button
              type="button"
              onClick={() => setDate(todayStr())}
              className="px-3 py-1.5 rounded-[10px] text-[13px] font-semibold text-foreground-muted hover:bg-background dark:hover:bg-surface-muted hover:text-foreground transition-all"
            >Today</button>
            <button
              type="button"
              onClick={() => {
                const d = new Date(); d.setDate(d.getDate() + 1);
                setDate(toLocalDateStr(d));
              }}
              className="px-3 py-1.5 rounded-[10px] text-[13px] font-semibold text-foreground-muted hover:bg-background dark:hover:bg-surface-muted hover:text-foreground transition-all"
            >+ Tomorrow</button>
            <button
              type="button"
              onClick={() => {
                const d = new Date(); d.setDate(d.getDate() + 7);
                setDate(toLocalDateStr(d));
              }}
              className="px-3 py-1.5 rounded-[10px] text-[13px] font-semibold text-foreground-muted hover:bg-background dark:hover:bg-surface-muted hover:text-foreground transition-all"
            >+ Next Week</button>
          </div>
          <CountryScopeSelect scope={scope} testId="attendance-country-filter" className="sm:w-56" />
          <button
            onClick={exportAttendance}
            className="flex items-center gap-2 bg-surface border border-border rounded-[12px] px-4 py-2.5 text-[13px] font-bold text-foreground-muted transition-all duration-200 hover:border-primary hover:text-primary hover:shadow-[0_2px_8px_rgba(25,197,138,0.15)] hover:-translate-y-[1px]"
          >
            <Download size={15} />
            Export
          </button>
          <button
            onClick={handleSave}
            disabled={saving || !sourceFlags.manual}
            title={sourceFlags.manual ? undefined : MANUAL_OFF_NOTE}
            data-testid="overview-save"
            className="flex items-center gap-2 bg-primary rounded-[12px] px-5 py-2.5 text-[13px] font-bold text-white transition-all duration-200 hover:bg-primary-hover shadow-[0_2px_8px_rgba(25,197,138,0.3)] hover:shadow-[0_4px_14px_rgba(25,197,138,0.4)] hover:-translate-y-[1px] disabled:opacity-50"
          >
            <Save size={15} />
            {saving ? "Saving..." : "Save Records"}
          </button>
        </div>
      </div>
      <p className="text-[11px] font-medium text-foreground-muted -mt-3">
        Tip: pick a future date above (or use the shortcuts) to pre-schedule attendance for upcoming days — it saves the same way, and won&apos;t count toward &quot;Working Days&quot; until that day actually arrives.
      </p>

      {localOnly && localOnly.records.length > 0 && (
        <div className="rounded-[14px] border border-warning/30 bg-warning/10 px-4 py-3 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-[13px] text-foreground">
            <strong>{localOnly.records.length} attendance record(s)</strong> ({localOnly.firstDate} to {localOnly.lastDate}) were saved only in this browser and never reached the server. Payroll can{"'"}t see them until they are synced.
          </p>
          <div className="flex gap-2 flex-shrink-0">
            <button
              type="button"
              onClick={handleSyncLocalOnly}
              disabled={localOnlySyncing}
              className="rounded-[12px] bg-primary px-4 py-2 text-[13px] font-bold text-white transition-all hover:bg-primary-hover disabled:opacity-50"
            >
              {localOnlySyncing ? "Syncing…" : "Sync to server"}
            </button>
            <button
              type="button"
              onClick={handleDiscardLocalOnly}
              disabled={localOnlySyncing}
              className="rounded-[12px] border border-border bg-surface px-4 py-2 text-[13px] font-semibold text-foreground-muted transition-all hover:border-error hover:text-error disabled:opacity-50"
            >
              Discard
            </button>
          </div>
        </div>
      )}

      {scope.country && (
        <p className="text-[12px] font-semibold text-foreground-muted -mt-2" data-testid="attendance-country-note">
          Showing {scope.label} · {visibleEmployeeCount} employee{visibleEmployeeCount === 1 ? "" : "s"} ({visibleRecords.length} Active). Every tab, save and export uses this country.
        </p>
      )}

      {noAttendanceSource(sourceFlags) && (
        <div role="alert" data-testid="no-attendance-source-banner" className="rounded-[14px] border border-warning/30 bg-warning/10 px-4 py-3 text-[13px] font-semibold text-foreground">
          {NO_SOURCE_BANNER}
        </div>
      )}
      {!sourceFlags.manual && sourceFlags.csvImport && (
        <p className="text-[12px] font-medium text-foreground-muted" data-testid="manual-off-note">{MANUAL_OFF_NOTE} Use Upload Sheet, or turn Manual Attendance back on.</p>
      )}

      <div className="bg-surface-muted rounded-[14px] p-1 w-fit flex flex-wrap">
        {visibleAttendanceTabs(tabs, sourceFlags).map((t) => (
          <button
            key={t.id}
            onClick={() => setActiveTab(t.id)}
            className={`flex items-center gap-1.5 px-4 py-2 rounded-[12px] text-[13px] font-medium transition-all duration-200 ${
              activeTab === t.id ? "bg-surface text-primary shadow-[0_1px_3px_rgba(0,0,0,0.08)]" : "text-foreground-muted hover:text-foreground-muted"
            }`}
          >
            <t.icon size={15} />
            {t.label}
          </button>
        ))}
      </div>

      {activeTab === "overview" && (
        <div className="space-y-6">
          <PeriodSelector mode="day" showChips={false} showSummary={false} testId="overview-day-picker" range={{ start: date, end: date }}
            onChange={(r) => setDate(r.start)} coverage={coverage} totalEmployees={summaryTotal} />
          <div className="bg-primary/5 border border-primary/15 rounded-[14px] px-4 py-3 text-[13px] text-foreground-muted">
            Only <strong>Active</strong> employees are shown. Inactive employees are excluded from attendance tracking.
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
            <div className="bg-surface border border-border rounded-[18px] p-5 flex items-center gap-3 shadow-[0_1px_3px_rgba(0,0,0,0.04)] transition-all duration-200 hover:shadow-[0_8px_24px_rgba(0,0,0,0.06)] hover:-translate-y-[1px]">
              <div className="p-2.5 rounded-[12px] bg-category-teal/10">
                <Users className="w-5 h-5 text-category-teal" />
              </div>
              <div>
                <p className="text-[22px] font-bold text-foreground">{visibleRecords.length}</p>
                <p className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">Active Employees</p>
              </div>
            </div>
            <div className="bg-surface border border-border rounded-[18px] p-5 flex items-center gap-3 shadow-[0_1px_3px_rgba(0,0,0,0.04)] transition-all duration-200 hover:shadow-[0_8px_24px_rgba(0,0,0,0.06)] hover:-translate-y-[1px]">
              <div className="p-2.5 rounded-[12px] bg-primary/10">
                <CalendarCheck className="w-5 h-5 text-primary" />
              </div>
              <div>
                <p className="text-[22px] font-bold text-foreground">{present}</p>
                <p className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">Present</p>
              </div>
            </div>
            <div className="bg-surface border border-border rounded-[18px] p-5 flex items-center gap-3 shadow-[0_1px_3px_rgba(0,0,0,0.04)] transition-all duration-200 hover:shadow-[0_8px_24px_rgba(0,0,0,0.06)] hover:-translate-y-[1px]">
              <div className="p-2.5 rounded-[12px] bg-error/10">
                <Clock className="w-5 h-5 text-error" />
              </div>
              <div>
                <p className="text-[22px] font-bold text-foreground">{absent}</p>
                <p className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">Absent</p>
              </div>
            </div>
            <div className="bg-surface border border-border rounded-[18px] p-5 flex items-center gap-3 shadow-[0_1px_3px_rgba(0,0,0,0.04)] transition-all duration-200 hover:shadow-[0_8px_24px_rgba(0,0,0,0.06)] hover:-translate-y-[1px]">
              <div className="p-2.5 rounded-[12px] bg-info/10">
                <CalendarDays className="w-5 h-5 text-info" />
              </div>
              <div>
                <p className="text-[22px] font-bold text-foreground">{onLeave}</p>
                <p className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">On Leave</p>
              </div>
            </div>
          </div>

          <RecordedAttendanceSection rows={summaryRows} periodLabel={periodLabel} loading={summaryLoading} highlightIds={justSavedIds} scrollKey={recordedScrollKey}
            onShowAll={() => setActiveTab("records")} />

          <div className="bg-surface border border-border rounded-[18px] p-6 shadow-[0_1px_3px_rgba(0,0,0,0.04)]">
            <h3 className="text-[15px] font-bold text-foreground mb-4">
              Attendance for {formatDisplayDate(date)}
            </h3>
            {loading ? (
              <div className="text-center py-8 text-foreground-muted text-[13px]">Loading employees...</div>
            ) : visibleRecords.length === 0 ? (
              <div className="text-center py-8">
                <CalendarCheck size={32} className="mx-auto mb-2 opacity-40" />
                {scope.country && records.length > 0
                  ? `No Active employees in ${scope.label} yet. Choose another country, or add employees there in the Employees section.`
                  : "No employees found. Add employees in the Employees section first."}
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-border">
                      <th className="px-4 py-3 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Employee</th>
                      <th className="px-4 py-3 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Department</th>
                      <th className="px-4 py-3 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Status</th>
                      <th className="px-4 py-3 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Leave Type</th>
                      <th className="px-4 py-3 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Check In</th>
                      <th className="px-4 py-3 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Check Out</th>
                      <th className="px-4 py-3 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Break (min)</th>
                      <th className="px-4 py-3 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Hours</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {sortedVisibleRecords.map((r, i) => (
                      <tr key={r.employeeId || i} className="hover:bg-background dark:hover:bg-surface-muted transition-colors">
                        <td className="px-4 py-3 font-medium text-foreground">
                          <div className="flex items-center gap-2.5">
                            <div className="h-8 w-8 rounded-full bg-primary/10 flex items-center justify-center text-[11px] font-bold text-primary">
                              {(r.name || "?").charAt(0).toUpperCase()}
                            </div>
                            {r.name}
                          </div>
                        </td>
                        <td className="px-4 py-3 text-foreground-muted">{r.department || "-"}</td>
                        <td className="px-4 py-3">
                          <div className="flex items-center gap-2">
                            <select
                              value={r.status}
                              onChange={(e) => updateRecord(r.employeeId, "status", e.target.value)}
                              className={`rounded-[10px] border px-2.5 py-1 text-[11px] font-bold focus:outline-none transition-all duration-200 ${
                                r.status === "present" ? "bg-primary/10 border-primary/20 text-primary"
                                : r.status === "absent" ? "bg-error/10 border-error/20 text-error"
                                : "bg-info/10 border-info/20 text-info"
                              }`}
                            >
                              {STATUS_OPTIONS.map((s) => (
                                <option key={s} value={s}>{s}</option>
                              ))}
                            </select>
                            {r.isHalfDay && (
                              <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[9px] font-bold border bg-warning/10 border-warning/20 text-warning">
                                Half-Day
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="px-4 py-3">
                          {r.status === "leave" ? (
                            <select
                              value={r.leaveType || "paid"}
                              onChange={(e) => updateRecord(r.employeeId, "leaveType", e.target.value)}
                              className={`rounded-[10px] border px-2.5 py-1 text-[11px] font-bold focus:outline-none transition-all duration-200 ${
                                r.leaveType === "unpaid" ? "bg-foreground-muted/10 border-border text-foreground-muted"
                                : r.leaveType === "sick" ? "bg-error/10 border-error/20 text-error"
                                : r.leaveType === "compOff" ? "bg-category-teal/10 border-category-teal/20 text-category-teal"
                                : "bg-info/10 border-info/20 text-info"
                              }`}
                            >
                              <option value="paid">Paid</option>
                              <option value="unpaid">Unpaid</option>
                              <option value="sick">Sick</option>
                              <option value="compOff">Comp-Off</option>
                            </select>
                          ) : (
                            <span className="text-[12px] text-foreground-muted">—</span>
                          )}
                        </td>
                        <td className="px-4 py-3">
                          <div className="flex gap-1">
                            <input
                              type="time"
                              value={r.checkIn}
                              onChange={(e) => updateRecord(r.employeeId, "checkIn", e.target.value)}
                              className="w-20 rounded-[10px] border border-border bg-background px-2 py-1 text-[12px] text-foreground focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/20 transition-all duration-200"
                            />
                            <select
                              value={r.checkInPeriod}
                              onChange={(e) => updateRecord(r.employeeId, "checkInPeriod", e.target.value)}
                              className="w-14 rounded-[10px] border border-border bg-background px-1 py-1 text-[12px] font-semibold text-foreground-muted focus:outline-none focus:border-primary transition-all duration-200"
                            >
                              <option value="AM">AM</option>
                              <option value="PM">PM</option>
                            </select>
                          </div>
                        </td>
                        <td className="px-4 py-3">
                          <div className="flex gap-1">
                            <input
                              type="time"
                              value={r.checkOut}
                              onChange={(e) => updateRecord(r.employeeId, "checkOut", e.target.value)}
                              className="w-20 rounded-[10px] border border-border bg-background px-2 py-1 text-[12px] text-foreground focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/20 transition-all duration-200"
                            />
                            <select
                              value={r.checkOutPeriod}
                              onChange={(e) => updateRecord(r.employeeId, "checkOutPeriod", e.target.value)}
                              className="w-14 rounded-[10px] border border-border bg-background px-1 py-1 text-[12px] font-semibold text-foreground-muted focus:outline-none focus:border-primary transition-all duration-200"
                            >
                              <option value="AM">AM</option>
                              <option value="PM">PM</option>
                            </select>
                          </div>
                        </td>
                        <td className="px-4 py-3">
                          <input
                            type="number"
                            min="0"
                            placeholder="0"
                            value={r.breakMinutes}
                            onChange={(e) => updateRecord(r.employeeId, "breakMinutes", e.target.value)}
                            className="w-16 rounded-[10px] border border-border bg-background px-2 py-1 text-[12px] text-foreground focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/20 transition-all duration-200"
                          />
                        </td>
                        <td className="px-4 py-3">
                          <span className="text-[13px] font-bold text-foreground">
                            {calculateHours(r.checkIn, r.checkOut, r.breakMinutes, r.checkInPeriod, r.checkOutPeriod) || "-"}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {activeTab === "bulk" && sourceFlags.manual && (
        <div className="space-y-4">
          <RecordedAttendanceSection rows={summaryRows} periodLabel={periodLabel} loading={summaryLoading} highlightIds={justSavedIds} scrollKey={recordedScrollKey}
            onShowAll={() => setActiveTab("records")} />

          <div className="bg-warning/5 border border-warning/15 rounded-[14px] px-4 py-3 text-[13px] text-foreground-muted">
            Please make sure to add attendance details only for <strong>Active Employees</strong>. Inactive employees are excluded from the list.
          </div>
          <div className="bg-surface border border-border rounded-[18px] p-6 shadow-[0_1px_3px_rgba(0,0,0,0.04)]">
            <h3 className="text-base font-bold text-foreground mb-4 flex items-center gap-2">
              <BadgePlus size={18} className="text-warning" />
              Bulk Attendance Generation
            </h3>
            <p className="text-[13px] text-foreground-muted mb-6">
              Create attendance records for a date range with a single clock-in / clock-out / break template.
            </p>

            <div className="mb-4 inline-flex gap-1 rounded-[12px] bg-surface-muted p-1" role="radiogroup" aria-label="Bulk scope" data-testid="bulk-mode">
              {[["single", "Single Employee"], ["all", "All Employees"]].map(([value, label]) => (
                <button key={value} type="button" role="radio" aria-checked={bulkMode === value} data-testid={`bulk-mode-${value}`} onClick={() => setBulkMode(value)}
                  className={`rounded-[10px] px-4 py-1.5 text-[13px] font-semibold ${bulkMode === value ? "bg-surface text-primary shadow-[0_1px_3px_rgba(0,0,0,0.08)]" : "text-foreground-muted hover:text-foreground"}`}>
                  {label}
                </button>
              ))}
            </div>
            {bulkMode === "single" ? (
              <EmployeeMultiSelect employees={selectableEmployees(sortedVisibleRecords)} value={bulkSelectedIds} onChange={setBulkSelectedIds} />
            ) : (
              <p className="mb-6 rounded-[12px] border border-border bg-background px-4 py-3 text-[13px] text-foreground" data-testid="bulk-all-count">
                Applies to <strong>every active employee</strong>{scope.label ? ` in ${scope.label}` : ""}: <strong>{bulkTargetIds.length}</strong> employee{bulkTargetIds.length === 1 ? "" : "s"}.
              </p>
            )}

            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4 mb-4">
              <div>
                <label className="block text-[11px] font-bold uppercase tracking-widest text-foreground-muted mb-1.5">Start Date</label>
                <input type="date" value={bulkStartDate} onChange={(e) => setBulkStartDate(e.target.value)}
                  className="w-full rounded-[12px] border border-border bg-background px-3.5 py-2.5 text-[13px] text-foreground focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/20 transition-all duration-200" />
              </div>
              <div>
                <label className="block text-[11px] font-bold uppercase tracking-widest text-foreground-muted mb-1.5">End Date</label>
                <input type="date" value={bulkEndDate} onChange={(e) => setBulkEndDate(e.target.value)}
                  className="w-full rounded-[12px] border border-border bg-background px-3.5 py-2.5 text-[13px] text-foreground focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/20 transition-all duration-200" />
              </div>
              <div>
                <label className="block text-[11px] font-bold uppercase tracking-widest text-foreground-muted mb-1.5">Clock In</label>
                <div className="flex gap-1">
                  <input type="time" value={bulkClockIn} onChange={(e) => setBulkClockIn(e.target.value)}
                    className="flex-1 rounded-[12px] border border-border bg-background px-3.5 py-2.5 text-[13px] text-foreground focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/20 transition-all duration-200" />
                  <select value={bulkClockInPeriod} onChange={(e) => setBulkClockInPeriod(e.target.value)}
                    className="w-16 rounded-[12px] border border-border bg-background px-1 py-2.5 text-[13px] font-semibold text-foreground-muted focus:outline-none focus:border-primary transition-all duration-200"
                  ><option value="AM">AM</option><option value="PM">PM</option></select>
                </div>
              </div>
              <div>
                <label className="block text-[11px] font-bold uppercase tracking-widest text-foreground-muted mb-1.5">Clock Out</label>
                <div className="flex gap-1">
                  <input type="time" value={bulkClockOut} onChange={(e) => setBulkClockOut(e.target.value)}
                    className="flex-1 rounded-[12px] border border-border bg-background px-3.5 py-2.5 text-[13px] text-foreground focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/20 transition-all duration-200" />
                  <select value={bulkClockOutPeriod} onChange={(e) => setBulkClockOutPeriod(e.target.value)}
                    className="w-16 rounded-[12px] border border-border bg-background px-1 py-2.5 text-[13px] font-semibold text-foreground-muted focus:outline-none focus:border-primary transition-all duration-200"
                  ><option value="AM">AM</option><option value="PM">PM</option></select>
                </div>
              </div>
              <div>
                <label className="block text-[11px] font-bold uppercase tracking-widest text-foreground-muted mb-1.5">Break (minutes)</label>
                <input type="number" min="0" placeholder="e.g. 60" value={bulkBreak} onChange={(e) => setBulkBreak(e.target.value)}
                  className="w-full rounded-[12px] border border-border bg-background px-3.5 py-2.5 text-[13px] text-foreground focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/20 transition-all duration-200" />
              </div>
              <div>
                <label className="block text-[11px] font-bold uppercase tracking-widest text-foreground-muted mb-1.5">Total Hours / Day</label>
                <div className="w-full rounded-[12px] border border-border bg-surface-muted px-3.5 py-2.5 text-[13px] font-bold text-foreground">
                  {calculateHours(bulkClockIn, bulkClockOut, bulkBreak, bulkClockInPeriod, bulkClockOutPeriod) || "—"}
                </div>
              </div>
              <div>
                <label className="block text-[11px] font-bold uppercase tracking-widest text-foreground-muted mb-1.5">1 Day =</label>
                <div className="w-full rounded-[12px] border border-border bg-surface-muted px-3.5 py-2.5 text-[13px] font-bold text-foreground" data-testid="standard-day-readonly">
                  {formatStandardDay(standardDayMinutes)}
                  <button type="button" onClick={() => navigate("/payroll/policy")} className="ml-3 text-[11px] font-semibold text-primary underline">Change in Policy</button>
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-4 mb-4 p-3 bg-background rounded-[12px] border border-border">
              <label className="flex items-center gap-2 cursor-pointer">
                <input type="checkbox" checked={excludeWeekends} onChange={(e) => setExcludeWeekends(e.target.checked)} className="accent-primary rounded" />
                <span className="text-[13px] text-foreground-muted">Exclude weekly off days ({weeklyOffLabel})</span>
              </label>
              <label className="flex items-center gap-2 cursor-pointer">
                <input type="checkbox" checked={excludeHolidays} onChange={(e) => setExcludeHolidays(e.target.checked)} className="accent-primary rounded" />
                <span className="text-[13px] text-foreground-muted">Exclude Holidays <span className="text-[11px] text-foreground-muted">({scopeHolidays.length}{scopeCountries?.length === 1 ? ` for ${scopeCountries[0]}` : " across your countries"})</span></span>
              </label>
            </div>

            <div className="flex items-center gap-3 pt-2 border-t border-border">
              <button onClick={handleBulkPreview}
                className="flex items-center gap-2 border border-border bg-surface-muted rounded-[12px] px-5 py-2.5 text-[13px] font-semibold text-foreground-muted transition-all duration-200 hover:border-primary hover:text-primary"
              ><CalendarRange size={15} />Preview</button>
              <button onClick={handleBulkGenerate} disabled={bulkGenerating}
                className="flex items-center gap-2 bg-primary rounded-[12px] px-5 py-2.5 text-[13px] font-bold text-white transition-all duration-200 hover:bg-primary-hover shadow-[0_2px_8px_rgba(25,197,138,0.3)] hover:shadow-[0_4px_14px_rgba(25,197,138,0.4)] hover:-translate-y-[1px] disabled:opacity-50"
              ><BadgePlus size={15} />{bulkGenerating ? "Generating..." : "Generate & Save"}</button>
            </div>

            {/* Preview table */}
            {bulkPreview.length > 0 && (
              <div className="mt-6">
                <h4 className="text-[13px] font-semibold text-foreground mb-2">Preview — {bulkPreview.length} working day(s) to be created</h4>
                <div className="overflow-x-auto max-h-60 overflow-y-auto border border-border rounded-[12px]">
                  <table className="w-full text-[13px]">
                    <thead className="bg-background sticky top-0">
                      <tr>
                        <th className="px-3 py-2 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Date</th>
                        <th className="px-3 py-2 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Day</th>
                        <th className="px-3 py-2 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">In</th>
                        <th className="px-3 py-2 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Out</th>
                        <th className="px-3 py-2 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Break</th>
                        <th className="px-3 py-2 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Hours</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border">
                      {bulkPreview.map((p, i) => (
                        <tr key={i} className="hover:bg-background dark:hover:bg-surface-muted transition-colors">
                          <td className="px-3 py-2 text-[12px] text-foreground-muted">{p.date}</td>
                          <td className="px-3 py-2 text-[12px] text-foreground-muted">{["Sun","Mon","Tue","Wed","Thu","Fri","Sat"][new Date(p.date+"T00:00:00").getDay()]}</td>
                          <td className="px-3 py-2 text-[12px] text-foreground-muted">{p.clockIn}</td>
                          <td className="px-3 py-2 text-[12px] text-foreground-muted">{p.clockOut}</td>
                          <td className="px-3 py-2 text-[12px] text-foreground-muted">{p.break} min</td>
                          <td className="px-3 py-2 text-[12px] font-bold text-foreground">{p.hours}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {activeTab === "upload" && sourceFlags.csvImport && (
        <div className="space-y-4">
          <div className="bg-info/5 border border-info/15 rounded-[14px] px-4 py-3 text-[13px] text-foreground-muted">
            Please make sure to add attendance details only for <strong>Active Employees</strong>. Inactive employees present in the upload will be skipped by the system.
          </div>
          <div className="bg-surface border border-border rounded-[18px] p-6 shadow-[0_1px_3px_rgba(0,0,0,0.04)]">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between mb-5">
              <div className="min-w-0">
                <h3 className="text-base font-bold text-foreground mb-2 flex items-center gap-2">
                  <Upload size={18} className="text-info" />
                  Upload Attendance Sheet
                </h3>
                <p className="text-[13px] text-foreground-muted">
                  Step 1: download the template for the period below. Step 2: fill it in and upload it here. Columns are auto-mapped by header name — matching records merge with existing data.
                </p>
              </div>
              <button
                type="button"
                onClick={() => downloadAttendanceTemplate()}
                className="inline-flex flex-shrink-0 items-center justify-center gap-2 rounded-[12px] bg-info px-4 py-2.5 text-[13px] font-bold text-white transition-all duration-200 hover:opacity-90"
              >
                <Download size={15} />Download template
              </button>
            </div>

            <div className="flex items-center gap-3 flex-wrap mb-5">
              <div className="flex gap-1 bg-surface-muted rounded-[12px] p-1">
                {[{ id: "day", label: "Day" }, { id: "month", label: "Month" }, { id: "year", label: "Year" }].map((m) => (
                  <button
                    key={m.id}
                    onClick={() => { setUploadMode(m.id); handleUploadReset(); }}
                    className={`px-4 py-1.5 rounded-[10px] text-[12px] font-semibold transition-all ${
                      uploadMode === m.id
                        ? "bg-surface text-primary shadow-[0_1px_3px_rgba(0,0,0,0.08)]"
                        : "text-foreground-muted hover:text-foreground-muted"
                    }`}
                  >
                    {m.label}
                  </button>
                ))}
              </div>
              {uploadMode === "month" && (
                <div className="flex items-center gap-2">
                  <select
                    value={uploadMonth}
                    onChange={(e) => { setUploadMonth(Number(e.target.value)); handleUploadReset(); }}
                    className="rounded-[10px] border border-border bg-background px-3 py-1.5 text-[12px] font-semibold text-foreground-muted focus:outline-none focus:border-primary"
                  >
                    {["January","February","March","April","May","June","July","August","September","October","November","December"].map((name, i) => (
                      <option key={i} value={i}>{name}</option>
                    ))}
                  </select>
                  <select
                    value={uploadYear}
                    onChange={(e) => { setUploadYear(Number(e.target.value)); handleUploadReset(); }}
                    className="rounded-[10px] border border-border bg-background px-3 py-1.5 text-[12px] font-semibold text-foreground-muted focus:outline-none focus:border-primary"
                  >
                    {[2024, 2025, 2026, 2027, 2028].map((y) => (
                      <option key={y} value={y}>{y}</option>
                    ))}
                  </select>
                </div>
              )}
              {uploadMode === "year" && (
                <select
                  value={uploadYear}
                  onChange={(e) => { setUploadYear(Number(e.target.value)); handleUploadReset(); }}
                  className="rounded-[10px] border border-border bg-background px-3 py-1.5 text-[12px] font-semibold text-foreground-muted focus:outline-none focus:border-primary"
                >
                  {[2024, 2025, 2026, 2027, 2028].map((y) => (
                    <option key={y} value={y}>{y}</option>
                  ))}
                </select>
              )}
              <span className="text-[11px] text-foreground-muted">
                {uploadMode === "day" && "Template for a single day"}
                {uploadMode === "month" && `Template for all days in ${["January","February","March","April","May","June","July","August","September","October","November","December"][uploadMonth]} ${uploadYear}`}
                {uploadMode === "year" && `Template for all days in ${uploadYear}`}
              </span>
            </div>

            {uploadResult ? (
              <div className="space-y-4">
                <div className={`flex items-center gap-3 rounded-[12px] px-4 py-3.5 text-[13px] font-semibold border ${
                  uploadResult.skippedCount > 0
                    ? "bg-warning/10 text-warning border-warning/20"
                    : "bg-primary/10 text-primary border-primary/20"
                }`}>
                  <CheckCircle size={18} className={uploadResult.skippedCount > 0 ? "text-warning" : "text-primary"} />
                  <span>
                    Imported {uploadResult.savedCount} attendance record(s).
                    {uploadResult.skippedCount > 0 && (
                      <span className="font-bold"> Skipped {uploadResult.skippedCount} — employee not matched.</span>
                    )}
                  </span>
                </div>
                {uploadResult.skippedDetails?.length > 0 && (
                  <div className="rounded-[12px] bg-error/5 border border-error/15 p-3">
                    <p className="text-[11px] font-bold uppercase tracking-widest text-error mb-2">Skipped Rows</p>
                    <div className="max-h-32 overflow-y-auto space-y-1">
                      {uploadResult.skippedDetails.map((s, i) => (
                        <div key={i} className="flex items-center justify-between text-[12px] text-foreground-muted">
                          <span className="font-medium">{s.rowName || s.rowId || `Row ${i + 1}`}{s.date ? ` (${s.date})` : ""}</span>
                          <span className="text-error">{s.reason}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
                <div className="flex justify-end gap-3">
                  <button onClick={handleUploadReset}
                    className="border border-border bg-surface-muted rounded-[12px] px-5 py-2.5 text-[13px] font-semibold text-foreground-muted transition-all duration-200 hover:border-primary hover:text-primary"
                  >Upload another file</button>
                </div>
              </div>
            ) : (
              <>
                <div
                  className="border-2 border-dashed border-border rounded-[18px] p-8 text-center transition-all duration-200 hover:border-info hover:bg-info/5"
                  onDragOver={handleUploadDragOver}
                  onDrop={handleUploadDrop}
                >
                  <Upload size={36} className="mx-auto mb-3 text-info" />
                  <p className="text-[13px] text-foreground-muted mb-4">
                    Drag &amp; drop your attendance sheet here, or browse to upload.
                  </p>
                  <div className="flex flex-col items-center gap-3 sm:flex-row sm:justify-center">
                    <input
                      ref={uploadFileInputRef}
                      type="file"
                      accept=".xlsx,.xls,.csv"
                      onChange={parseAttendanceFile}
                      className="block w-full text-[13px] text-foreground-muted file:mr-3 file:rounded-[12px] file:border-0 file:bg-info file:px-4 file:py-2 file:text-[13px] file:font-bold file:text-white file:cursor-pointer file:transition-all duration-200 hover:file:bg-info sm:w-auto"
                    />
                  </div>
                  {uploadFileName && (
                    <div className="mt-3 inline-flex items-center gap-2 rounded-[10px] bg-surface-muted px-3.5 py-2">
                      <FileSpreadsheet size={14} className="text-info" />
                      <span className="text-[13px] text-foreground">{uploadFileName}</span>
                    </div>
                  )}
                  <div className="mt-4 pt-4 border-t border-border">
                    <button type="button" onClick={() => downloadAttendanceTemplate()}
                      className="inline-flex items-center gap-1.5 text-[13px] font-semibold text-info hover:text-info transition-colors duration-200"
                    ><Download size={14} />{"Don't have the template? Download it"}</button>
                  </div>
                </div>

                {showClockChoice && (
                  <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
                    <div className="bg-surface-muted rounded-[18px] shadow-xl w-full max-w-md mx-4 p-6">
                      <h3 className="text-[16px] font-bold text-foreground mb-2">Do you have Clock In &amp; Clock Out data?</h3>
                      <p className="text-[13px] text-foreground-muted mb-5">
                        Choose the template type based on the data you have for
                        {" "}{uploadMode === "month" ? ["January","February","March","April","May","June","July","August","September","October","November","December"][uploadMonth] : ""} {uploadYear}.
                      </p>
                      <div className="flex flex-col gap-3">
                        <button
                          onClick={() => downloadAttendanceTemplate(true)}
                          className="w-full rounded-[12px] border-2 border-primary bg-primary/5 px-4 py-3 text-left transition-all hover:bg-primary/10"
                        >
                          <span className="text-[13px] font-bold text-primary">Yes, I have Clock In &amp; Clock Out</span>
                          <p className="text-[12px] text-foreground-muted mt-1">
                            Template with Check In, Check Out, Break (min), Total Hours, Status, Leave Type, Notes columns
                          </p>
                        </button>
                        <button
                          onClick={() => downloadAttendanceTemplate(false)}
                          className="w-full rounded-[12px] border-2 border-info bg-info/5 px-4 py-3 text-left transition-all hover:bg-info/10"
                        >
                          <span className="text-[13px] font-bold text-info">No, I only have summary data</span>
                          <p className="text-[12px] text-foreground-muted mt-1">
                            Template with Total Hours &amp; Fixed Break (min) columns
                          </p>
                        </button>
                        <button
                          onClick={() => setShowClockChoice(false)}
                          className="w-full rounded-[12px] border border-border px-4 py-2.5 text-[13px] font-semibold text-foreground-muted hover:border-border transition-all"
                        >Cancel</button>
                      </div>
                    </div>
                  </div>
                )}

                {uploadParseError && (
                  <div className="mt-4 rounded-[12px] bg-error/10 px-4 py-3 text-[13px] text-error border border-error/20">
                    {uploadParseError}
                  </div>
                )}

                {uploadParsedRows.length > 0 && (
                  <div className="mt-5">
                    <div className="mb-3 flex items-center justify-between">
                      <p className="text-[13px] text-foreground">
                        <span className="font-bold text-primary">{uploadParsedRows.filter((r) => r.errors.length === 0).length} ready to import</span>
                        {uploadParsedRows.filter((r) => r.errors.length > 0).length > 0 && (
                          <span className="ml-2 text-error">· {uploadParsedRows.filter((r) => r.errors.length > 0).length} with errors</span>
                        )}
                      </p>
                      <button type="button" onClick={() => { handleUploadReset(); if (uploadFileInputRef.current) uploadFileInputRef.current.click(); }}
                        className="text-[13px] font-semibold text-info hover:text-info transition-colors duration-200"
                      >Re-upload</button>
                    </div>

                    <div className="max-h-80 overflow-auto rounded-[14px] border border-border">
                      <table className="min-w-full text-[13px]">
                        <thead className="bg-background sticky top-0">
                          <tr>
                            <th className="px-3 py-2.5 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Row</th>
                            <th className="px-3 py-2.5 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Employee</th>
                            <th className="px-3 py-2.5 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Date</th>
                            <th className="px-3 py-2.5 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">In</th>
                            <th className="px-3 py-2.5 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Out</th>
                            <th className="px-3 py-2.5 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Status</th>
                            <th className="px-3 py-2.5 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Errors</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-border">
                          {uploadParsedRows.map((item, i) => (
                            <tr key={i} className={item.errors.length > 0 ? "bg-error/5" : "hover:bg-background dark:hover:bg-surface-muted transition-colors"}>
                              <td className="px-3 py-2 text-[12px] text-foreground-muted">{item.rowNum}</td>
                              <td className="px-3 py-2 font-medium text-foreground">
                                <div className="flex flex-col">
                                  <span>{item.record.name || `ID: ${item.record.employeeId || "?"}`}</span>
                                  {item.record.employeeCode && <span className="text-[10px] text-foreground-muted font-normal">{item.record.employeeCode}</span>}
                                </div>
                                {item.matchedExisting && <span className="ml-1.5 text-[10px] font-bold text-primary bg-primary/10 rounded-full px-2 py-0.5">matched</span>}
                              </td>
                              <td className="px-3 py-2 text-[12px] text-foreground-muted">{item.record.date || "-"}</td>
                              <td className="px-3 py-2 text-[12px] text-foreground-muted">{item.record.checkIn || "-"}</td>
                              <td className="px-3 py-2 text-[12px] text-foreground-muted">{item.record.checkOut || "-"}</td>
                              <td className="px-3 py-2">
                                <span className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-[10px] font-bold ${
                                  item.record.status === "present" ? "bg-primary/10 text-primary"
                                  : item.record.status === "absent" ? "bg-error/10 text-error"
                                  : "bg-info/10 text-info"
                                }`}>{item.record.status}</span>
                                {item.record.isHalfDay && (
                                  <span className="ml-1 inline-flex items-center rounded-full px-1.5 py-0.5 text-[8px] font-bold bg-warning/10 text-warning border border-warning/20">Half</span>
                                )}
                              </td>
                              <td className="px-3 py-2">
                                {item.errors.length > 0 && (
                                  <ul className="space-y-0.5">
                                    {item.errors.map((err, j) => (
                                      <li key={j} className="text-[11px] text-error">· {err}</li>
                                    ))}
                                  </ul>
                                )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                <div className="mt-6 flex justify-end gap-3 border-t border-border pt-5">
                  <button onClick={handleUploadReset}
                    className="border border-border bg-surface-muted rounded-[12px] px-5 py-2.5 text-[13px] font-semibold text-foreground-muted transition-all duration-200 hover:border-primary hover:text-primary"
                  >Cancel</button>
                  <button onClick={handleUploadSave} disabled={uploadParsedRows.filter((r) => r.errors.length === 0).length === 0 || uploadSaving}
                    className="bg-primary rounded-[12px] px-5 py-2.5 text-[13px] font-bold text-white transition-all duration-200 hover:bg-primary-hover shadow-[0_2px_8px_rgba(25,197,138,0.3)] hover:shadow-[0_4px_14px_rgba(25,197,138,0.4)] hover:-translate-y-[1px] disabled:opacity-50 disabled:hover:translate-y-0"
                  >{uploadSaving ? "Saving..." : `Save ${uploadParsedRows.filter((r) => r.errors.length === 0).length || ""} Record(s)`}</button>
                </div>
              </>
            )}
          </div>

          <div className="rounded-[12px] bg-info/10 border border-info/20 p-4">
            <p className="text-[11px] font-bold text-info mb-1 uppercase tracking-widest">How it works</p>
            <p className="text-[13px] text-foreground-muted">
              <strong>Day mode:</strong> One row per employee — fill in Date, Check In, Check Out, Status, Leave Type, and Notes.<br />
              <strong>Month / Year mode:</strong> One row per employee, columns are day numbers (1, 2, 3…). Fill each cell with a status: <strong>present</strong>, <strong>absent</strong>, <strong>leave</strong>, or <strong>off</strong>. Weekends and holidays are pre-filled as <strong>off</strong>.<br />
              <strong>Clock data (monthly):</strong> One row per employee per day — fill in Check In, Check Out, Break, Status, Leave Type, Rewards, Bonus, and Notes. Total Hours is auto-calculated when both Check In and Check Out are filled; you can also enter it manually for rows without clock times.<br />
              All formats are auto-detected on upload. Headers are matched case-insensitively.
            </p>
          </div>
        </div>
      )}

      {activeTab === "records" && (
        <div className="space-y-4">
          {/* Time Range + Search Filter */}
          <div className="flex items-center justify-between flex-wrap gap-3">
            <h3 className="text-[15px] font-bold text-foreground">Attendance Records</h3>
            <div className="flex items-center gap-2 flex-wrap">
              <button onClick={handleResetAll}
                title="Clears unsaved edits only — already-saved attendance is never deleted."
                className="flex items-center gap-1.5 border border-border bg-surface-muted rounded-[12px] px-3 py-1.5 text-[12px] font-semibold text-error transition-all duration-200 hover:border-error">
                <Trash2 size={14} />
                Clear Unsaved
              </button>
            </div>
          </div>

          <PeriodSelector
            range={periodRange}
            onChange={applyPeriod}
            coverage={coverage}
            totalEmployees={summaryTotal}
            summary={{ employees: summaryTotal, present: rangePresent, absent: rangeAbsent, leave: summaryTotals.leave || 0 }}
          />
          <AttendanceGrid rows={gridRows} range={periodRange} loading={gridLoading} onEditCell={sourceFlags.manual ? handleGridCellEdit : undefined} />

          <div className="bg-surface border border-border rounded-[18px] p-6 shadow-[0_1px_3px_rgba(0,0,0,0.04)]">
            {/* Employee Search */}
            <div className="relative mb-4">
              <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-foreground-muted" />
              <input
                type="text"
                placeholder="Search by employee name or department..."
                value={employeeSearch}
                onChange={(e) => setEmployeeSearch(e.target.value)}
                className="w-full rounded-[12px] border border-border bg-background pl-9 pr-3 py-2.5 text-[13px] text-foreground placeholder:text-foreground-muted focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/20 transition-all duration-200"
              />
            </div>

            {historyLoading || summaryLoading ? (
              <div className="text-center py-8 text-foreground-muted text-[13px]">Loading records...</div>
            ) : summaryError ? (
              <div className="text-center py-8 text-foreground-muted text-[13px]">
                Could not load attendance summary — try again.
              </div>
            ) : employeeAttendanceSummary.length === 0 ? (
              <div className="text-center py-8">
                <List size={32} className="mx-auto mb-2 opacity-40" />
                No attendance records found for this period
              </div>
            ) : (
              <>
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-4">
                  <div className="bg-background rounded-[12px] p-3 text-center border border-border">
                    <p className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">Employees</p>
                    <p className="text-[18px] font-bold text-foreground">{summaryTotal}</p>
                  </div>
                  <div className="bg-primary/10 rounded-[12px] p-3 text-center border border-primary/20">
                    <p className="text-[11px] font-bold uppercase tracking-widest text-primary">Days Recorded</p>
                    <p className="text-[18px] font-bold text-primary">{daysRecorded}</p>
                  </div>
                  <div className="bg-warning/10 rounded-[12px] p-3 text-center border border-warning/20">
                    <p className="text-[11px] font-bold uppercase tracking-widest text-warning">Present Days</p>
                    <p className="text-[18px] font-bold text-warning">{rangePresent}</p>
                  </div>
                  <div className="bg-error/10 rounded-[12px] p-3 text-center border border-error/20">
                    <p className="text-[11px] font-bold uppercase tracking-widest text-error">Absent Days</p>
                    <p className="text-[18px] font-bold text-error">{rangeAbsent}</p>
                  </div>
                </div>

                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="border-b border-border">
                        <th className="px-4 py-3 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Employee</th>
                        <th className="px-4 py-3 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Department</th>
                        <th className="px-4 py-3 text-center text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Days Recorded</th>
                        <th className="px-4 py-3 text-center text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Present Days</th>
                        <th className="px-4 py-3 text-center text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Paid Leave</th>
                        <th className="px-4 py-3 text-center text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Unpaid Leave</th>
                        <th className="px-4 py-3 text-center text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Leave</th>
                        <th className="px-4 py-3 text-center text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Absent</th>
                        <th className="px-4 py-3 text-center text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Total Working Hours</th>
                      </tr>
                    </thead>
<tbody className="divide-y divide-border">
                      {paginatedSummary.map((emp, i) => (
                        <tr key={emp.employeeId || i} className="hover:bg-background dark:hover:bg-surface-muted transition-colors">
                          <td className="px-4 py-3 font-medium text-foreground">
                            <div className="flex items-center gap-2.5">
                              <div className="h-8 w-8 rounded-full bg-primary/10 flex items-center justify-center text-[11px] font-bold text-primary">
                                {(emp.name || "?").charAt(0).toUpperCase()}
                              </div>
                              {emp.name}
                            </div>
                          </td>
                          <td className="px-4 py-3 text-foreground-muted">{emp.department || "-"}</td>
                          <td className="px-4 py-3 text-center font-semibold text-foreground">{emp.totalDays || 0}</td>
                          <td className="px-4 py-3 text-center">
                            <span className="inline-flex items-center justify-center min-w-[28px] h-7 px-2 rounded-full bg-primary/10 text-primary text-[11px] font-bold">
                              {emp.present}
                            </span>
                          </td>
                          <td className="px-4 py-3 text-center">
                            <span className="inline-flex items-center justify-center min-w-[28px] h-7 px-2 rounded-full bg-info/10 text-info text-[11px] font-bold">
                              {emp.paidLeaves || 0}
                            </span>
                          </td>
                          <td className="px-4 py-3 text-center">
                            <span className="inline-flex items-center justify-center min-w-[28px] h-7 px-2 rounded-full bg-warning/10 text-warning text-[11px] font-bold">
                              {emp.unpaidLeaves || 0}
                            </span>
                          </td>
                          <td className="px-4 py-3 text-center">
                            <span
                              title="Leave days (all types combined) — click to manage in Payroll Leaves"
                              className="inline-flex items-center justify-center min-w-[28px] h-7 px-2 rounded-full bg-category-teal/10 text-category-teal text-[11px] font-bold cursor-pointer hover:bg-category-teal/20 transition-all"
                              onClick={() => navigate("/payroll/leaves")}
                            >
                              {emp.leave}
                            </span>
                          </td>
                          <td className="px-4 py-3 text-center">
                            <span className="inline-flex items-center justify-center min-w-[28px] h-7 px-2 rounded-full bg-error/10 text-error text-[11px] font-bold">
                              {emp.absent}
                            </span>
                          </td>
                          <td className="px-4 py-3 text-center font-semibold text-foreground">
                            {formatHours(emp.totalHours)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {hasMoreSummary && (
                  <div className="text-center mt-4">
                    <button
                      onClick={loadMoreSummary}
                      className="inline-flex items-center gap-2 px-4 py-2 rounded-[10px] bg-primary text-white text-[13px] font-semibold hover:bg-primary-hover transition-colors"
                    >
                      <span>
                        {summaryLoading
                          ? "Loading..."
                          : `Load More (${Math.max(0, summaryTotal - (summaryPage + 1) * SUMMARY_PAGE_SIZE)} remaining)`}
                      </span>
                    </button>
                  </div>
                )}
                <p className="text-[10px] text-foreground-muted mt-2">All columns reflect saved attendance records for this period. Leave Days link to Payroll Leaves — click to manage there.</p>
              </>
            )}
          </div>
        </div>
      )}

      {activeTab === "overtime" && (
        <OvertimeTab addToast={addToast} />
      )}

      {activeTab === "summary" && (
        <div className="space-y-6">
          <PeriodSelector testId="summary-period-selector" range={periodRange} onChange={applyPeriod} coverage={coverage} totalEmployees={summaryTotal}
            summary={{ employees: summaryTotal, present: rangePresent, absent: rangeAbsent, leave: rangeOnLeave }} />
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          <div className="bg-surface border border-border rounded-[18px] p-6 shadow-[0_1px_3px_rgba(0,0,0,0.04)]">
            <h3 className="text-[15px] font-bold text-foreground mb-4">Attendance Summary</h3>
            <div className="space-y-4">
              <div className="flex items-center justify-between py-2 border-b border-border">
                <span className="text-[13px] text-foreground-muted">Total Employees</span>
                <span className="text-[18px] font-bold text-foreground">{visibleEmployeeCount}</span>
              </div>
              <div className="flex items-center justify-between py-2 border-b border-border">
                <span className="text-[13px] text-category-teal font-medium">Active Employees</span>
                <span className="text-[18px] font-bold text-category-teal">{visibleRecords.length}</span>
              </div>
              <div className="flex items-center justify-between py-2 border-b border-border">
                <span className="text-[13px] text-primary font-medium">Present Days</span>
                <span className="text-[18px] font-bold text-primary">{rangePresent}</span>
              </div>
              <div className="flex items-center justify-between py-2 border-b border-border">
                <span className="text-[13px] text-error font-medium">Absent Days</span>
                <span className="text-[18px] font-bold text-error">{rangeAbsent}</span>
              </div>
              <div className="flex items-center justify-between py-2 border-b border-border">
                <span className="text-[13px] text-info font-medium">Leave Days</span>
                <span className="text-[18px] font-bold text-info">{rangeOnLeave}</span>
              </div>
              <div className="flex items-center justify-between py-2 border-b border-border">
                <span className="text-[13px] text-foreground-muted font-medium">Days Recorded (all statuses)</span>
                <span className="text-[18px] font-bold text-foreground">{daysRecorded}</span>
              </div>
              <div className="flex items-center justify-between py-2 border-b border-border">
                <span className="text-[13px] text-warning font-medium">
                  Working Days in Period
                  <span className="block text-[11px] text-foreground-muted font-normal">
                    {totalBusinessDaysInRange == null
                      ? "Differs by country — choose a country at the top to see it"
                      : `Calendar days minus weekly off days (${weeklyOffLabel})${excludeHolidays ? " and holidays" : ""}`}
                  </span>
                </span>
                <span className="text-[18px] font-bold text-warning">{totalBusinessDaysInRange ?? "—"}</span>
              </div>
            </div>
          </div>

          <div className="md:col-span-2 rounded-[12px] bg-warning/10 border border-warning/20 p-4">
            <p className="text-[11px] font-bold text-warning mb-1 uppercase tracking-widest">Payroll Impact</p>
            <p className="text-[13px] text-foreground-muted">
              Attendance status and working hours are used to calculate accurate payroll.
              Absences and leaves affect gross pay. Save records before creating a payroll run to include this data.
            </p>
          </div>
        </div>
        </div>
      )}
    </div>
  );
}