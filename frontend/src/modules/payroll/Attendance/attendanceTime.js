// Dates, clock times and hours used by every Attendance screen.

export function toLocalDateStr(d) {
  return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
}

// Excel worksheet names are limited to 31 characters.
export function safeSheetName(name) {
  const cleaned = name.replace(/[\\/?*[\]:]/g, "-");
  return cleaned.slice(0, 31);
}

export function to24h(time, period) {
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

const pad2 = (n) => String(n).padStart(2, "0");

// A stored clock time shown the one way every attendance form uses: 12-hour
// "hh:mm" plus AM/PM. Saved times can be either "07:00" + PM or "19:00";
// both show as 07:00 PM. Returns null for an empty or unreadable time.
export function toClock12(time, period) {
  if (!time) return null;
  const [h, m] = String(time).split(":").map(Number);
  if (isNaN(h) || isNaN(m) || h < 0 || h > 23 || m < 0 || m > 59) return null;
  if (h >= 13) return { time: `${pad2(h - 12)}:${pad2(m)}`, period: "PM" };
  if (h === 0) return { time: `12:${pad2(m)}`, period: "AM" };
  return { time: `${pad2(h)}:${pad2(m)}`, period: period === "PM" ? "PM" : "AM" };
}

// What a person typed in a clock box -> { time: "hh:mm" (12-hour), period }.
// Accepts 9, 9:30, 09.30, 0930, 9:30pm, 9p and 24-hour times (19:00 -> 07:00
// PM). `period` is null when the text doesn't say AM or PM (the AM/PM
// selector decides). Returns null when the text is not a time.
export function parseClockText(text) {
  const raw = String(text || "").trim().toLowerCase().replace(/\s+/g, "");
  const match = raw.match(/^(\d{1,2})(?:[:.]?(\d{2}))?(am|pm|a|p)?$/);
  if (!match) return null;
  let h = Number(match[1]);
  const m = match[2] === undefined ? 0 : Number(match[2]);
  const suffix = match[3] ? (match[3][0] === "p" ? "PM" : "AM") : null;
  if (m > 59 || h > 23) return null;
  if (suffix) {
    if (h < 1 || h > 12) return null;
    return { time: `${pad2(h)}:${pad2(m)}`, period: suffix };
  }
  if (h >= 13) return { time: `${pad2(h - 12)}:${pad2(m)}`, period: "PM" };
  if (h === 0) return { time: `12:${pad2(m)}`, period: "AM" };
  return { time: `${pad2(h)}:${pad2(m)}`, period: null };
}

export function calculateHours(checkIn, checkOut, breakMinutes, inPeriod, outPeriod) {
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

export function calculateDecimalHours(checkIn, checkOut, breakMinutes, inPeriod, outPeriod) {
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

export function formatHours(hours) {
  if (!hours && hours !== 0) return "-";
  const h = Math.floor(Number(hours));
  const m = Math.round((Number(hours) - h) * 60);
  return `${h}h ${m}m`;
}

export function formatStandardDay(minutes) {
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m ? `${h} h ${m} min` : `${h} h`;
}
