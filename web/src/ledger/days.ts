// Days are text such as 2026-12-31, so no time zone can move them.

export type Period = { first: string; last: string };

function day(year: number, month: number, date: number): string {
  // Months and days outside their range roll over, so day 0 is the end of the month before.
  return new Date(Date.UTC(year, month - 1, date)).toISOString().slice(0, 10);
}

function parts(text: string): [number, number, number] {
  const [year, month, date] = text.split("-").map(Number);
  return [year!, month!, date!];
}

export function addDays(text: string, days: number): string {
  const [year, month, date] = parts(text);
  return day(year, month, date + days);
}

export function fiscalStart(today: string, fiscalMonth: number): string {
  const [year, month] = parts(today);
  return day(month >= fiscalMonth ? year : year - 1, fiscalMonth, 1);
}

export const PERIODS = {
  month: "This month",
  "last-month": "Last month",
  quarter: "This quarter",
  "last-quarter": "Last quarter",
  "to-date": "Fiscal year to date",
  year: "This fiscal year",
  "last-year": "Last fiscal year",
};
export type PeriodName = keyof typeof PERIODS;

export function period(name: PeriodName, today: string, fiscalMonth: number): Period {
  const [year, month] = parts(today);
  const quarter = month - ((month - 1) % 3);
  const start = fiscalStart(today, fiscalMonth);
  const [startYear] = parts(start);
  switch (name) {
    case "month":
      return { first: day(year, month, 1), last: day(year, month + 1, 0) };
    case "last-month":
      return { first: day(year, month - 1, 1), last: day(year, month, 0) };
    case "quarter":
      return { first: day(year, quarter, 1), last: day(year, quarter + 3, 0) };
    case "last-quarter":
      return { first: day(year, quarter - 3, 1), last: day(year, quarter, 0) };
    case "to-date":
      return { first: start, last: today };
    case "year":
      return { first: start, last: day(startYear + 1, fiscalMonth, 0) };
    case "last-year":
      return { first: day(startYear - 1, fiscalMonth, 1), last: day(startYear, fiscalMonth, 0) };
  }
}

const long = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
const short = new Intl.DateTimeFormat("en-US", { month: "short", year: "2-digit", timeZone: "UTC" });

export function showDay(text: string | null): string {
  return text ? long.format(new Date(`${text}T00:00:00Z`)) : "";
}

/** A month and its year, such as Dec ’26. */
export function showMonth(text: string): string {
  return short.format(new Date(`${text}T00:00:00Z`)).replace(" ", " ’");
}
