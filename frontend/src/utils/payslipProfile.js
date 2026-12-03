// Per-country payslip wording for the on-screen payslip (QA BUG-004). Plain JS so
// scripts/payslip-profile-validation.mjs can run it under Node. Mirrors backend payslip_profile.py:
// India keeps its own wording; every other country gets the owner-specified labels and amount in words.
const isIndia = (country) => String(country || "IN").toUpperCase() === "IN";

// India: exactly what the screen has always shown. Everyone else: Basic Salary / Housing Allowance / Other Allowances.
export function earningLabels(country) {
  return isIndia(country)
    ? { basic: "Basic Pay", hra: "HRA", special: "Special Allowance" }
    : { basic: "Basic Salary", hra: "Housing Allowance", special: "Other Allowances" };
}

// [major singular, major plural, minor singular, minor plural]; minor is null where no minor unit is in use.
// One entry per line: tests/test_payslip_country_profile.py compares this table with the backend's CURRENCIES.
export const CURRENCY_WORDS = {
  INR: ["Indian Rupee", "Indian Rupees", "Paisa", "Paise"],
  USD: ["US Dollar", "US Dollars", "Cent", "Cents"],
  EUR: ["Euro", "Euros", "Cent", "Cents"],
  GBP: ["Pound Sterling", "Pounds Sterling", "Penny", "Pence"],
  CAD: ["Canadian Dollar", "Canadian Dollars", "Cent", "Cents"],
  AUD: ["Australian Dollar", "Australian Dollars", "Cent", "Cents"],
  BBD: ["Barbadian Dollar", "Barbadian Dollars", "Cent", "Cents"],
  KYD: ["Cayman Islands Dollar", "Cayman Islands Dollars", "Cent", "Cents"],
  DOP: ["Dominican Peso", "Dominican Pesos", "Centavo", "Centavos"],
  GYD: ["Guyanese Dollar", "Guyanese Dollars", "Cent", "Cents"],
  JMD: ["Jamaican Dollar", "Jamaican Dollars", "Cent", "Cents"],
  BSD: ["Bahamian Dollar", "Bahamian Dollars", "Cent", "Cents"],
  TTD: ["Trinidad and Tobago Dollar", "Trinidad and Tobago Dollars", "Cent", "Cents"],
  BRL: ["Brazilian Real", "Brazilian Reais", "Centavo", "Centavos"],
  SAR: ["Saudi Riyal", "Saudi Riyals", "Halala", "Halalas"],
  CHF: ["Swiss Franc", "Swiss Francs", "Rappen", "Rappen"],
  MXN: ["Mexican Peso", "Mexican Pesos", "Centavo", "Centavos"],
  ZAR: ["South African Rand", "South African Rand", "Cent", "Cents"],
  SEK: ["Swedish Krona", "Swedish Kronor", "Ore", "Ore"],
  HKD: ["Hong Kong Dollar", "Hong Kong Dollars", "Cent", "Cents"],
  SGD: ["Singapore Dollar", "Singapore Dollars", "Cent", "Cents"],
  AED: ["UAE Dirham", "UAE Dirhams", "Fils", "Fils"],
  JPY: ["Japanese Yen", "Japanese Yen", null, null],
  NZD: ["New Zealand Dollar", "New Zealand Dollars", "Cent", "Cents"],
  PLN: ["Polish Zloty", "Polish Zlotys", "Grosz", "Groszy"],
  MYR: ["Malaysian Ringgit", "Malaysian Ringgit", "Sen", "Sen"],
};

const ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve",
  "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"];
const TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"];

function belowThousand(n) {
  const parts = [];
  if (n >= 100) { parts.push(`${ONES[Math.floor(n / 100)]} Hundred`); n %= 100; }
  if (n >= 20) parts.push(TENS[Math.floor(n / 10)] + (n % 10 ? `-${ONES[n % 10]}` : ""));
  else if (n) parts.push(ONES[n]);
  return parts.join(" ");
}

// International wording, hyphenated tens-and-units: 16164 -> "Sixteen Thousand One Hundred Sixty-Four".
export function words(n) {
  if (n === 0) return "Zero";
  const out = [];
  for (const [size, name] of [[1e9, "Billion"], [1e6, "Million"], [1e3, "Thousand"], [1, ""]]) {
    const chunk = Math.floor(n / size);
    n -= chunk * size;
    if (chunk) out.push(belowThousand(chunk) + (name ? ` ${name}` : ""));
  }
  return out.join(" ");
}

// Non-India net pay in words: "<words> <currency plural> Only", "... and Fifty Cents Only" with a minor part.
export function netInWordsText(amount, currencyCode) {
  const spec = CURRENCY_WORDS[String(currencyCode || "").toUpperCase()];
  const hasMinor = Boolean(spec && spec[2]);
  const hundredths = Math.round(Math.abs(Number(amount) || 0) * 100);
  const total = hasMinor ? hundredths : Math.round(hundredths / 100) * 100;
  const major = Math.floor(total / 100);
  const minor = total % 100;
  const majorName = spec ? (major === 1 ? spec[0] : spec[1]) : String(currencyCode || "");
  let text = `${words(major)} ${majorName}`.trim();
  if (minor && hasMinor) text += ` and ${words(minor)} ${minor === 1 ? spec[2] : spec[3]}`;
  return `${Number(amount) < 0 ? "Minus " : ""}${text} Only`;
}

// The "Net Salary in Words" line. India: lakh/crore words + " Only." exactly as before (`indiaWords` comes from the
// screen's own converter). Every other country: netInWordsText.
export function netInWordsLine(country, indiaWords, amount, currencyCode) {
  if (isIndia(country)) return `${indiaWords} Only.`;
  return netInWordsText(amount, currencyCode);
}
