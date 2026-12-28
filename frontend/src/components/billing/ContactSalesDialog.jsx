import { useEffect, useState } from "react";
import { Check, Copy, ExternalLink, Mail } from "lucide-react";

import Modal from "../Modal";
import { SALES_EMAIL, salesGmailHref, salesMailtoHref } from "../../utils/contactSales";

// "Contact sales" pop-up: the address with Copy, Gmail in a new tab, and the email app.
// Every button does something visible, unlike a bare mailto: link.
export default function ContactSalesDialog({ onClose }) {
  const [copied, setCopied] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);

  useEffect(() => {
    function onKey(e) {
      if (e.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  async function copyEmail() {
    try {
      await navigator.clipboard.writeText(SALES_EMAIL);
      setCopied(true);
      setCopyFailed(false);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopyFailed(true);
    }
  }

  const button =
    "inline-flex items-center justify-center gap-2 rounded-lg px-3 py-2 text-sm font-semibold focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus-ring";

  return (
    <Modal title="Contact sales" onClose={onClose} maxWidth="max-w-md">
      <p className="text-sm text-foreground-muted">
        Tell us your countries and employee count, and we&apos;ll reply within 1 business day.
      </p>

      <div className="mt-4 flex items-center justify-between gap-2 rounded-lg border border-border bg-surface-muted px-3 py-2">
        <span className="truncate text-sm font-semibold text-foreground" data-testid="contact-sales-email">
          {SALES_EMAIL}
        </span>
        <button
          type="button"
          onClick={copyEmail}
          className={`${button} border border-border bg-surface text-foreground hover:bg-surface-muted`}
          aria-live="polite"
        >
          {copied ? <Check size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
      {copyFailed && (
        <p className="mt-2 text-xs text-foreground-muted" role="status">
          Couldn&apos;t copy automatically. Select the address above and copy it.
        </p>
      )}

      <div className="mt-4 flex flex-col gap-2 sm:flex-row">
        <a
          href={salesGmailHref()}
          target="_blank"
          rel="noopener noreferrer"
          className={`${button} flex-1 bg-primary text-white hover:opacity-90`}
        >
          <ExternalLink size={14} aria-hidden="true" /> Open in Gmail
        </a>
        <a
          href={salesMailtoHref()}
          className={`${button} flex-1 border border-border bg-surface text-foreground hover:bg-surface-muted`}
        >
          <Mail size={14} aria-hidden="true" /> Open email app
        </a>
      </div>
    </Modal>
  );
}
