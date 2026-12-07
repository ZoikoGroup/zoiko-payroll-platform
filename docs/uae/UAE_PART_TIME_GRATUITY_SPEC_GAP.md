# UAE part-time expatriate end-of-service gratuity: spec gap (needs compliance sign-off)

Status: **NOT IMPLEMENTED on purpose.** No engine change has been made. Waiting for compliance to confirm the legal source.

## What the platform does today

- `backend/app/modules/payroll/engine/countries/uae.py` (`_end_of_service`, ~line 125): an EXPATRIATE with `work_pattern = PART_TIME`
  (or an employment type containing "PART") is blocked with `AE_PART_TIME_EOS_NOT_SUPPORTED`:
  "part-time end-of-service gratuity has no formula in ZP-AE-ENG-001; add the formula to the pack before running this employee."
- `readiness.py`, requirement `ae.employee.part_time_eos` (category SPEC): the readiness panel shows it as a spec gap that nothing entered in the UI can fix.
- `docs/uae/UAE_GAPS_AND_DECISIONS.md`, decision **D9**: "Part-time gratuity is likewise blocked." (a recorded product decision, not an oversight).
- ZP-AE-ENG-001 §9 (traditional gratuity) is written for full-time workers only: `engine/jurisdictions/uae/gratuity.py` has no hours or part-time input.

So there is no rule in the spec to implement. Inventing one would be inventing a statutory value, so coding stops here.

## What UAE law is understood to require (UNVERIFIED, for compliance to confirm)

I could **not** retrieve and quote the official text of the article. The points below come from secondary summaries and from the
government portal's description, not from the legal text itself. **Do not implement from this note until compliance has read the
primary source and confirmed or corrected it.**

1. Source to check: Federal Decree-Law No. 33 of 2021 (Regulation of Labour Relations) and its Executive Regulation, Cabinet
   Resolution No. 1 of 2022. The part-time provision is understood to be in the Executive Regulation (reported as **Article 30**, clause 2),
   and the base gratuity rule is in Decree-Law 33/2021 (reported as **Article 51**). Article numbers are NOT confirmed.
2. Understood content: a part-time worker is entitled to gratuity only after at least **one continuous year** of service; the amount is the
   full-time entitlement multiplied by a **percentage = the part-timer's hours worked / the hours of a full-time worker in a comparable
   role with the same employer** (reported as hours-based, not days-based).
3. Full-time base (already in the pack): 21 days of basic wage per year for the first five years, 30 days for each further year, total
   capped at two years' wage.

## Questions compliance must answer before any code

1. Exact article number(s) and verbatim wording (Arabic and the official English translation) for part-time gratuity.
2. Which hours: contractual hours, or actual hours worked over the whole service period? Do hours change over time (a worker moving
   from full to part time) and is the percentage applied per period of service?
3. What is "the hours of a full-time worker": the same employer's comparable role, or the statutory 8h/48h week? Where does the platform
   read it (the employee's monthly working hours exist for some countries; AE has no such field today)?
4. Is the one-year minimum a hard cut-off (below 1 year = 0) and does it use continuous service as in the full-time rule?
5. Does the cap (two years' wage) apply to the pro-rated amount or before pro-rating?
6. Rounding.

## Plan once the source is confirmed

- Add the part-time percentage inputs (hours) as employee facts and pack rows (named after the source article); no hardcoded values.
- Pro-rate in `gratuity.py` exactly as the source says; remove the `PART_TIME_EOS_NOT_SUPPORTED` block only for cases the source covers.
- Update ZP-AE-ENG-001 §9, decision D9, the readiness requirement and tests: part-timers with 1, 3 and 5+ years of service, and a
  full-timer unchanged.

## Sources read (secondary, not authoritative)

- UAE government portal: "End of service benefits for workers in the private sector" (government.ae)
- Cabinet Resolution No. 1 of 2022 (Executive Regulations), published at uaelegislation.gov.ae
- Gulf News / Khaleej Times explainers on part-time gratuity
