// Multi-organization sign-in (one email, one account per organization). Fails when the sign-in page stops handling
// the choose-organization step, a selection token could reach a server log (query string), switching stops ending the
// old session or stops reloading the whole app, or the switcher shows without the server's multi_org_enabled flag.
import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = join(resolve(dirname(fileURLToPath(import.meta.url)), ".."), "src");
const read = (p) => readFileSync(join(SRC, p), "utf-8").replace(/\r\n/g, "\n");
const failures = [];
const need = (name, cond) => { if (!cond) failures.push(name); };

const login = read("pages/LoginPage.jsx");
need("login handles organization_selection_required", /data\.organization_selection_required/.test(login));
need("login reads selection_token from the URL fragment only", /window\.location\.hash[\s\S]*selection_token/.test(login)
  && !/location\.search[^\n]*selection_token/.test(login));
need("login drops the selection token from the address bar", /hash\.includes\("selection_token="\)[\s\S]*replaceState/.test(login));
need("login renders OrganizationPickerStep", /<OrganizationPickerStep/.test(login));

const picker = read("components/auth/OrganizationPickerStep.jsx");
need("picker posts the choice to /api/auth/select-organization", /\/api\/auth\/select-organization/.test(picker)
  && /selectionToken, organizationId/.test(picker));
need("picker lists via organization-choices without using the token", /\/api\/auth\/organization-choices/.test(picker));

const switcher = read("components/OrganizationSwitcher.jsx");
need("switcher hidden unless the server enables multi-org", /!state\?\.multi_org_enabled/.test(switcher));
need("switch sends the refresh token so the old session ends", /refreshToken: getRefreshToken\(\)/.test(switcher));
need("switch reloads the whole app (no data from the old organization stays)", /window\.location\.assign\(homeFor/.test(switcher));
need("switch needing MFA clears the session and finishes on the sign-in page",
  /clearSession\(\);[\s\S]*\/login#\$\{fragment/.test(switcher));
need("create posts to /api/auth/organizations", /"\/api\/auth\/organizations", \{\s*method: "POST"/.test(switcher));

need("create form shows the country's tax-ID fields (same as sign-up)", /getJurisdictionTaxFields\(country\)/.test(switcher)
  && /taxFields\.map\(\(field\)/.test(switcher));
need("create form sends tax_identifiers and checks their format first", /tax_identifiers: hasTaxIdentifiers/.test(switcher)
  && /validateJurisdictionTaxIds\(country, taxIds\)/.test(switcher));
need("create form blocks submit until required IDs are filled", /missingRequired/.test(switcher));

const shell = read("components/PayrollShell.jsx");
need("tenant header shows the switcher", /<OrganizationSwitcher \/>/.test(shell));

if (failures.length) { console.error("multi-org-ui validation FAILED:\n - " + failures.join("\n - ")); process.exit(1); }
console.log("multi-org-ui validation passed");
