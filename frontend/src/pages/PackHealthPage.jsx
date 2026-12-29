import { Link } from "react-router-dom";
import { Activity, ArrowLeft } from "lucide-react";
import PackHealthPanel from "../components/jurisdiction/PackHealthPanel";
import PackCompletenessPanel from "../components/jurisdiction/PackCompletenessPanel";

// Super Admin > Compliance > Pack Health (2026-12-29): the two read-only pack panels moved off the Compliance landing page so the
// country cards come first. Pack health = copied rows, overlapping Active packs, countries without an Active pack; Pack completeness
// = what a country's pack still lacks plus every country's pack window (year end). Nothing here changes a pack.
export default function PackHealthPage() {
  return (
    <div>
      <Link to="/super-admin/compliance" className="mb-2 flex items-center gap-1 text-xs font-semibold text-foreground-muted hover:text-foreground">
        <ArrowLeft size={14} /> Back to Compliance
      </Link>
      <div className="mb-6 flex items-center gap-2">
        <Activity size={20} className="text-primary" aria-hidden="true" />
        <div>
          <h1 className="text-2xl font-bold text-foreground">Pack Health</h1>
          <p className="text-sm text-foreground-muted mt-0.5">
            Problems in the tax packs, what each country's pack still needs, and which packs end soon. Read only: fix each item in the
            country's own Compliance workspace.
          </p>
        </div>
      </div>
      <PackHealthPanel />
      <PackCompletenessPanel />
    </div>
  );
}
