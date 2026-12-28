// One place for the sales contact used by "Contact sales" (Subscription page and the sign-up plan step).
// A mailto: link alone does nothing on a computer with no email app set up (common with browser webmail),
// so the dialog also offers Copy and a Gmail web compose link.
export const SALES_EMAIL = "sales@zoikogroup.com";
export const SALES_SUBJECT = "Zoiko Payroll Enterprise inquiry";

export function salesMailtoHref(email = SALES_EMAIL, subject = SALES_SUBJECT) {
  return `mailto:${email}?subject=${encodeURIComponent(subject)}`;
}

export function salesGmailHref(email = SALES_EMAIL, subject = SALES_SUBJECT) {
  const params = new URLSearchParams({ view: "cm", fs: "1", to: email, su: subject });
  return `https://mail.google.com/mail/?${params.toString()}`;
}
