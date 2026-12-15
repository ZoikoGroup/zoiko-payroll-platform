import { useState, useEffect, useCallback, useMemo, useRef } from "react";
import { CalendarCheck, Clock, Users, FileText, List, CalendarDays, Save, DollarSign, Gift, Plus, X, Search, CalendarRange, UserRoundCheck, BadgePlus, Trash2, Download } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../../../context/AuthContext";
import { useToast } from "../ToastContext";
import { getEmployeeRoster, saveAttendanceRecordsInBatches, checkAttendanceConflicts, summariseAttendanceRecords, describeAttendanceSaveError, getAttendanceRecords, getAttendanceRecordsPaginated, getAttendanceSummaryByEmployee, getAttendanceGrid, getHolidays, getPayrollLeaveRequests, getActivePolicy, previewAttendance } from "../../../service/payrollService";
import { useCountryScope } from "../useCountryScope";
import CountryScopeSelect from "../CountryScopeSelect";
import * as XLSX from "xlsx";
import PeriodSelector from "./PeriodSelector";
import RecordedAttendanceSection from "./RecordedAttendanceSection";
import { recordedIdSet, savedEmployeeIds, sortRecordedFirst } from "./recordedAttendance";
import { daysBetween, loadSavedPeriod, savePeriod } from "./periodPresets";
import OverwriteDialog from "./OverwriteDialog";
import EmployeeMultiSelect from "./EmployeeMultiSelect";
import UploadSheet from "./UploadSheet";
import OvertimeCard from "./OvertimeCard";
import OvertimeReview from "./OvertimeReview";
import BulkPreview, { BulkTotals } from "./BulkPreview";
import SummaryTab from "./Summary/SummaryTab";
import { overtimeCardView, overtimeOverride, previewInBatches, waitingMinutes } from "./attendancePreview";
import { useOvertimeRules } from "./useOvertimeRules";
import { formatMinutes } from "./overtimeView";
import { calculateDecimalHours, calculateHours, formatHours, formatStandardDay, safeSheetName, to24h, toLocalDateStr } from "./attendanceTime";
import { attendanceSourceFlags, noAttendanceSource, visibleAttendanceTabs, NO_SOURCE_BANNER, MANUAL_OFF_NOTE, CSV_OFF_NOTE } from "./attendanceSources";
import { resolveBulkTargetIds, selectableEmployees } from "./employeeSelection";
import { conflictDecision, recalcBanner } from "./overwriteGuard";
import { useSearchInput } from "../../../utils/useSearchInput";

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

const tabs = [
  { id: "overview",      label: "Overview",      icon: CalendarCheck },
  { id: "bulk",          label: "Bulk Attendance", icon: BadgePlus },
  { id: "records",       label: "Records",        icon: List },
  { id: "summary",       label: "Summary",        icon: FileText },
];

const STATUS_OPTIONS = ["present", "absent", "leave"];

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

const MAX_OVERTIME_DAYS = 92;

// employeeId -> { minutes, waiting } for the period.
async function fetchOvertimeByEmployee(startDate, endDate, employeeIds) {
  const byId = new Map();
  const size = 200;
  for (let i = 0; i < employeeIds.length; i += size) {
    const grid = await getAttendanceGrid({ startDate, endDate, employeeIds: employeeIds.slice(i, i + size), pageSize: size });
    grid.items.forEach((e) => byId.set(Number(e.employeeId), { minutes: e.totals.overtimeMinutes, waiting: waitingMinutes(e.cells) }));
  }
  return byId;
}

