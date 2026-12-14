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
console.log("attendance employee-select validation passed");
