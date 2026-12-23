import { lazy } from "react";
import { Loader2 } from "lucide-react";

// Pages are loaded on first visit (one small file each) instead of shipping
// every page in the first download. lazyPage(() => import("./X")) for a
// default export; lazyPage(() => import("./Group"), "XPage") for a named one.
//
// After a deploy, a tab opened on the old version may ask for a page file that
// no longer exists. The page then reloads ONCE to pick up the new version;
// if it fails again soon after, the error goes to the page's error boundary.
const RELOAD_KEY = "zoiko_chunk_reload_at";
const RELOAD_WINDOW_MS = 60_000;
const CHUNK_ERROR = /dynamically imported module|Importing a module script failed|Failed to fetch|error loading dynamically/i;

function reloadOnceForNewVersion(error) {
  if (!CHUNK_ERROR.test(String(error?.message || error))) return false;
  try {
    const last = Number(sessionStorage.getItem(RELOAD_KEY) || 0);
    if (Date.now() - last < RELOAD_WINDOW_MS) return false;
    sessionStorage.setItem(RELOAD_KEY, String(Date.now()));
  } catch {
    return false;
  }
  window.location.reload();
  return true;
}

export function lazyPage(loader, name) {
  return lazy(() => loader().then(
    (module) => (name ? { default: module[name] } : module),
    (error) => {
      if (reloadOnceForNewVersion(error)) return new Promise(() => {}); // the page is reloading
      throw error;
    },
  ));
}

export function PageLoading() {
  return (
    <div role="status" className="flex items-center justify-center gap-2 py-24 text-[13px] text-foreground-muted">
      <Loader2 size={16} className="animate-spin" aria-hidden="true" /> Loading…
    </div>
  );
}
