// The one text-search rule for every search box in the app. The server applies
// the same rule to server-side searches (backend app/core/search.py).
//
// - upper/lower case, full-width/half-width letters and spacing don't matter
// - every typed word must be found, in any order ("takahashi aoi" finds
//   "Aoi Takahashi"), each one as a plain part of any searched field
// - special characters are ordinary text (nothing is treated as a pattern)
// - an empty search matches everything

export function normalizeSearch(text) {
  return String(text ?? "").normalize("NFKC").toLowerCase().replace(/\s+/g, " ").trim();
}

export function searchWords(query) {
  const text = normalizeSearch(query);
  return text ? text.split(" ") : [];
}

// `fields` is one value or an array of values; empty ones are ignored.
export function matchesSearch(query, fields) {
  const words = searchWords(query);
  if (words.length === 0) return true;
  const haystack = [fields].flat().filter((v) => v != null && v !== "").map(normalizeSearch);
  return words.every((word) => haystack.some((value) => value.includes(word)));
}

// What an employee is found by, whichever spelling the row uses.
export function employeeSearchFields(employee) {
  const e = employee || {};
  return [
    e.name, e.employeeName, e.firstName, e.lastName,
    e.employeeCode, e.email, e.department, e.designation,
  ];
}
