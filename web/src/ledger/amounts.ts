// Amounts on screen. Sums while typing use whole cents, as the server does.

const cents = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const percent = new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: 1 });

/** An amount in a table. Negative ones are in parentheses, as accountants write them. */
export function amount(value: number | null): string {
  if (value === null) return "";
  const text = cents.format(Math.abs(value));
  return value < 0 && text !== "0.00" ? `(${text})` : text;
}

export function dollars(value: number): string {
  const text = `$${cents.format(Math.abs(value))}`;
  return value < 0 && text !== "$0.00" ? `(${text})` : text;
}

export function share(value: number | null): string {
  return value === null ? "–" : percent.format(value).replace("-", "−");
}

/** What was typed as a whole number of the smallest unit, or null when it isn't a number that fits. */
function units(typed: string, places: number): bigint | null {
  let text = typed.replace(/[\s,$]/g, "").replace("−", "-");
  if (/^\(.*\)$/.test(text)) text = `-${text.slice(1, -1)}`;
  if (!text) return 0n;
  const match = /^(-?)(\d*)(?:\.(\d*))?$/.exec(text);
  if (!match || !(match[2] || match[3])) return null;
  const decimals = (match[3] ?? "").replace(/0+$/, "");
  if (decimals.length > places) return null;
  const value = BigInt((match[2] || "0") + decimals.padEnd(places, "0"));
  return match[1] ? -value : value;
}

/** Divides and rounds half away from zero, as on an invoice. */
function divide(value: bigint, by: bigint): bigint {
  const size = value < 0n ? -value : value;
  const result = (size + by / 2n) / by;
  return value < 0n ? -result : result;
}

export function toCents(typed: string): number {
  return Number(units(typed, 2) ?? 0n);
}

/** Quantity times rate, in cents. An empty quantity is one. */
export function lineCents(quantity: string, rate: string): number {
  return Number(divide((units(quantity || "1", 4) ?? 0n) * (units(rate, 4) ?? 0n), 1_000_000n));
}

export function taxCents(subtotal: number, rate: string): number {
  return Number(divide(BigInt(subtotal) * (units(rate.replace("%", ""), 4) ?? 0n), 1_000_000n));
}

/** A number as it would be typed. */
export function plain(value: number | null, places = 2): string {
  if (value === null || value === 0) return "";
  return places === 2 ? value.toFixed(2) : String(value);
}
