import { useEffect, useState } from "react";
import { getJpTestPack, listAllOrganizationsBrief, listTestOrganizations, loadJpTestPack, setTestOrganizationFlag } from "../../../service/superAdminService";
import { inputClass, labelClass } from "../constants";
import { ErrorNote } from "../new_zealand/nzShared";
import { card, useLoad } from "./jpFormat";
import { matchesSearch } from "../../../utils/search";
import { useSearchInput } from "../../../utils/useSearchInput";

// Japan TEST mode (Super Admin). Two things, both audited:
//  1. the synthetic TEST pack (JP-TEST-SYNTHETIC): preview what a load writes, then load it. Test organizations only can ever use it.
//  2. which organizations are test organizations (organizations.is_test_org). Only a flagged organization can use the test pack or the
//     test-data filler; every real organization keeps all its Japan blocks.

const danger = "rounded-lg border border-error/40 bg-error/10 p-3 text-[12px] text-foreground-secondary";

function TestPackSection() {
  const [tick, setTick] = useState(0);
  const [info, setInfo] = useState(null);
  const [reason, setReason] = useState("");
  const [state, setState] = useState({ busy: false, error: null, done: null });
  useEffect(() => {
    let ignore = false;
    getJpTestPack().then((d) => { if (!ignore) setInfo(d); }).catch((e) => { if (!ignore) setState({ busy: false, error: e.message, done: null }); });
    return () => { ignore = true; };
  }, [tick]);
  const load = async () => {
    setState({ busy: true, error: null, done: null });
    try {
      const out = await loadJpTestPack(reason);
      setState({ busy: false, error: null, done: `Test pack ${out.created ? "created" : "refreshed"}: ${out.scalars} parameter rows and ${out.slabs} table rows.` });
      setReason("");
      setTick((t) => t + 1);
    } catch (e) {
      setState({ busy: false, error: e.message || "Refused.", done: null });
    }
  };
  return (
    <section className={card} data-testid="jp-test-pack">
      <h3 className="text-[14px] font-semibold text-foreground">TEST pack (synthetic values)</h3>
      <p className="mb-2 text-[12px] text-foreground-muted">
        JP-TEST-SYNTHETIC, 2026-01-01 to 2027-12-31. Values the specification gives are labelled with their section; everything else is a placeholder labelled
        &quot;TEST - not statutory&quot;. Only organizations flagged as test organizations can use it; it is invisible to every other organization.
      </p>
      {info && (
        <div className="text-[12px] text-foreground" role="status">
          <p className="font-semibold">
            State: {info.state === "ABSENT" ? "not loaded" : info.state === "PRESENT" ? "loaded" : "BLOCKED"}. A load would {info.wouldDo} the pack:
            {" "}{info.scalarRows} parameter rows, {info.tableRows} table rows.
          </p>
          {info.refusal && <p className="text-error">{info.refusal}</p>}
          <details className="mt-1">
            <summary className="cursor-pointer text-foreground-muted">Preview: everything a load writes</summary>
            <pre className="mt-1 max-h-64 overflow-auto rounded bg-surface-muted p-2 text-[11px]">{info.lines.join("\n")}</pre>
          </details>
        </div>
      )}
      <ErrorNote error={state.error} />
      {state.done && <p role="status" className="mt-1 text-[12px] text-success">{state.done}</p>}
      <div className={`${danger} mt-2`}>Loading writes synthetic data into this environment. It never touches a real pack, and repeating it only refreshes the test pack.</div>
      <label className={`${labelClass} mt-2`}>Reason (audited)
        <input className={inputClass} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Japan test organization walkthrough" />
      </label>
      <button type="button" className="mt-2 rounded-lg bg-primary px-3 py-1.5 text-[12px] font-semibold text-white disabled:opacity-40"
        disabled={state.busy || !info || info.state === "BLOCKED" || reason.trim().length < 5} onClick={load}>
        {info?.state === "PRESENT" ? "Refresh TEST pack" : "Load TEST pack"}
      </button>
    </section>
  );
}

function TestOrganizationsSection() {
  const [orgs] = useLoad(() => listAllOrganizationsBrief().then((r) => r?.organizations || r?.items || []));
  const [flagged, , , reloadFlags] = useLoad(listTestOrganizations);
  const [search, setSearch, query] = useSearchInput();
  const [reasons, setReasons] = useState({});
  const [state, setState] = useState({ busy: false, error: null, done: null });
  const flaggedIds = new Set((flagged || []).map((o) => o.id));
  const name = (o) => o.organizationName || o.organization_name || o.name || `Organization ${o.id}`;
  const shown = (orgs || []).filter((o) => matchesSearch(query, name(o))).slice(0, 25);
  const toggle = async (org) => {
    const on = !flaggedIds.has(org.id);
    setState({ busy: true, error: null, done: null });
    try {
      await setTestOrganizationFlag(org.id, on, reasons[org.id] || "");
      setState({ busy: false, error: null, done: `${name(org)} is ${on ? "now" : "no longer"} a test organization.` });
      setReasons({ ...reasons, [org.id]: "" });
      reloadFlags();
    } catch (e) {
      setState({ busy: false, error: e.message || "Refused.", done: null });
    }
  };
  return (
    <section className={card} data-testid="jp-test-orgs">
      <h3 className="text-[14px] font-semibold text-foreground">Test organizations</h3>
      <p className="mb-2 text-[12px] text-foreground-muted">
        A test organization can use the TEST pack and the test-data filler. Never flag a real customer: its payroll would then calculate from synthetic values.
        Each change needs a reason and is audited.
      </p>
      <p className="text-[12px] text-foreground">Currently flagged: {(flagged || []).length ? (flagged || []).map((o) => o.organizationName).join(", ") : "none"}</p>
      <ErrorNote error={state.error} />
      {state.done && <p role="status" className="mt-1 text-[12px] text-success">{state.done}</p>}
      <label className={`${labelClass} mt-2`}>Find an organization
        <input className={inputClass} value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Name" />
      </label>
      <ul className="mt-2 space-y-1">
        {shown.map((o) => (
          <li key={o.id} className="flex flex-wrap items-center gap-2 text-[12px]">
            <span className="min-w-[10rem] font-medium text-foreground">{name(o)}</span>
            <span className="text-foreground-muted">{flaggedIds.has(o.id) ? "TEST organization" : "real"}</span>
            <input className={inputClass} aria-label={`Reason for ${name(o)}`} placeholder="Reason (5+ characters)" value={reasons[o.id] || ""}
              onChange={(e) => setReasons({ ...reasons, [o.id]: e.target.value })} />
            <button type="button" className="rounded-lg border border-border px-3 py-1 font-semibold text-foreground disabled:opacity-40"
              disabled={state.busy || (reasons[o.id] || "").trim().length < 5} onClick={() => toggle(o)}>
              {flaggedIds.has(o.id) ? "Unmark as test" : "Mark as test"}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function JPTestModePanel() {
  return (
    <div className="space-y-4" data-testid="jp-test-mode">
      <TestPackSection />
      <TestOrganizationsSection />
    </div>
  );
}