function SourceOff({ note, testId, onOpen }) {
  return (
    <div data-testid={testId} className="flex flex-wrap items-center justify-between gap-3 rounded-[12px] border border-warning/30 bg-warning/10 px-4 py-3 text-[13px] text-foreground">
      <span>{note}</span>
      <button type="button" onClick={onOpen} className="text-[12px] font-semibold text-primary underline">Open Integrations</button>
    </div>
  );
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
  // Server-computed per-employee aggregates for the Records tab. These used to
  // be counted in the browser from the full history fetch.
  const [summaryRows, setSummaryRows] = useState([]);
  const [summaryTotal, setSummaryTotal] = useState(0);
  const [summaryTotals, setSummaryTotals] = useState({
    totalDays: 0, present: 0, absent: 0, leave: 0, unpaidLeaves: 0, paidLeaves: 0,
  });
  const [summaryHasMore, setSummaryHasMore] = useState(false);
  const [summaryLoading, setSummaryLoading] = useState(false);
  const [summaryError, setSummaryError] = useState(false);
  const [employeeSearch, setEmployeeSearch, employeeQuery] = useSearchInput();
  const [filterStartDate, setFilterStartDate] = useState(() => {
    const d = new Date();
    d.setDate(d.getDate() - 29); // default 1M range, ending today
    return toLocalDateStr(d);
  });

  const [bulkSelectedIds, setBulkSelectedIds] = useState([]);
  const [bulkMode, setBulkMode] = useState("single"); // "single" (checklist) | "all" (every active employee) | "upload" (Upload Sheet)
  const [bulkStartDate, setBulkStartDate] = useState("");
  const [bulkEndDate, setBulkEndDate] = useState("");
  const [bulkClockIn, setBulkClockIn] = useState("");
  const [bulkClockOut, setBulkClockOut] = useState("");
  const [bulkClockInPeriod, setBulkClockInPeriod] = useState("AM");
  const [bulkClockOutPeriod, setBulkClockOutPeriod] = useState("PM");
  const [bulkBreak, setBulkBreak] = useState("");
  const [bulkGenerating, setBulkGenerating] = useState(false);
  // { key, records, data }: the server's preview, shown only while `key` still describes the form.
  const [bulkPreview, setBulkPreview] = useState(null);
  const [bulkPreviewing, setBulkPreviewing] = useState(false);
  const [bulkOvertimeOn, setBulkOvertimeOn] = useState(true);
  const [bulkOvertimeMinutes, setBulkOvertimeMinutes] = useState(null); // null = the suggested minutes
  const [overtimeReviewMonth, setOvertimeReviewMonth] = useState(null); // "YYYY-MM" while the review list is open
  const [overtimeTick, setOvertimeTick] = useState(0); // decisions may have changed what Records shows
  const closeOvertimeReview = useCallback(() => { setOvertimeReviewMonth(null); setOvertimeTick((n) => n + 1); }, []);
  const [excludeWeekends, setExcludeWeekends] = useState(true);
  const [excludeHolidays, setExcludeHolidays] = useState(true);

  const [overwritePrompt, setOverwritePrompt] = useState(null);
  const [recalcNotice, setRecalcNotice] = useState("");
  // The standard working day comes from Payroll Policy only (read-only here).
  const [standardDayMinutes, setStandardDayMinutes] = useState(480);
  const [sourceFlags, setSourceFlags] = useState({ manual: true, csvImport: true });
  const [holidays, setHolidays] = useState([]);
  const [holidaysLoading, setHolidaysLoading] = useState(false);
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
        const flags = attendanceSourceFlags(policy?.integrations);
        setSourceFlags(flags);
        if (!flags.manual && flags.csvImport) setBulkMode("upload");
      })
      .catch(() => { /* keep Sat/Sun, the policy default */ });
    return () => { cancelled = true; };
  }, []);
  const weeklyOffLabel = weeklyOffDays.map((d) => JS_DAY_NAMES[d]).join(" & ");

  function todayStr() {
    return toLocalDateStr(new Date());
  }
  function yesterdayStr() {
    const d = new Date();
    d.setDate(d.getDate() - 1);
    return toLocalDateStr(d);
  }
  // No future attendance: a date after today is replaced by today (the server refuses future dates as well).
  const clampToToday = (v) => (v && v > todayStr() ? todayStr() : v);

  const recordsRequestIdRef = useRef(0);
  const summaryRequestIdRef = useRef(0);

  // Per-employee aggregates for the Records tab, computed by the server.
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
      setSummaryRows((prev) => (page > 0 ? [...prev, ...res.items] : res.items));
      setSummaryPage(page);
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
      await loadSummary(0, employeeQuery);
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
    loadSummary(0, employeeQuery);
  }, [loadSummary, employeeQuery]);

  const paginatedSummary = filteredSummary;
  const hasMoreSummary = summaryHasMore;

  function loadMoreSummary() {
    loadSummary(summaryPage + 1, employeeQuery);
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
    loadSummary(0, employeeQuery);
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
    setTimeout(() => loadSummary(0, employeeQuery), 300);
    return result;
  }

  // One day edited from the Summary: the same save, overwrite question and approved-run block as everywhere else. True = saved.
  async function saveSummaryDay(record) {
    try {
      const result = await saveWithOverwriteGuard([record], { reason: "summary day edit" });
      if (!result) return false;
      if (!result.saved) {
        addToast?.(result.skippedDetails?.[0]?.reason || "The day already had attendance, so nothing was changed.", "warning");
        return false;
      }
      addToast?.(`Attendance saved for ${record.name}, ${formatDisplayDate(record.date)}.`, "success");
      if (record.date === date) loadRecords();
      return true;
    } catch (err) {
      addToast?.(`Attendance was NOT saved: ${describeAttendanceSaveError(err)}`, "error");
      return false;
    }
  }

  const handleSave = async () => {
    if (date > todayStr()) {
      addToast?.("Attendance can't be recorded for future dates. Choose a date on or before today.", "error");
      return;
    }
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

  const recordedIds = useMemo(() => recordedIdSet(summaryRows), [summaryRows]);
  const sortedVisibleRecords = useMemo(() => sortRecordedFirst(visibleRecords, recordedIds), [visibleRecords, recordedIds]);
  const periodLabel = `${formatDisplayDate(periodRange.start)} → ${formatDisplayDate(periodRange.end)}`;
  const bulkTargetIds = resolveBulkTargetIds(bulkMode === "all" ? "all" : "single", bulkSelectedIds, visibleRecords);
  const bulkTargetKey = bulkTargetIds.join(",");
  const bulkTargets = useMemo(() => {
    const selected = new Set(bulkTargetKey.split(","));
    return visibleRecords.filter((r) => selected.has(String(Number(r.employeeId))));
  }, [bulkTargetKey, visibleRecords]);

  // ── Overtime for this run: the rule comes from the server, the minutes from the clock times above ──
  const overtimeRules = useOvertimeRules(bulkTargets, bulkStartDate || yesterdayStr(), activeTab === "bulk" && bulkMode !== "upload" && sourceFlags.manual);
  const bulkWorkedMinutes = bulkClockIn && bulkClockOut
    ? Math.round(calculateDecimalHours(bulkClockIn, bulkClockOut, bulkBreak, bulkClockInPeriod, bulkClockOutPeriod) * 60) : null;
  const overtimeView = overtimeCardView({ groups: overtimeRules.groups, workedMinutes: bulkWorkedMinutes, minutes: bulkOvertimeMinutes });
  const bulkOverride = overtimeOverride(overtimeView, bulkOvertimeOn);

  // Working days of the chosen period per country, for the totals shown before anything is saved.
  const bulkDayGroups = [];
  if (bulkStartDate && bulkEndDate && bulkStartDate <= bulkEndDate) {
    const byCountry = new Map();
    bulkTargets.forEach((r) => byCountry.set(r.countryCode || "", (byCountry.get(r.countryCode || "") || 0) + 1));
    byCountry.forEach((employees, country) => {
      let days = 0;
      for (const d = new Date(bulkStartDate + "T00:00:00"); toLocalDateStr(d) <= bulkEndDate; d.setDate(d.getDate() + 1)) {
        if (isWorkingDay(toLocalDateStr(d), country)) days += 1;
      }
      bulkDayGroups.push({ country, employees, days });
    });
  }

  // Why the form can't be used yet, or "".
  function bulkFormProblem() {
    if (!bulkStartDate || !bulkEndDate || !bulkClockIn || !bulkClockOut) return "Please fill in start date, end date, clock in, and clock out.";
    if (bulkStartDate > bulkEndDate) return "Start date must be before end date.";
    if (bulkTargetIds.length === 0) return bulkMode === "all" ? "There are no active employees." : "Select at least one employee.";
    if (overtimeRules.loading) return "The overtime rule is still loading. Try again in a moment.";
    return "";
  }

  // One record per employee and working day. Preview and Generate both use this, so what is shown is what is saved.
  function buildBulkRecords() {
    const ci24 = to24h(bulkClockIn, bulkClockInPeriod);
    const co24 = to24h(bulkClockOut, bulkClockOutPeriod);
    const breakMins = Number(bulkBreak) || 0;
    const hrs = calculateDecimalHours(bulkClockIn, bulkClockOut, bulkBreak, bulkClockInPeriod, bulkClockOutPeriod);
    // Only the selected employees, and only Active ones: `visibleRecords`
    // is the active roster, so anyone since set Inactive drops out here.
    const selectedSet = new Set(bulkTargetIds);
    const targetEmployees = visibleRecords.filter((r) => selectedSet.has(Number(r.employeeId)));
    const toSave = [];
    const end = new Date(bulkEndDate + "T00:00:00");
    for (let d = new Date(bulkStartDate + "T00:00:00"); d <= end; d.setDate(d.getDate() + 1)) {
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
          ...(bulkOverride === undefined ? {} : { overtimeMinutes: bulkOverride }),
        });
      });
    }
    return toSave;
  }
  const bulkKey = [bulkTargetKey, bulkStartDate, bulkEndDate, bulkClockIn, bulkClockInPeriod, bulkClockOut, bulkClockOutPeriod, bulkBreak,
    excludeWeekends, excludeHolidays, bulkOverride].join("|");

  const handleBulkGenerate = async () => {
    const problem = bulkFormProblem();
    if (problem) { addToast?.(problem, "error"); return; }
    const toSave = buildBulkRecords();
    if (toSave.length === 0) { addToast?.("No working days found in the selected range.", "info"); return; }
    setBulkGenerating(true);
    try {
      // Server only, in batches. The backend upserts on (employee, date), so
      // only the generated rows are sent — re-sending the range's existing
      // rows (as this used to) just inflated the request past the proxy's
      // size limit. Nothing is written to the browser as a fallback: a row
      // only counts as attendance once the server has it.
      try {
        const result = await saveWithOverwriteGuard(toSave);
        if (!result) return;
        if (result.skipped > 0) {
          addToast?.(`Created ${result.saved} attendance record(s). ${result.skipped} skipped.`, "warning");
        } else {
          addToast?.(`Created ${result.saved} attendance record(s).`, "success");
        }
        setBulkPreview(null);
      } catch (err) {
        const partial = err?.savedCount ? ` ${err.savedCount} of ${err.totalCount} were saved before the error.` : " Nothing was saved.";
        addToast?.(`Bulk attendance failed: ${describeAttendanceSaveError(err)}${partial}`, "error");
      }
      await loadRecords();
      await refreshAggregates();
    } catch {
      addToast?.("Failed to generate bulk attendance.", "error");
    } finally {
      setBulkGenerating(false);
    }
  };

  const handleBulkPreview = async () => {
    const problem = bulkFormProblem();
    if (problem) { addToast?.(problem, "error"); return; }
    const rows = buildBulkRecords();
    if (rows.length === 0) { addToast?.("No working days found in the selected range.", "info"); return; }
    setBulkPreviewing(true);
    try {
      const data = await previewInBatches(previewAttendance, rows, { source: "manual", periodStart: bulkStartDate, periodEnd: bulkEndDate });
      setBulkPreview({ key: bulkKey, records: rows, data });
    } catch (err) {
      addToast?.(`Couldn't build the preview: ${describeAttendanceSaveError(err)}`, "error");
    } finally {
      setBulkPreviewing(false);
    }
  };

  async function refreshAggregates() {
    await loadSummary(0, employeeQuery);
  }

  async function handleUploadSaved() {
    await loadRecords();
    await refreshAggregates();
  }

  // Overtime for the employees listed in Records, from the same grid the Summary uses. The grid covers at most 92 days.
  const overtimeInRange = daysBetween(periodRange.start, periodRange.end) <= MAX_OVERTIME_DAYS;
  const listedIds = summaryRows.map((r) => r.employeeId).filter(Boolean).join(",");
  const recordsOvertimeKey = activeTab === "records" && listedIds && overtimeInRange ? `${periodRange.start}|${periodRange.end}|${listedIds}|${recordedScrollKey}|${overtimeTick}` : "";
  const [recordsOvertime, setRecordsOvertime] = useState({ key: "", byId: null });
  useEffect(() => {
    if (!recordsOvertimeKey) return undefined;
    let cancelled = false;
    fetchOvertimeByEmployee(periodRange.start, periodRange.end, listedIds.split(","))
      .then((byId) => { if (!cancelled) setRecordsOvertime({ key: recordsOvertimeKey, byId }); })
      .catch(() => { if (!cancelled) setRecordsOvertime({ key: recordsOvertimeKey, byId: null }); });
    return () => { cancelled = true; };
  }, [recordsOvertimeKey, periodRange.start, periodRange.end, listedIds]);

  function overtimeCell(employeeId) {
    if (!overtimeInRange) return { text: "-", title: `Choose ${MAX_OVERTIME_DAYS} days or fewer to see overtime` };
    if (recordsOvertime.key !== recordsOvertimeKey) return { text: "…" };
    if (!recordsOvertime.byId) return { text: "-", title: "Overtime could not be loaded" };
    const own = recordsOvertime.byId.get(Number(employeeId));
    if (!own?.minutes) return { text: "0 h" };
    return { text: formatMinutes(own.minutes), note: own.waiting ? `${formatMinutes(own.waiting)} needs approval` : "" };
  }

  // Exports must contain EVERY matching employee, not just the page the table
  // happens to be showing, so they walk the server pages explicitly rather than
  // reusing filteredSummary.
  async function fetchAllSummaryRows() {
    const days = timeRange;
    const range = days === 0 ? null : getDateRange(days, filterStartDate, monthRange);
    const search = employeeQuery || undefined;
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
      let overtime = null;
      if (overtimeInRange && allRows.length) {
        try {
          overtime = await fetchOvertimeByEmployee(periodRange.start, periodRange.end, allRows.map((e) => e.employeeId).filter(Boolean));
        } catch {
          addToast?.("Overtime could not be loaded, so that column is blank in the export.", "warning");
        }
      }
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
        "Overtime Hours": overtime ? Math.round(((overtime.get(Number(emp.employeeId))?.minutes || 0) / 60) * 100) / 100 : "",
      }));
      const headers = Object.keys(rows[0] || {});
      const ws = XLSX.utils.json_to_sheet(rows.length ? rows : [{ "Employee ID": "" }], { header: headers });
      ws["!cols"] = headers.map((h) => ({ wch: Math.max(h.length, 16) }));
      XLSX.utils.book_append_sheet(wb, ws, safeSheetName(`Records ${start} to ${end}`));
      XLSX.writeFile(wb, `attendance_records_${rangeLabel}${countrySuffix}_${dateStamp}.xlsx`);
      addToast?.(`Exported attendance records (${start} → ${end})`, "success");
      return;
    }

    addToast?.("No data to export for this tab", "error");
  }

  const currentMonth = todayStr().slice(0, 7);
  const openIntegrations = () => navigate("/payroll/policy?tab=integrations");
  const present = visibleRecords.filter((r) => r.status === "present").length;
  const absent = visibleRecords.filter((r) => r.status === "absent").length;
  const onLeave = visibleRecords.filter((r) => r.status === "leave").length;

  // Range-based summary metrics. These are org-wide sums computed by the server
  // across EVERY employee, not sums over the loaded page — the table is paged,
  // so summing filteredSummary would under-report as soon as a second page
  // exists.
  // Recorded attendance days (every status), not calendar working days.
  const daysRecorded = summaryTotals.totalDays || 0;
  const rangePresent = summaryTotals.present || 0;
  const rangeAbsent = summaryTotals.absent || 0;

  return (
    <div className="bg-background min-h-screen p-6 lg:p-8 space-y-6">
      <OverwriteDialog state={overwritePrompt} />
      {overtimeReviewMonth && <OvertimeReview addToast={addToast} startMonth={overtimeReviewMonth} onClose={closeOvertimeReview} />}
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
          </div>
          <div className="flex items-center gap-1 bg-surface border border-border rounded-[12px] p-1">
            <button
              type="button"
              onClick={() => setDate(todayStr())}
              className="px-3 py-1.5 rounded-[10px] text-[13px] font-semibold text-foreground-muted hover:bg-background dark:hover:bg-surface-muted hover:text-foreground transition-all"
            >Today</button>
          </div>
          <CountryScopeSelect scope={scope} testId="attendance-country-filter" className="sm:w-56" />
          {activeTab !== "summary" && <button
            onClick={exportAttendance}
            className="flex items-center gap-2 bg-surface border border-border rounded-[12px] px-4 py-2.5 text-[13px] font-bold text-foreground-muted transition-all duration-200 hover:border-primary hover:text-primary hover:shadow-[0_2px_8px_rgba(25,197,138,0.15)] hover:-translate-y-[1px]"
          >
            <Download size={15} />
            Export
          </button>}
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
        <p className="text-[12px] font-medium text-foreground-muted" data-testid="manual-off-note">{MANUAL_OFF_NOTE} Use Bulk Attendance → Upload Sheet, or turn Manual Attendance back on.</p>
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

      {activeTab === "bulk" && !noAttendanceSource(sourceFlags) && (
        <div className="space-y-4">
          <div className="bg-warning/5 border border-warning/15 rounded-[14px] px-4 py-3 text-[13px] text-foreground-muted">
            Please make sure to add attendance details only for <strong>Active Employees</strong>. Inactive employees are excluded from the list.
          </div>
          <div className="bg-surface border border-border rounded-[18px] p-6 shadow-[0_1px_3px_rgba(0,0,0,0.04)]">
            <h3 className="text-base font-bold text-foreground mb-4 flex items-center gap-2">
              <BadgePlus size={18} className="text-warning" />
              {bulkMode === "upload" ? "Upload Attendance Sheet" : "Bulk Attendance Generation"}
            </h3>
            <p className="text-[13px] text-foreground-muted mb-6">
              Create attendance for a date range with one clock-in, clock-out and break, or upload a filled sheet. Both follow Payroll Policy.
            </p>

            <div className="mb-4 inline-flex gap-1 rounded-[12px] bg-surface-muted p-1" role="radiogroup" aria-label="Bulk scope" data-testid="bulk-mode">
              {[["single", "Selected Employees"], ["all", "All Employees"], ["upload", "Upload Sheet"]].map(([value, label]) => (
                <button key={value} type="button" role="radio" aria-checked={bulkMode === value} data-testid={`bulk-mode-${value}`} onClick={() => setBulkMode(value)}
                  className={`rounded-[10px] px-4 py-1.5 text-[13px] font-semibold ${bulkMode === value ? "bg-surface text-primary shadow-[0_1px_3px_rgba(0,0,0,0.08)]" : "text-foreground-muted hover:text-foreground"}`}>
                  {label}
                </button>
              ))}
            </div>
            {bulkMode === "upload" && (sourceFlags.csvImport ? (
              <UploadSheet addToast={addToast} scope={scope} countrySuffix={countrySuffix} records={records} weeklyOffDays={weeklyOffDays} isHolidayFor={isHolidayFor}
                saveRecords={saveWithOverwriteGuard} onSaved={handleUploadSaved} onReviewOvertime={() => setOvertimeReviewMonth(currentMonth)} />
            ) : (
              <SourceOff note={CSV_OFF_NOTE} testId="csv-import-off" onOpen={openIntegrations} />
            ))}
            {bulkMode !== "upload" && !sourceFlags.manual && <SourceOff note={MANUAL_OFF_NOTE} testId="bulk-manual-off" onOpen={openIntegrations} />}
            {bulkMode !== "upload" && sourceFlags.manual && (<>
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
                <input type="date" max={todayStr()} value={bulkStartDate} onChange={(e) => setBulkStartDate(clampToToday(e.target.value))}
                  className="w-full rounded-[12px] border border-border bg-background px-3.5 py-2.5 text-[13px] text-foreground focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/20 transition-all duration-200" />
              </div>
              <div>
                <label className="block text-[11px] font-bold uppercase tracking-widest text-foreground-muted mb-1.5">End Date</label>
                <input type="date" max={todayStr()} value={bulkEndDate} onChange={(e) => setBulkEndDate(clampToToday(e.target.value))}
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
                  <button type="button" onClick={() => navigate("/payroll/policy?tab=leave-overtime")} className="ml-3 text-[11px] font-semibold text-primary underline">Change in Policy</button>
                </div>
              </div>
            </div>

            <OvertimeCard view={overtimeView} loading={overtimeRules.loading} failed={overtimeRules.failed} asked={overtimeRules.asked} hasTimes={bulkWorkedMinutes !== null}
              enabled={bulkOvertimeOn} onEnabled={setBulkOvertimeOn} minutes={bulkOvertimeMinutes} onMinutes={setBulkOvertimeMinutes}
              onReview={() => setOvertimeReviewMonth((bulkStartDate || currentMonth).slice(0, 7))} onOpenPolicy={() => navigate("/payroll/policy?tab=leave-overtime")} />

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

            <BulkTotals groups={bulkDayGroups} minutesPerDay={bulkWorkedMinutes || 0} standardDay={formatStandardDay(standardDayMinutes)} />

            <div className="flex items-center gap-3 pt-2 border-t border-border">
              <button onClick={handleBulkPreview} disabled={bulkPreviewing}
                className="flex items-center gap-2 border border-border bg-surface-muted rounded-[12px] px-5 py-2.5 text-[13px] font-semibold text-foreground-muted transition-all duration-200 hover:border-primary hover:text-primary"
              ><CalendarRange size={15} />{bulkPreviewing ? "Checking..." : "Preview"}</button>
              <button onClick={handleBulkGenerate} disabled={bulkGenerating}
                className="flex items-center gap-2 bg-primary rounded-[12px] px-5 py-2.5 text-[13px] font-bold text-white transition-all duration-200 hover:bg-primary-hover shadow-[0_2px_8px_rgba(25,197,138,0.3)] hover:shadow-[0_4px_14px_rgba(25,197,138,0.4)] hover:-translate-y-[1px] disabled:opacity-50"
              ><BadgePlus size={15} />{bulkGenerating ? "Generating..." : "Generate & Save"}</button>
            </div>

            {bulkPreview?.key === bulkKey && <BulkPreview preview={bulkPreview.data} records={bulkPreview.records} />}
            </>)}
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
            maxDate={todayStr()}
            range={periodRange}
            onChange={applyPeriod}
            summary={{ employees: summaryTotal, present: rangePresent, absent: rangeAbsent, leave: summaryTotals.leave || 0 }}
          />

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

            {summaryLoading ? (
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
                        <th className="px-4 py-3 text-center text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Overtime</th>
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
                          <td className="px-4 py-3 text-center text-foreground" data-testid="records-overtime" title={overtimeCell(emp.employeeId).title}>
                            <span className="font-semibold">{overtimeCell(emp.employeeId).text}</span>
                            {overtimeCell(emp.employeeId).note && <span className="block text-[11px] text-warning">{overtimeCell(emp.employeeId).note}</span>}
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

      {activeTab === "summary" && (
        <div className="space-y-4">
          <PeriodSelector testId="summary-period-selector" maxDate={todayStr()} range={periodRange} onChange={applyPeriod} summary={null} />
          <SummaryTab range={periodRange} employees={visibleRecords} country={countryParam} countryLabel={scope.label} countrySuffix={countrySuffix} manualOn={sourceFlags.manual}
            refreshKey={`${recordedScrollKey}|${overtimeTick}`} saveRecord={saveSummaryDay} addToast={addToast}
            onReviewOvertime={(day) => setOvertimeReviewMonth(day.slice(0, 7))} onOpenBulk={() => setActiveTab("bulk")} />
        </div>
      )}
    </div>
  );
}