"""
scripts/export_billing_documents.py
-------------------------------------
Export every Zoiko-issued billing document (billing_documents with a stored
PDF) to a folder, plus an index.csv. READ-ONLY: nothing in the database
changes. Run it before downgrading migration d304f3ca7228, which drops the
table that holds these PDFs (docs/billing/ROLLBACK_PLAN.md).

Usage (from backend/):
    python -m scripts.export_billing_documents --out <folder>

It prints the database it is connected to first.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
from pathlib import Path


def export(db, out: Path) -> int:
    from app.modules.billing.models import BillingDocument

    out.mkdir(parents=True, exist_ok=True)
    count = 0
    with (out / "index.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["id", "organization_id", "kind", "number", "currency", "total", "issued_at", "status",
                         "file", "sha256", "sha256_matches"])
        for doc in db.query(BillingDocument).filter(BillingDocument.pdf_bytes.isnot(None)).order_by(BillingDocument.id):
            name = f"{doc.number or f'document-{doc.id}'}.pdf"
            (out / name).write_bytes(doc.pdf_bytes)
            digest = hashlib.sha256(doc.pdf_bytes).hexdigest()
            writer.writerow([doc.id, doc.organization_id, doc.kind, doc.number, doc.currency, doc.total,
                             doc.issued_at.isoformat() if doc.issued_at else "", doc.status, name, digest,
                             digest == doc.pdf_sha256])
            count += 1
    return count


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Export Zoiko-issued billing document PDFs (read-only).")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)

    from app.database import SessionLocal, engine

    print(f"Connected database: driver={engine.url.drivername} host={engine.url.host} database={engine.url.database}")
    db = SessionLocal()
    try:
        count = export(db, Path(args.out))
        db.rollback()
        print(f"Exported {count} document(s) to {args.out} (see index.csv).")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
