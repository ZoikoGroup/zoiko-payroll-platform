// Super Admin entitlement matrix. Fails when the page stops reading the all-plans endpoint, can print a raw 0 for a
// "no", drops the Enterprise/order-form handling, or shows a cell as colour only. Wiring check; the cell semantics are
// covered by backend/tests/test_batchA7_entitlement_matrix.py.
import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = join(resolve(dirname(fileURLToPath(import.meta.url)), ".."), "src");
const read = (p) => readFileSync(join(SRC, p), "utf-8").replace(/\r\n/g, "\n");
const failures = [];
const need = (name, cond) => { if (!cond) failures.push(name); };

const svc = read("service/commandCenterService.js");
need("service reads the super-admin matrix", /entitlement-matrix/.test(svc));

const page = read("pages/SuperAdmin/PlansEntitlementsPage.jsx");
need("page loads the matrix", /getEntitlementMatrix\(\)/.test(page));
need("page no longer feeds the matrix from the public published-only list", !/listPublishedPlans/.test(page));
need("'no' renders a cross with a text alternative", /state === "no"[\s\S]{0,200}aria-label="Not included"/.test(page));
need("'yes' renders a tick with a text alternative", /state === "yes"[\s\S]{0,200}aria-label="Included"/.test(page));
need("unlimited is spelled out", />Unlimited</.test(page));
need("n/a dash explains itself via the order form", /Set per customer in the order form/.test(page));
need("draft/retired/order-form statuses are filterable", /"DRAFT"[\s\S]*"RETIRED"[\s\S]*"ORDER_FORM"/.test(page));
need("non-published columns are greyed", /opacity-60/.test(page));
need("raw limit value is only printed for caps", /\{cell\.value\}/.test(page) && !/\{val\}/.test(page));

if (failures.length) { console.error("entitlement-matrix-validation FAILED:\n - " + failures.join("\n - ")); process.exit(1); }
console.log("entitlement-matrix-validation OK");
