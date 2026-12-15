// Bulk Attendance employee multi-select rules (item 1).
import assert from "node:assert/strict";
import { selectableEmployees, filterEmployees, selectAllFiltered, toggleSelected, pruneSelection, selectedLabel } from "../src/modules/payroll/Attendance/employeeSelection.js";

const roster = [
  { employeeId: 1, name: "Asha Rao", employeeCode: "E001", department: "Ops", countryCode: "FR", employmentType: "Full-Time", employeeStatus: "Active" },
  { employeeId: 2, name: "Ben Ito", employeeCode: "E002", department: "Ops", countryCode: "JP", employmentType: "Part-Time", employeeStatus: "Active" },
  { employeeId: 3, name: "Cara Lee", employeeCode: "X900", department: "Fin", countryCode: "FR", employmentType: "Full-Time", employeeStatus: "Inactive" },
  { employeeId: 4, name: "Dev Rao", employeeCode: "E004", department: "Fin", countryCode: "FR", employmentType: "Full-Time", employeeStatus: "On Leave" },
];
const active = selectableEmployees(roster);
assert.deepEqual(active.map((e) => e.employeeId), [1, 2], "active only");
assert.deepEqual(filterEmployees(active, { query: "rao" }).map((e) => e.employeeId), [1]);
assert.deepEqual(filterEmployees(active, { query: "e002" }).map((e) => e.employeeId), [2], "search by code");
assert.deepEqual(filterEmployees(active, { country: "FR" }).map((e) => e.employeeId), [1]);
assert.deepEqual(filterEmployees(active, { department: "Ops", employmentType: "Part-Time" }).map((e) => e.employeeId), [2]);
let sel = selectAllFiltered([], filterEmployees(active, { department: "Ops" }));
assert.deepEqual(sel.sort(), [1, 2]);
sel = toggleSelected(sel, 1);
assert.deepEqual(sel, [2]);
assert.equal(selectedLabel(sel.length), "1 selected");
assert.deepEqual(pruneSelection([1, 2, 3], active), [1, 2], "inactive id dropped");

// ── The one search rule every search box uses (src/utils/search.js) ──
const { matchesSearch, employeeSearchFields } = await import("../src/utils/search.js");
const aoi = { name: "Aoi Takahashi", employeeCode: "JP-001", email: "aoi@example.test", department: "Engineering", designation: "Analyst" };
const finds = (q, person = aoi) => matchesSearch(q, employeeSearchFields(person));
for (const q of ["AOI TAKAHASHI", "aoi takahashi", "aOi tAKAhashi", "kahas", "takahashi aoi", "hashi ao", "  aoi    takahashi ",
  "jp-001", "AOI@EXAMPLE", "engineer aoi", "analyst", "\uff21\uff4f\uff49\u3000\uff34\uff41\uff4b\uff41", "", "   "]) {
  assert.equal(finds(q), true, `"${q}" finds Aoi Takahashi`);
}
for (const q of ["zzz", "takahashi nobody", "%", "_", "a.*i", "(", "\\", "["]) assert.equal(finds(q), false, `"${q}" finds nobody`);
assert.equal(finds("\u9ad8\u6a4b", { name: "\u9ad8\u6a4b \u8475" }), true, "Japanese name");
assert.equal(finds("100%_s", { name: "Ann 100%_Sure" }), true, "special characters are plain text");
assert.equal(finds("x", {}), false, "empty record");

console.log("attendance employee-select validation passed");
