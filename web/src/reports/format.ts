import type { Kind, Wire } from "./types";

const formats = {
  whole: new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 }),
  cents: new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
  number: new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 }),
  compact: new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }),
  percent: new Intl.NumberFormat("en-US", { style: "percent", minimumFractionDigits: 1, maximumFractionDigits: 1 }),
  roundPercent: new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: 1 }),
};
const day = new Intl.DateTimeFormat("en-US", { timeZone: "UTC", month: "short", day: "numeric", year: "numeric" });
const shortDay = new Intl.DateTimeFormat("en-US", { timeZone: "UTC", month: "short", day: "numeric" });
const month = new Intl.DateTimeFormat("en-US", { timeZone: "UTC", month: "short", year: "numeric" });
const shortMonth = new Intl.DateTimeFormat("en-US", { timeZone: "UTC", month: "short" });

export const BLANK = "(Blank)";

export function isNumber(kind: Kind): boolean {
  return kind === "money" || kind === "dollars" || kind === "number" || kind === "whole" || kind === "percent";
}

function signed(value: number, sign: string, numbers: Intl.NumberFormat): string {
  const text = numbers.format(Math.abs(value));
  return `${value < 0 && /[1-9]/.test(text) ? "−" : ""}${sign}${text}`;
}

/** Every digit that matters, for tables and tooltips. */
export function exact(value: Wire, kind: Kind): string {
  if (value === null) return "";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "string") return kind === "date" || /^\d{4}-\d\d-\d\d$/.test(value) ? showDay(value) : value;
  switch (kind) {
    case "money":
      return signed(value, "$", formats.cents);
    case "dollars":
      return signed(value, "$", formats.whole);
    case "percent":
      return signed(value, "", formats.percent);
    case "whole":
      return signed(value, "", formats.whole);
    default:
      return signed(value, "", formats.number);
  }
}

/** Short, for axes and labels on marks: $1.2M. */
export function short(value: number, kind: Kind): string {
  if (kind === "percent") return signed(value, "", formats.roundPercent);
  const money = kind === "money" || kind === "dollars" ? "$" : "";
  if (Math.abs(value) >= 1000) return signed(value, money, formats.compact);
  return signed(value, money, money && !Number.isInteger(value) ? formats.cents : formats.number);
}

/** For a card: whole dollars once cents don't matter. */
export function headline(value: Wire, kind: Kind): string {
  if (value === null) return "–";
  if (typeof value === "number" && kind === "money" && Math.abs(value) >= 1000) return exact(value, "dollars");
  return exact(value, kind);
}

function parsed(text: string): Date {
  return new Date(`${text.slice(0, 10)}T00:00:00Z`);
}

export function showDay(text: string): string {
  const found = parsed(text);
  return Number.isNaN(found.getTime()) ? text : day.format(found);
}

/** What a value of a group is called. */
export function label(value: Wire, kind: Kind): string {
  if (value === null || value === "") return BLANK;
  if (typeof value === "number" && kind === "whole") return String(value);
  return exact(value, kind);
}

/** Labels for a run of days, as short as they can be: only months when each is the first of one. */
export function dayLabels(values: Wire[]): string[] {
  const texts = values.filter((value): value is string => typeof value === "string");
  const months = texts.length > 1 && texts.every((text) => text.slice(8, 10) === "01");
  const years = new Set(texts.map((text) => text.slice(0, 4)));
  return values.map((value) => {
    if (typeof value !== "string") return BLANK;
    if (months) return (years.size > 1 ? month : shortMonth).format(parsed(value));
    return (years.size > 1 ? day : shortDay).format(parsed(value));
  });
}

export function time(text: Wire): number {
  return typeof text === "string" ? parsed(text).getTime() : Number.NaN;
}

/** The same value, whatever its type, as a key. */
export function keyOf(value: Wire): string {
  return `${typeof value}:${String(value)}`;
}
