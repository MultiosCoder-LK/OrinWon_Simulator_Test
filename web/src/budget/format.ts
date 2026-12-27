import type { Format } from "./types";

const whole = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const cents = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const compact = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 2 });
const percent = new Intl.NumberFormat("en-US", { style: "percent", minimumFractionDigits: 1, maximumFractionDigits: 2 });

function dollars(value: number, format: Format, numbers: Intl.NumberFormat): string {
  const text = numbers.format(Math.abs(value));
  const sign = value < 0 && /[1-9]/.test(text) ? "−" : "";
  return `${sign}${format === "money" ? "$" : ""}${text}`;
}

/** For a cell of a table: whole numbers, and a dash for nothing. */
export function cell(value: number | null, format: Format): string {
  if (value === null || value === 0) return "–";
  if (format === "percent") return percent.format(value).replace("-", "−");
  return dollars(value, "number", whole);
}

/** Every digit, for the one number being looked at. */
export function exact(value: number | null, format: Format): string {
  if (value === null) return "No value";
  return format === "percent" ? percent.format(value) : dollars(value, format, cents);
}

/** Short, for headlines and chart axes: $1.25M. */
export function short(value: number | null, format: Format): string {
  if (value === null) return "–";
  return format === "percent" ? percent.format(value).replace("-", "−") : dollars(value, format, compact);
}

/** A difference, always with its sign. */
export function signed(value: number, format: Format, style: typeof short = short): string {
  const text = style(Math.abs(value), format);
  return value === 0 ? text : `${value > 0 ? "+" : "−"}${text}`;
}

/** How a number is put on the clipboard or in an input: plain enough to type back in. */
export function plain(value: number | null, format: Format): string {
  if (value === null) return "";
  return format === "percent" ? `${Number((value * 100).toFixed(4))}%` : String(Number(value.toFixed(2)));
}

/** A number with what it counts, such as "1 line" or "1,200 lines". */
export function count(number: number, one: string, many: string): string {
  return `${number.toLocaleString()} ${number === 1 ? one : many}`;
}
