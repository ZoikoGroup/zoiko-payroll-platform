// SIRET check (format only): 14 digits whose digits pass the Luhn test; La Poste (SIREN 356 000 000) is valid when the digit sum is a
// multiple of 5. Mirrors backend/app/modules/payroll/france_identifiers.py; the server re-checks. Plain JS so it can be tested under Node.
export function siretProblem(value) {
  const s = String(value ?? "").replace(/\s/g, "");
  if (!/^\d{14}$/.test(s)) return "SIRET must be exactly 14 digits (SIREN 9 + NIC 5).";
  if (s.startsWith("356000000")) {
    return [...s].reduce((a, c) => a + Number(c), 0) % 5 === 0 ? null : "SIRET failed the La Poste check (digit sum must be a multiple of 5).";
  }
  let total = 0;
  [...s].reverse().forEach((ch, i) => {
    let d = Number(ch);
    if (i % 2 === 1) { d *= 2; if (d > 9) d -= 9; }
    total += d;
  });
  return total % 10 === 0 ? null : "SIRET is not valid: its check digit fails the Luhn test. Check each digit against the INSEE / Kbis notice.";
}
