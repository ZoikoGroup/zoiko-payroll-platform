import React, { useEffect, useState } from "react";
import { Download, Loader2, X } from "lucide-react";
import { downloadBillingDocument, viewBillingDocument } from "../../service/commandCenterService";

// A2: "View" shows the document in the app (an embedded PDF) - it never downloads. Download is a separate button.
// `document` = { id, number }. Zoiko PDFs are stored at issue, so the second open is served from the browser cache.
export default function PdfPreviewModal({ document, onClose }) {
  const [url, setUrl] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let live = true;
    let created = null;
    viewBillingDocument(document)
      .then((u) => {
        if (!live) return;
        if (u && u.startsWith("blob:")) created = u;
        setUrl(u);
      })
      .catch((e) => live && setError(e.message || "This document has no PDF available."));
    return () => { live = false; if (created) URL.revokeObjectURL(created); };
  }, [document]);

  return (
    <div className="fixed inset-0 z-[70] flex items-center justify-center bg-black/50 p-4" role="dialog" aria-modal="true">
      <div className="flex h-[88vh] w-full max-w-4xl flex-col rounded-xl bg-surface shadow-lg">
        <div className="flex items-center justify-between border-b border-border px-4 py-3">
          <h3 className="text-sm font-semibold text-foreground">{document.number || `Document ${document.id}`}</h3>
          <div className="flex items-center gap-2">
            <button type="button" onClick={() => downloadBillingDocument(document).catch((e) => setError(e.message))}
              className="inline-flex items-center gap-1 rounded-lg border border-border px-2.5 py-1.5 text-xs font-medium text-foreground">
              <Download size={13} /> Download
            </button>
            <button type="button" onClick={onClose} aria-label="Close" className="text-foreground-muted"><X size={18} /></button>
          </div>
        </div>
        <div className="relative flex-1">
          {!url && !error && (
            <div className="absolute inset-0 flex items-center justify-center gap-2 text-sm text-foreground-muted">
              <Loader2 size={16} className="animate-spin" /> Loading PDF…
            </div>
          )}
          {error && <p className="p-6 text-sm text-error">{error}</p>}
          {url && <iframe title="PDF preview" src={url} className="h-full w-full rounded-b-xl" />}
        </div>
      </div>
    </div>
  );
}
