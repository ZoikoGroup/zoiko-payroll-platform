// United States payslip (ZP-US-PSL-001 wireframe, 2027-01-01): the rows the on-screen US payslip shows, in the same order
// and with the same rules as the PDF (backend/app/modules/payroll/us_payslip_pdf.py). Nothing is calculated: every amount is
// a stored figure; a shortfall against a stored total is shown as "Other pay" / "Other deductions", never left out.
// The SSN is never shown.

const cents = (v) => Math.round((Number(v) || 0) * 100);
const amount = (v) => cents(v) / 100;

export const NO_WAGE_INCOME_TAX_STATES = {
  AK: "Alaska", FL: "Florida", NV: "Nevada", NH: "New Hampshire", SD: "South Dakota", TN: "Tennessee", TX: "Texas",
  WA: "Washington", WY: "Wyoming",
};

export const stateCode = (s) => String(s || "").trim().toUpperCase();

/** 01 EARNINGS as {label, hours, rate, amount}: regular salary, allowances, overtime per band (when the stored overtime
 *  calculation adds up), bonus. */
export function earningRows(p) {
  const rows = [{ label: "Regular salary", hours: null, rate: null, amount: (cents(p.basicPay) + cents(p.hra) + cents(p.specialAllowance)) / 100 }];
  for (const a of p.allowanceItems || []) rows.push({ label: a.label || "Allowance", hours: null, rate: null, amount: amount(a.amount) });
  const overtime = cents(p.overtime);
  if (overtime) {
    const facts = p.overtimeCalculation || {};
    const bands = (facts.lines || []).filter((l) => !l.period);
    const rate = facts.hourlyRate != null ? Number(facts.hourlyRate) : null;
    if (bands.length && bands.reduce((s, b) => s + cents(b.amount), 0) === overtime) {
      for (const b of bands) {
        const m = Number(b.multiplier) || 1;
        rows.push({ label: `Overtime (${m}×)`, hours: Number(b.hours) || 0, rate: rate != null ? Math.round(rate * m * 100) / 100 : null,
          amount: amount(b.amount) });
      }
    } else {
      const hours = bands.reduce((s, b) => s + (Number(b.hours) || 0), 0);
      rows.push({ label: "Overtime", hours: hours || null, rate: null, amount: overtime / 100 });
    }
  }
  if (cents(p.additionalCompensation)) rows.push({ label: "Bonus / additional pay", hours: null, rate: null, amount: amount(p.additionalCompensation) });
  return rows;
}

/** 02 EMPLOYEE TAXES: federal, Social Security, Medicare always; state / local / disability / programmes when not zero. */
export function taxRows(p, us) {
  const st = stateCode(us?.workState);
  const split = cents(p.federalIncomeTax) + cents(p.stateIncomeTax) + cents(p.localTax);
  const rows = [
    { label: "Federal income tax", amount: split ? amount(p.federalIncomeTax) : amount(p.tds) },
    { label: "Social Security", amount: amount(p.socialSecurity) },
    { label: "Medicare", amount: amount(p.medicare) },
  ];
  const named = (label) => (st ? `${label} — ${st}` : label);
  if (cents(p.stateIncomeTax)) rows.push({ label: named("State income tax"), amount: amount(p.stateIncomeTax) });
  if (cents(p.localTax)) {
    const loc = String(us?.workLocality || "").trim();
    rows.push({ label: loc ? `Local income tax — ${loc}` : "Local income tax", amount: amount(p.localTax) });
  }
  if (cents(p.stateDisabilityInsurance)) rows.push({ label: named("State disability insurance"), amount: amount(p.stateDisabilityInsurance) });
  if (cents(p.stateProgramDeductions)) rows.push({ label: named("State paid leave / programs"), amount: amount(p.stateProgramDeductions) });
  return rows;
}

/** 03 DEDUCTIONS: the other stored employee deductions, only when not zero. */
export function deductionRows(p) {
  const rows = [];
  if (cents(p.employeePension)) rows.push({ label: "Retirement plan (employee)", amount: amount(p.employeePension) });
  if (cents(p.attendanceDeduction)) {
    const d = Number(p.unpaidLeaveDays) || 0;
    rows.push({ label: `Unpaid leave${d ? ` (${d} day${d === 1 ? "" : "s"})` : ""}`, amount: amount(p.attendanceDeduction) });
  }
  return rows;
}

/** Rows with "Other pay" / "Other deductions" for a shortfall, and the problems that stop the payslip, worded as the PDF. */
export function reconcile(earnings, taxes, deductions, p, fmt) {
  const gross = cents(p.salary ?? p.totalEarnings);
  const total = cents(p.totalDeductions);
  const net = cents(p.netPay);
  const earned = earnings.reduce((s, r) => s + cents(r.amount), 0);
  const withheld = [...taxes, ...deductions].reduce((s, r) => s + cents(r.amount), 0);
  const problems = [];
  if (earned > gross) problems.push(`The earnings on this payslip add up to ${fmt(earned / 100)}, but the gross pay is ${fmt(gross / 100)}.`);
  if (withheld > total) {
    problems.push(`The taxes and deductions on this payslip add up to ${fmt(withheld / 100)}, but its total deductions are ${fmt(total / 100)}.`);
  }
  if (gross - total !== net) {
    problems.push(`Gross ${fmt(gross / 100)} less deductions ${fmt(total / 100)} is ${fmt((gross - total) / 100)}, but the net pay is ${fmt(net / 100)}.`);
  }
  const e = [...earnings];
  const d = [...deductions];
  if (!problems.length && earned < gross) e.push({ label: "Other pay", hours: null, rate: null, amount: (gross - earned) / 100 });
  if (!problems.length && withheld < total) d.push({ label: "Other deductions", amount: (total - withheld) / 100 });
  return { earnings: e, deductions: d, problems };
}

export const LINES_FIX = "Recalculate the payroll run so the payslip lines match its totals. If the run is already approved, "
  + "correct the figures with a correction run.";

/** 06 DYNAMIC LEGAL DISCLOSURES: only the notes this payslip's own data calls for (the same as the PDF). */
export function disclosures(p, us) {
  const st = stateCode(us?.workState);
  const notes = [];
  if (cents(p.stateDisabilityInsurance)) notes.push(`State disability insurance is withheld for ${st || "your work state"} as that state requires.`);
  if (cents(p.stateProgramDeductions)) {
    notes.push(`State paid-leave / program contributions are withheld for ${st || "your work state"} as that state requires.`);
  }
  if (cents(p.localTax)) notes.push(`Local income tax is withheld for ${us?.workLocality || "your work locality"}.`);
  if (NO_WAGE_INCOME_TAX_STATES[st] && !cents(p.stateIncomeTax)) notes.push(`${NO_WAGE_INCOME_TAX_STATES[st]} has no state income tax on wages.`);
  return notes;
}

/** No DRAFT pill once the run is approved (Approved, Authorized, Paid, Closed) — the same statuses as the PDF. */
export const isApproved = (runStatus) => ["Approved", "Authorized", "Paid", "Closed"].includes(runStatus);
