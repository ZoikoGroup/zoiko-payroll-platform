import React, { useEffect, useId, useRef, useState } from "react";

// `reason` asks for a reason before Confirm is enabled; onConfirm receives it.
// `tone="neutral"` uses the primary colour for actions that are not deletions
// (Mark filed, Issue, Rebuild). Defaults keep the original delete dialog.
export default function ConfirmDialog({
  title, message, confirmLabel = "Delete", onConfirm, onClose, busy,
  reason = false, reasonLabel = "Reason", tone = "danger",
}) {
  const titleId = useId();
  const reasonId = useId();
  const [text, setText] = useState("");
  const focusRef = useRef(null);
  const needsText = reason && !text.trim();

  useEffect(() => { focusRef.current?.focus(); }, []);
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape" && !busy) onClose?.(); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [busy, onClose]);

  return (
    <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50 p-4">
      <div role="dialog" aria-modal="true" aria-labelledby={titleId} className="bg-surface rounded-xl shadow-lg w-full max-w-md p-6">
        <h3 id={titleId} className="text-lg font-semibold text-foreground">{title}</h3>
        {message && <p className="mt-2 text-sm text-foreground-secondary">{message}</p>}
        {reason && (
          <label htmlFor={reasonId} className="mt-4 block text-sm font-medium text-foreground">
            {reasonLabel}
            <textarea
              id={reasonId}
              ref={focusRef}
              value={text}
              onChange={(e) => setText(e.target.value)}
              rows={3}
              className="mt-1.5 w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-focus-ring"
            />
          </label>
        )}
        <div className="mt-6 flex justify-end gap-3">
          <button
            onClick={onClose}
            disabled={busy}
            className="px-4 py-2 rounded-lg text-sm font-medium text-foreground-secondary bg-surface-muted hover:bg-border-light disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            ref={reason ? undefined : focusRef}
            onClick={() => onConfirm?.(text.trim())}
            disabled={busy || needsText}
            className={`px-4 py-2 rounded-lg text-sm font-medium text-white disabled:opacity-50 ${
              tone === "neutral" ? "bg-primary hover:bg-primary-hover" : "bg-error hover:brightness-90"
            }`}
          >
            {busy ? "Working…" : confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
