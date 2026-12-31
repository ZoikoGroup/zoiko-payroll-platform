// Run preview in batches (2026-12-03).
//
// POST /runs/preview calculates every selected employee in ONE request. A
// 449-employee German run (wage-tax PAP per employee) ran past the 120 s
// proxy timeout and reached the browser as "Failed to fetch" — no figures at
// all. The wizard now previews PREVIEW_BATCH_SIZE employees per request, one
// after another, and merges the answers into the same shape a single
// response has, so the Calculate step renders exactly as before.

export const PREVIEW_BATCH_SIZE = 50;

const TOTAL_KEYS = ["count", "totalGross", "totalTax", "totalContributions", "totalNet"];

export function chunkIds(ids, size = PREVIEW_BATCH_SIZE) {
  const list = Array.isArray(ids) ? ids : [];
  const out = [];
  for (let i = 0; i < list.length; i += size) out.push(list.slice(i, i + size));
  return out;
}

const addTotals = (into, from) => {
  for (const key of TOTAL_KEYS) into[key] = (into[key] || 0) + (Number(from?.[key]) || 0);
  return into;
};

// Merge preview responses (each { employees, totals, totalsByCountry,
// calculationMode, ... }) into one. Money is summed per key; per-country rows
// are summed by country in first-seen order; employees are concatenated.
export function mergePreviewResults(parts) {
  const valid = (parts || []).filter(Boolean);
  if (valid.length === 0) return null;
  const merged = {
    ...valid[0],
    employees: [],
    totals: Object.fromEntries(TOTAL_KEYS.map((k) => [k, 0])),
    totalsByCountry: [],
  };
  const byCountry = new Map();
  // blockedSummary ([{code, count, message}], most frequent first): counts are
  // added up per reason code across batches, then re-sorted the same way.
  const blockedByCode = new Map();
  for (const part of valid) {
    for (const g of part.blockedSummary || []) {
      const prev = blockedByCode.get(g.code);
      blockedByCode.set(g.code, prev ? { ...prev, count: prev.count + (Number(g.count) || 0) } : { ...g, count: Number(g.count) || 0 });
    }
  }
  if (valid.some((p) => Array.isArray(p.blockedSummary))) {
    merged.blockedSummary = [...blockedByCode.values()]
      .sort((a, b) => (b.count - a.count) || String(a.code).localeCompare(String(b.code)));
  }
  for (const part of valid) {
    merged.employees.push(...(part.employees || []));
    addTotals(merged.totals, part.totals);
    if (part.totals && part.totals.blockedCount !== undefined) {
      merged.totals.blockedCount = (merged.totals.blockedCount || 0) + (Number(part.totals.blockedCount) || 0);
    }
    for (const row of part.totalsByCountry || []) {
      if (!byCountry.has(row.country)) {
        const fresh = { ...row, ...Object.fromEntries(TOTAL_KEYS.map((k) => [k, 0])) };
        byCountry.set(row.country, fresh);
        merged.totalsByCountry.push(fresh);
      }
      addTotals(byCountry.get(row.country), row);
    }
  }
  return merged;
}

// Preview `ids` in batches through `fetchBatch(batchIds)` (one request each,
// in order). onBatchStart(batchIds) before each request; onProgress(done,
// total, soFar) after every batch, where soFar is the merged result of the
// batches finished so far (null while none has worked) with their
// `failedBatches`, so the screen can fill in rows as they arrive. A failed
// batch never discards the batches that worked: the result carries
// `failedBatches` ([{ ids, message }]) and the merged data of the rest; it
// throws only when EVERY batch failed (so a whole-preview refusal still
// reaches the caller).
export async function previewInBatches(fetchBatch, ids, { size = PREVIEW_BATCH_SIZE, onProgress, onBatchStart } = {}) {
  const batches = chunkIds(ids, size);
  const parts = [];
  const failedBatches = [];
  let lastError = null;
  let done = 0;
  for (const batch of batches) {
    onBatchStart?.(batch);
    try {
      parts.push(await fetchBatch(batch));
    } catch (err) {
      lastError = err;
      failedBatches.push({ ids: batch, message: err?.message || "The calculation request failed." });
    }
    done += batch.length;
    if (onProgress) {
      const soFar = mergePreviewResults(parts);
      onProgress(done, Array.isArray(ids) ? ids.length : 0, soFar ? { ...soFar, failedBatches: [...failedBatches] } : null);
    }
  }
  if (parts.length === 0 && lastError) throw lastError;
  const merged = mergePreviewResults(parts);
  return merged ? { ...merged, failedBatches } : null;
}
