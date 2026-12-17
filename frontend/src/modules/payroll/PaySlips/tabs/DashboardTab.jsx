import { useEffect, useMemo, useState } from "react";
import {
  Bar, BarChart, CartesianGrid, Cell, Legend, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import ChartTooltip from "../../../../components/charts/ChartTooltip";
import {
  AlertCircle, Ban, CheckCircle2, ClipboardCheck, Clock, Download, Eye, FileText, Mail, PlayCircle, Send, Sparkles,
} from "lucide-react";
import { LoadError } from "../../../../components/LoadState";
import { getPayslipSummary } from "../../../../service/payrollService";
import { formatCurrency, getCountryNameFromCode } from "../../../../utils/currency";
import { LIFECYCLE, LIFECYCLE_ORDER } from "../payslipLifecycle";
import DeductionCheckDialog from "../DeductionCheckDialog";
import { btnGhost, btnPrimary, cardCls, EmptyRow, SectionHeader, selectCls, StatCard } from "../PayslipsUi";

const PIE_COLORS = {
  [LIFECYCLE.GENERATED]: "#3b82f6", [LIFECYCLE.UNDER_REVIEW]: "#f59e0b", [LIFECYCLE.APPROVED]: "#6366f1",
  [LIFECYCLE.PUBLISHED]: "#10b981", [LIFECYCLE.FAILED]: "#ef4444", [LIFECYCLE.PARTIAL]: "#f97316",
};

const monthLabel = (key) => {
  const [y, m] = String(key).split("-").map(Number);
  return new Date(y, (m || 1) - 1, 1).toLocaleString(undefined, { month: "short", year: "numeric" });
};

// Payslip Dashboard — every figure comes from GET /payslips/summary (the
// organisation's real payslips and runs, filtered on the server). Money is
// kept per country (= per currency) and never summed across currencies.
export default function DashboardTab({ data, goTo }) {
  const { employees, currencyOf, facets = {}, version } = data;
  const [deductionCheckOpen, setDeductionCheckOpen] = useState(false);
  const [fy, setFy] = useState("");
  const [month, setMonth] = useState("");
  const [department, setDepartment] = useState("");
  const [employeeId, setEmployeeId] = useState("");
  const [country, setCountry] = useState("");
  const [retry, setRetry] = useState(0);
  const [result, setResult] = useState({ key: null, summary: null, error: null });

  const params = useMemo(() => ({
    financialYear: fy || undefined, month: month || undefined, department: department || undefined,
    employeeId: employeeId || undefined, country: country || undefined,
  }), [fy, month, department, employeeId, country]);
  const requestKey = `${JSON.stringify(params)}#${version}#${retry}`;
  const loading = result.key !== requestKey;

  useEffect(() => {
    let cancelled = false;
    getPayslipSummary(params)
      .then((s) => { if (!cancelled) setResult({ key: requestKey, summary: s, error: null }); })
      .catch((err) => { if (!cancelled) setResult({ key: requestKey, summary: null, error: err.message || "Could not load the dashboard." }); });
    return () => { cancelled = true; };
  }, [params, requestKey]);

  const s = result.summary;
  const count = (status) => s?.byStatus?.[status] ?? 0;
  const show = (v) => (s ? v : "…");
  const countries = (s?.byCountry || []).map((c) => c.country);
  // Money charts: one country (= one currency) at a time.
  const moneyCountry = country || (countries.length === 1 ? countries[0] : null);
  const moneyCurrency = moneyCountry ? currencyOf({ country: moneyCountry }) : null;

  const byMonth = (s?.byMonth || []).slice(-12).map((m) => ({
    month: monthLabel(m.month), payslips: m.payslips,
    gross: moneyCountry ? m.byCountry?.[moneyCountry]?.gross || 0 : 0,
    net: moneyCountry ? m.byCountry?.[moneyCountry]?.net || 0 : 0,
  }));
  const byStatus = LIFECYCLE_ORDER.map((st) => ({ name: st, value: count(st) })).filter((x) => x.value > 0);
  const byDepartment = s?.byDepartment || [];

  // Financial years follow the selected jurisdiction: India runs April–March
  // ("FY 2025-26"), everywhere else the calendar year ("FY 2026").
  const isIndiaFy = (label) => /^FY \d{4}-\d{2}$/.test(label);
  const fyOptions = (facets.financialYears || []).filter((label) => {
    if (!country) return true;
    return country === "IN" ? isIndiaFy(label) : !isIndiaFy(label);
  });
  const changeCountry = (next) => {
    setCountry(next);
    // Drop a financial year that doesn't exist in the new jurisdiction.
    if (fy && next && (next === "IN") !== isIndiaFy(fy)) setFy("");
  };
  const countryName = (code) => getCountryNameFromCode(code) || code;

  return (
    <div className="space-y-5">
      <div className={`${cardCls} flex flex-wrap items-end gap-2 p-4`}>
        {(facets.countries || []).length > 1 && (
          <Filter label="Jurisdiction" value={country} onChange={changeCountry} options={facets.countries} format={countryName} />
        )}
        <Filter label="Financial year" value={fy} onChange={setFy} options={fyOptions} />
        <Filter label="Payroll month" value={month} onChange={setMonth} options={facets.months || []} format={monthLabel} />
        <Filter label="Department" value={department} onChange={setDepartment} options={facets.departments || []} />
        <Filter label="Employee" value={employeeId} onChange={setEmployeeId}
          options={employees.map((e) => String(e.id))} format={(id) => employees.find((e) => String(e.id) === id)?.name || id} />
        <p className="basis-full text-[11px] text-foreground-muted">
          Pay groups are not a concept in Zoiko Payroll yet, so there is no pay-group filter. {country
            ? `Financial year for ${countryName(country)}: ${country === "IN" ? "April–March" : "calendar year"}.`
            : "Financial year: April–March for India, calendar year elsewhere."}
        </p>
      </div>

      {result.error && !loading && <LoadError message={result.error} onRetry={() => setRetry((n) => n + 1)} />}

      <div className={`grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5 ${loading ? "opacity-60" : ""}`} aria-busy={loading}>
        <StatCard icon={FileText} label="Total payslips" value={show(s?.total ?? 0)} />
        <StatCard icon={Sparkles} label="Generated (Draft run)" value={show(count(LIFECYCLE.GENERATED))} tone="info" />
        <StatCard icon={Clock} label="Pending (Draft + Review)" value={show(count(LIFECYCLE.GENERATED) + count(LIFECYCLE.UNDER_REVIEW))} tone="warning" />
        <StatCard icon={ClipboardCheck} label="Under review" value={show(count(LIFECYCLE.UNDER_REVIEW))} tone="warning" />
        <StatCard icon={CheckCircle2} label="Approved" value={show(count(LIFECYCLE.APPROVED))} />
        <StatCard icon={Send} label="Published" value={show(count(LIFECYCLE.PUBLISHED))} tone="success" />
        <StatCard icon={Mail} label="Emailed" value={show(s?.distributed ?? 0)} tone="success"
          note={s?.deliveryFailed ? `${s.deliveryFailed} with a failed last email` : "Payslips with at least one sent email"} />
        <StatCard icon={AlertCircle} label="Failed / partial" value={show(count(LIFECYCLE.FAILED) + count(LIFECYCLE.PARTIAL))} tone="error" />
        <StatCard icon={Ban} label="Cancelled / superseded" value={show(count(LIFECYCLE.CANCELLED) + count(LIFECYCLE.SUPERSEDED))} tone="muted" />
        <StatCard icon={Eye} label="Employee viewed" value={show(s?.viewed ?? 0)} tone="info"
          note={`${s?.acknowledged ?? 0} acknowledged · not proof of payment`} />
      </div>

      <div className={`${cardCls} p-5`}>
        <SectionHeader icon={PlayCircle} title="Quick actions" />
        <div className="mt-3 flex flex-wrap gap-2">
          <button type="button" className={btnPrimary} onClick={() => goTo("management", "generate")}><PlayCircle size={13} /> Generate payslips</button>
          <button type="button" className={btnGhost} onClick={() => goTo("management", "review")}><ClipboardCheck size={13} /> Review pending payslips</button>
          <button type="button" className={btnGhost} onClick={() => goTo("management", "review")}><Send size={13} /> Publish payslips</button>
          <button type="button" className={btnGhost} onClick={() => goTo("distribution", "email-history", { status: "failed" })}>
            <Mail size={13} /> Retry failed emails{s?.deliveryFailed ? ` (${s.deliveryFailed})` : ""}
          </button>
          <button type="button" className={btnGhost} onClick={() => goTo("reports", "reports")}><Download size={13} /> Download reports</button>
          <button type="button" className={btnGhost} onClick={() => setDeductionCheckOpen(true)}><ClipboardCheck size={13} /> Check deductions</button>
        </div>
      </div>

      {s && s.total === 0 ? (
        <div className={cardCls}><EmptyRow icon={FileText} title="No payslips for these filters" /></div>
      ) : s && (
        <div className={`grid grid-cols-1 gap-4 xl:grid-cols-2 ${loading ? "opacity-60" : ""}`}>
          <ChartCard title="Monthly payslip generation" description="Payslips per pay month (last 12 months shown).">
            <ResponsiveContainer width="100%" height={240}>
              <BarChart data={byMonth}>
                <CartesianGrid strokeDasharray="3 3" stroke="currentColor" strokeOpacity={0.1} />
                <XAxis dataKey="month" tick={{ fontSize: 11 }} /><YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                <Tooltip cursor={{ fill: "rgba(148, 163, 184, 0.15)" }} content={<ChartTooltip />} /><Bar dataKey="payslips" name="Payslips" fill="#3b82f6" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </ChartCard>

          <ChartCard title="Status distribution" description="Where payslips are in the run lifecycle. Email delivery status arrives in phase 4.">
            <ResponsiveContainer width="100%" height={240}>
              <PieChart>
                <Pie data={byStatus} dataKey="value" nameKey="name" innerRadius={55} outerRadius={90} paddingAngle={2}>
                  {byStatus.map((x) => <Cell key={x.name} fill={PIE_COLORS[x.name]} />)}
                </Pie>
                <Tooltip cursor={{ fill: "rgba(148, 163, 184, 0.15)" }} content={<ChartTooltip />} /><Legend wrapperStyle={{ fontSize: 11 }} />
              </PieChart>
            </ResponsiveContainer>
          </ChartCard>

          <ChartCard title="Department-wise payslips" description="Payslips per department (published in green).">
            <ResponsiveContainer width="100%" height={Math.max(200, byDepartment.length * 34)}>
              <BarChart data={byDepartment} layout="vertical" margin={{ left: 20 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="currentColor" strokeOpacity={0.1} />
                <XAxis type="number" allowDecimals={false} tick={{ fontSize: 11 }} />
                <YAxis type="category" dataKey="department" width={110} tick={{ fontSize: 11 }} />
                <Tooltip cursor={{ fill: "rgba(148, 163, 184, 0.15)" }} content={<ChartTooltip />} /><Legend wrapperStyle={{ fontSize: 11 }} />
                <Bar dataKey="payslips" name="Payslips" fill="#6366f1" radius={[0, 6, 6, 0]} />
                <Bar dataKey="published" name="Published" fill="#10b981" radius={[0, 6, 6, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </ChartCard>

          <ChartCard title="Monthly gross vs net salary"
            description={moneyCurrency ? `${moneyCountry} — totals in ${moneyCurrency}.` : "Several countries are shown — choose a jurisdiction to compare amounts."}>
            {moneyCurrency ? (
              <ResponsiveContainer width="100%" height={240}>
                <BarChart data={byMonth}>
                  <CartesianGrid strokeDasharray="3 3" stroke="currentColor" strokeOpacity={0.1} />
                  <XAxis dataKey="month" tick={{ fontSize: 11 }} />
                  <YAxis tick={{ fontSize: 11 }} width={80} tickFormatter={(v) => formatCurrency(v, moneyCurrency)} />
                  <Tooltip cursor={{ fill: "rgba(148, 163, 184, 0.15)" }} content={<ChartTooltip formatter={(v) => formatCurrency(v, moneyCurrency)} />} /><Legend wrapperStyle={{ fontSize: 11 }} />
                  <Bar dataKey="gross" name="Gross" fill="#0ea5e9" radius={[6, 6, 0, 0]} />
                  <Bar dataKey="net" name="Net" fill="#10b981" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            ) : (
              <EmptyRow icon={AlertCircle} title="Amounts are in different currencies" text="They are never added together." />
            )}
          </ChartCard>

          <ChartCard title="Jurisdiction-wise summary" description="Each row in its own currency." wide>
            <div className="overflow-x-auto">
              <table className="w-full text-[12px]">
                <thead>
                  <tr className="border-b border-border text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">
                    <th className="px-3 py-2">Jurisdiction</th><th className="px-3 py-2">Currency</th><th className="px-3 py-2 text-right">Payslips</th>
                    <th className="px-3 py-2 text-right">Published</th><th className="px-3 py-2 text-right">Gross</th><th className="px-3 py-2 text-right">Net</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/50">
                  {(s.byCountry || []).map((c) => {
                    const cur = currencyOf({ country: c.country });
                    return (
                      <tr key={c.country}>
                        <td className="px-3 py-2 font-semibold text-foreground">{c.country}</td>
                        <td className="px-3 py-2 text-foreground-muted">{cur}</td>
                        <td className="px-3 py-2 text-right">{c.payslips}</td>
                        <td className="px-3 py-2 text-right">{c.published}</td>
                        <td className="px-3 py-2 text-right">{formatCurrency(c.gross, cur)}</td>
                        <td className="px-3 py-2 text-right font-semibold">{formatCurrency(c.net, cur)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </ChartCard>
        </div>
      )}
      {deductionCheckOpen && <DeductionCheckDialog onClose={() => setDeductionCheckOpen(false)} />}
    </div>
  );
}

function Filter({ label, value, onChange, options, format = (v) => v }) {
  return (
    <label className="flex flex-col gap-1">
      <span className="text-[10px] font-bold uppercase tracking-wider text-foreground-muted">{label}</span>
      <select value={value} onChange={(e) => onChange(e.target.value)} className={selectCls} aria-label={label}>
        <option value="">All</option>
        {options.map((o) => <option key={o} value={o}>{format(o)}</option>)}
      </select>
    </label>
  );
}

function ChartCard({ title, description, children, wide }) {
  return (
    <div className={`${cardCls} p-5 ${wide ? "xl:col-span-2" : ""}`}>
      <p className="text-[13px] font-bold text-foreground">{title}</p>
      {description && <p className="mb-3 text-[11px] text-foreground-muted">{description}</p>}
      {children}
    </div>
  );
}
