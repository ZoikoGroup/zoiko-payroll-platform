// G1: "Set by <Super Admin> on <date>" under every Super Admin billing setting. Renders nothing until it has been set.
export default function SetByLine({ setBy }) {
  if (!setBy?.by) return null;
  const when = setBy.at ? new Date(setBy.at).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "";
  return <p className="text-xs text-foreground-muted">Set by {setBy.by}{when ? ` on ${when}` : ""}</p>;
}
