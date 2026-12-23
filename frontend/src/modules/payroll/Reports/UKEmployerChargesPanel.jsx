import { useState } from "react";
import { Landmark, Calculator } from "lucide-react";
import {
  getUkEmployerChargesSummary,
  calculateUkEmploymentAllowance,
  calculateUkClass1A1BCharge,
} from "../../../service/payrollService";
import { Field, LoadGate, Notice, PrimaryButton, cardClass, formatMoney, inputClass, sectionTitleClass, useLoadState } from "./reportsUi";

// UK Employer Annual Charges — Employment Allowance + Class 1A/1B
// (ZP-TAX-UK-2026-27-001 §9.3/§14 gap-closure Phase 6, 2026-09-09).
// Whole-tax-year, run-independent employer liabilities, not tied to a single
// PayrollRun (see the backend's get_uk_employer_charges_summary /
// calculate_uk_employment_allowance / calculate_uk_class_1a_1b_charge).
// Calculators only: nothing here is saved.
const CHARGE_TYPES = [
  { value: "BENEFITS", label: "Benefits & Expenses" },
  { value: "TERMINATION_AWARDS", label: "Termination Award" },
  { value: "SPORTING_TESTIMONIAL", label: "Sporting Testimonial" },
  { value: "PSA", label: "PAYE Settlement Agreement (PSA) item" },
];
const gbp = (n) => formatMoney(n ?? 0, "GBP");

function Stat({ label, value }) {
  return (
    <div>
      <p className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">{label}</p>
      <p className="mt-1 text-[15px] font-bold text-foreground">{value}</p>
    </div>
  );
}

export default function UKEmployerChargesPanel() {
  const summaryState = useLoadState(getUkEmployerChargesSummary);
  const summary = summaryState.data;

  const [employerHasClaimed, setEmployerHasClaimed] = useState(false);
  const [allowanceResult, setAllowanceResult] = useState(null);
  const [allowanceError, setAllowanceError] = useState("");
  const [calculatingAllowance, setCalculatingAllowance] = useState(false);

  const [chargeType, setChargeType] = useState("BENEFITS");
  const [chargeAmount, setChargeAmount] = useState("");
  const [chargeResult, setChargeResult] = useState(null);
  const [chargeError, setChargeError] = useState("");
  const [calculatingCharge, setCalculatingCharge] = useState(false);

  async function handleCalculateAllowance() {
    setAllowanceError("");
    setAllowanceResult(null);
    setCalculatingAllowance(true);
    try {
      setAllowanceResult(await calculateUkEmploymentAllowance(employerHasClaimed));
    } catch (err) {
      setAllowanceError(err.message || "Could not calculate Employment Allowance.");
    } finally {
      setCalculatingAllowance(false);
    }
  }

  async function handleCalculateCharge() {
    setChargeError("");
    setChargeResult(null);
    if (!chargeAmount) {
      setChargeError("Enter an amount for this event.");
      return;
    }
    setCalculatingCharge(true);
    try {
      setChargeResult(await calculateUkClass1A1BCharge(chargeType, chargeAmount));
    } catch (err) {
      setChargeError(err.message || "Could not calculate this Class 1A/1B charge.");
    } finally {
      setCalculatingCharge(false);
    }
  }

  return (
    <div className="max-w-4xl space-y-4">
      <div className={cardClass}>
        <h3 className={`mb-3 ${sectionTitleClass}`}><Landmark size={16} className="text-primary" aria-hidden="true" /> Current UK tax-year position</h3>
        <LoadGate state={summaryState} loadingText="Loading the tax-year position…">
          {summary && (
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
              <Stat label="Tax year" value={summary.taxYear} />
              <Stat label="Employer NI so far" value={gbp(summary.cumulativeEmployerNi)} />
              <Stat label="Apprenticeship Levy pay bill" value={gbp(summary.cumulativeApprenticeshipLevyPayBill)} />
            </div>
          )}
        </LoadGate>
      </div>

      <div className={cardClass}>
        <h3 className={`mb-1 ${sectionTitleClass}`}><Calculator size={16} className="text-primary" aria-hidden="true" /> Employment Allowance</h3>
        <p className="mb-3 text-[12px] text-foreground-secondary">
          Works out the employer NIC still payable after Employment Allowance for this tax year. Nothing is saved.
        </p>
        <label className="flex items-center gap-2 text-[13px] text-foreground">
          <input type="checkbox" checked={employerHasClaimed} onChange={(e) => setEmployerHasClaimed(e.target.checked)} />
          Employment Allowance is already claimed for this tax year
        </label>
        {allowanceError && <div className="mt-3"><Notice tone="error">{allowanceError}</Notice></div>}
        {allowanceResult && (
          <div className="mt-3">
            {allowanceResult.eligible ? (
              <Notice tone="success">
                <b>Net employer NIC payable: {gbp(allowanceResult.netLiability)}</b> · allowance remaining {gbp(allowanceResult.allowanceRemaining)}
              </Notice>
            ) : (
              <Notice tone="warning">Not eligible: {allowanceResult.reason}</Notice>
            )}
          </div>
        )}
        <div className="mt-4 flex justify-end">
          <PrimaryButton busy={calculatingAllowance} busyLabel="Calculating…" onClick={handleCalculateAllowance}>Calculate</PrimaryButton>
        </div>
      </div>

      <div className={cardClass}>
        <h3 className={`mb-3 ${sectionTitleClass}`}><Calculator size={16} className="text-primary" aria-hidden="true" /> Class 1A / Class 1B charge</h3>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <Field label="Event type">
            <select className={inputClass} value={chargeType} onChange={(e) => { setChargeType(e.target.value); setChargeResult(null); }}>
              {CHARGE_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
            </select>
          </Field>
          <Field label="Amount (£)">
            <input type="number" min="0" step="0.01" className={inputClass} value={chargeAmount} onChange={(e) => setChargeAmount(e.target.value)} />
            <span className="mt-1 block text-[11px] text-foreground-muted">
              For a Termination Award or Sporting Testimonial, enter the full amount — the threshold is applied for you.
            </span>
          </Field>
        </div>
        {chargeError && <div className="mt-3"><Notice tone="error">{chargeError}</Notice></div>}
        {chargeResult && (
          <div className="mt-3">
            {chargeResult.eligible
              ? <Notice tone="success"><b>Charge: {gbp(chargeResult.chargeAmount)}</b></Notice>
              : <Notice tone="warning">No charge: {chargeResult.reason}</Notice>}
          </div>
        )}
        <div className="mt-4 flex justify-end">
          <PrimaryButton busy={calculatingCharge} busyLabel="Calculating…" onClick={handleCalculateCharge}>Calculate</PrimaryButton>
        </div>
      </div>
    </div>
  );
}
