// The overtime rule that applies to the chosen employees, asked from the server once per country and employee category.
import { useEffect, useMemo, useState } from "react";
import { previewAttendance } from "../../../service/payrollService";

export function useOvertimeRules(employees, date, enabled) {
  const samples = useMemo(() => {
    const byRule = new Map();
    employees.forEach((e) => {
      const key = `${e.countryCode || ""}|${e.employmentType || ""}`;
      if (!byRule.has(key)) byRule.set(key, e.employeeId);
    });
    return [...byRule.values()].sort((a, b) => a - b).join(",");
  }, [employees]);
  const key = enabled && samples && date ? `${date}|${samples}` : "";
  const [answer, setAnswer] = useState({ key: "", groups: [], failed: false });

  useEffect(() => {
    if (!key) return undefined;
    let cancelled = false;
    const records = samples.split(",").map((id) => ({ employeeId: Number(id), date, status: "present" }));
    previewAttendance(records, { source: "manual" })
      .then((res) => {
        if (cancelled) return;
        setAnswer({ key, failed: false, groups: res.employees.map((e) => ({ country: e.rule.country, category: e.rule.category, standardDayMinutes: e.rule.standardDayMinutes,
          minimumMinutes: e.rule.minimumMinutes, overtime: e.rule.overtime })) });
      })
      .catch(() => { if (!cancelled) setAnswer({ key, groups: [], failed: true }); });
    return () => { cancelled = true; };
  }, [key, samples, date]);

  const ready = answer.key === key;
  return { groups: ready ? answer.groups : [], failed: ready && answer.failed, loading: !!key && !ready, asked: !!key };
}
