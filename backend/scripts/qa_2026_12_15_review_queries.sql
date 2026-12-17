-- READ-ONLY queries for the QA 2026-12-15 follow-ups. Nothing here writes. Run against the sandbox / production
-- replica by someone with that access; paste the results back for manual review.

-- ── 1. Payslip 1060: what is in Total Deductions that the payslip did not list? ───────────────────────────────────
-- total_deductions = attendance_deduction (LOP) + every statutory component. "unlisted" is what the old screen hid.
SELECT id, organization_id, employee_name, country_code,
       gross_pay, total_deductions, net_pay,
       pf, esi, professional_tax, employee_lwf, tds, attendance_deduction, payable_days, total_working_days,
       (total_deductions - (COALESCE(pf,0) + COALESCE(esi,0) + COALESCE(professional_tax,0) + COALESCE(tds,0)))
           AS unlisted_before_fix,
       (total_deductions - (COALESCE(pf,0) + COALESCE(esi,0) + COALESCE(professional_tax,0) + COALESCE(tds,0)
                            + COALESCE(employee_lwf,0) + COALESCE(attendance_deduction,0)))
           AS still_unexplained_after_fix      -- 0.00 means LOP and/or LWF is the whole gap
FROM payslip_items
WHERE id = 1060;

-- Same check for EVERY payslip (how widespread was the hidden component?). Rows listed = affected payslips.
SELECT organization_id, COUNT(*) AS payslips_affected, SUM(COALESCE(attendance_deduction,0)) AS lop_hidden,
       SUM(COALESCE(employee_lwf,0)) AS lwf_hidden,
       SUM(CASE WHEN ABS(total_deductions - (COALESCE(pf,0)+COALESCE(esi,0)+COALESCE(professional_tax,0)+COALESCE(tds,0)
            +COALESCE(employee_lwf,0)+COALESCE(attendance_deduction,0)+COALESCE(social_security,0)+COALESCE(medicare,0)
            +COALESCE(ni_employee,0)+COALESCE(employee_pension,0)+COALESCE(study_loan_deduction,0)
            +COALESCE(postgrad_loan_deduction,0)+COALESCE(church_tax,0)+COALESCE(cpp2,0)
            +COALESCE(state_disability_insurance,0)+COALESCE(state_program_deductions,0))) > 0.01 THEN 1 ELSE 0 END)
         AS other_gap_payslips        -- statutory-column gaps that only a country snapshot explains (PL/MY/IE/FR/...)
FROM payslip_items
WHERE COALESCE(attendance_deduction,0) > 0 OR COALESCE(employee_lwf,0) > 0
GROUP BY organization_id ORDER BY payslips_affected DESC;

-- ── 2. Bug 46: plan changes that were applied without payment ─────────────────────────────────────────────────────
-- Self-service plan changes made BEFORE fix 2ab75651 went live (set :cutover to that deploy's timestamp). Before the
-- fix the price swap was prorated onto the NEXT invoice instead of charged now; check each org's next invoice.
SELECT e.organization_id, o.organization_name, e.created_at AS changed_at,
       e.payload->>'from_plan_version_id' AS from_version, e.payload->>'to_plan_version_id' AS to_version,
       e.payload->>'stripe_subscription_id' AS stripe_subscription_id
FROM billing_commercial_audit_events e JOIN organizations o ON o.id = e.organization_id
WHERE e.event_type = 'SELF_SERVICE_PLAN_CHANGED'
  AND COALESCE(e.payload->>'scheduled_only', 'false') <> 'true'
  AND e.created_at < :cutover
ORDER BY e.created_at;
-- Then, per stripe_subscription_id above, in Stripe (test or live as appropriate): Invoices filtered by that
-- subscription with billing_reason = 'subscription_update' (or the next 'subscription_cycle' invoice carrying the
-- proration lines). Paid -> nothing to do; none / unpaid -> the org was upgraded without paying: manual review.

-- ── 3. Bug 44: organizations whose country was changed after creation ─────────────────────────────────────────────
-- There is NO audit record of a self-service country change (PUT /organizations/me never wrote one), so the change
-- itself cannot be listed. These are the organizations whose registered country no longer matches the country their
-- statutory set-up was built for: candidates for manual review.
SELECT o.id, o.organization_code, o.organization_name, o.country AS registered_country, o.currency,
       STRING_AGG(oj.country_code || CASE WHEN oj.is_primary THEN '*' ELSE '' END, ', ') AS entitled_countries
FROM organizations o
LEFT JOIN organization_jurisdictions oj ON oj.organization_id = o.id AND oj.status = 'ACTIVE'
GROUP BY o.id
HAVING COUNT(oj.id) > 0
   AND NOT BOOL_OR(oj.is_primary AND UPPER(oj.country_code) = (
         SELECT code FROM (VALUES ('INDIA','IN'),('UNITED STATES','US'),('UNITED KINGDOM','UK'),('AUSTRALIA','AU'),
              ('GERMANY','DE'),('CANADA','CA'),('FRANCE','FR'),('SINGAPORE','SG'),('HONG KONG','HK'),('MEXICO','MX'),
              ('BELGIUM','BE'),('NETHERLANDS','NL'),('SWITZERLAND','CH'),('IRELAND','IE'),('JAPAN','JP'),
              ('UNITED ARAB EMIRATES','AE'),('SPAIN','ES'),('SOUTH AFRICA','ZA'),('SAUDI ARABIA','SA')) AS m(name, code)
         WHERE m.name = UPPER(TRIM(o.country))))
ORDER BY o.id;
-- (Super Admin changes do leave a trail: communication_events with event_type = 'organizations.details_changed'.)
SELECT organization_id, created_at, recipient_email, outcome
FROM communication_events WHERE event_type = 'organizations.details_changed' ORDER BY created_at DESC;
