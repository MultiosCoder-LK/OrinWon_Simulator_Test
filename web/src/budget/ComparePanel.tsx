import { useState } from "react";
import { explain } from "../api";
import { useLoaded } from "../useLoaded";
import type { PanelProps } from "./BudgetPage";
import { chosenStatement, Select, StatementSwitch } from "./Controls";
import { cell, signed } from "./format";
import { MonthChart } from "./MonthChart";
import { VersionOptions } from "./PlanPanel";
import { MONTHS, type CompareRow } from "./types";

const QUARTERS = [1, 4, 7, 10];

/** Two versions side by side: a chart by month, and every line with its difference. */
export function ComparePanel({ path, model, year, revision, settings }: PanelProps) {
  const [charted, setCharted] = useState<number>();
  const find = (name: string, kind: string) =>
    model.versions.find((version) => String(version.id) === settings.get(name)) ??
    model.versions.find((version) => version.kind === kind)!;
  const left = find("left", "actual");
  const right = find("right", "budget");
  const closed = model.years.find((known) => known.year === year)?.closed_months ?? 0;

  const wanted = settings.get("period")?.match(/^([1-9]|1[0-2])-([1-9]|1[0-2])$/);
  const period = wanted ? wanted[0] : `1-${closed || 12}`;
  const [first, last] = period.split("-");
  const query = new URLSearchParams({
    year: String(year),
    left: String(left.id),
    right: String(right.id),
    first: first!,
    last: last!,
    statement: chosenStatement(settings),
  });
  const { data: rows, error } = useLoaded<CompareRow[]>(`${path}/compare?${query}`, revision);
  const row = rows?.find((known) => known.id === charted) ?? rows?.[0];
  const names: [string, string] = [left.name, right.name];

  return (
    <>
      <div className="plan-bar">
        <StatementSwitch settings={settings} />
        <Select label="Compare" value={left.id} onChange={(id) => settings.set({ left: id })}>
          <VersionOptions versions={model.versions} />
        </Select>
        <Select label="With" value={right.id} onChange={(id) => settings.set({ right: id })}>
          <VersionOptions versions={model.versions} />
        </Select>
        <Select label="Year" value={year} onChange={(chosen) => settings.set({ year: chosen })}>
          {model.years.map((known) => (
            <option key={known.year}>{known.year}</option>
          ))}
        </Select>
        <Select label="Period" value={period} onChange={(chosen) => settings.set({ period: chosen })}>
          <PeriodOptions closed={closed} chosen={period} />
        </Select>
      </div>

      {error && <p>{explain(error)}</p>}
      {row && (
        <section className="plan-card">
          <h2>
            {row.name}, {year}
          </h2>
          <MonthChart row={row} names={names} />
          <details>
            <summary>Show these months as a table</summary>
            <div className="table-frame" tabIndex={0} role="region" aria-label={`${row.name} by month`}>
              <table>
                <thead>
                  <tr>
                    <th scope="col">Month</th>
                    <th scope="col">{names[0]}</th>
                    <th scope="col">{names[1]}</th>
                  </tr>
                </thead>
                <tbody>
                  {MONTHS.map((month, index) => (
                    <tr key={month}>
                      <td>{month}</td>
                      <td>{cell(row.monthly[0][index] ?? null, row.format)}</td>
                      <td>{cell(row.monthly[1][index] ?? null, row.format)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </section>
      )}
      {rows && (
        <div className="table-frame plan-table" tabIndex={0} role="region" aria-label="Differences">
          <table>
            <thead>
              <tr>
                <th scope="col">Account</th>
                <th scope="col">{names[0]}</th>
                <th scope="col">{names[1]}</th>
                <th scope="col">Difference</th>
                <th scope="col">%</th>
                <th scope="col">
                  <span className="visually-hidden">Better or worse</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((line) => (
                <tr key={line.id} className={line.is_total ? "total" : undefined}>
                  <td style={{ paddingLeft: 18 + line.depth * 18 }}>
                    <button type="button" aria-pressed={line.id === row?.id} onClick={() => setCharted(line.id)}>
                      {line.name}
                    </button>
                  </td>
                  <td>{cell(line.values[0], line.format)}</td>
                  <td>{cell(line.values[1], line.format)}</td>
                  <Difference row={line} />
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="hint">Choose a line to see it in the chart.</p>
    </>
  );
}

function PeriodOptions({ closed, chosen }: { closed: number; chosen: string }) {
  const options = new Map<string, string>();
  // For a whole year or one that hasn't started, this would repeat an option below.
  if (closed > 0 && closed < 12) {
    options.set(`1-${closed}`, closed === 1 ? "Closed so far (Jan)" : `Closed so far (Jan to ${MONTHS[closed - 1]})`);
  }
  options.set("1-12", "Full year");
  QUARTERS.forEach((start, index) => options.set(`${start}-${start + 2}`, `Quarter ${index + 1}`));
  MONTHS.forEach((month, index) => options.set(`${index + 1}-${index + 1}`, month));
  if (!options.has(chosen)) {
    const [first, last] = chosen.split("-").map(Number);
    options.set(chosen, `${MONTHS[first! - 1]} to ${MONTHS[last! - 1]}`);
  }
  return [...options].map(([value, label]) => (
    <option key={value} value={value}>
      {label}
    </option>
  ));
}

function Difference({ row }: { row: CompareRow }) {
  const [left, right] = row.values;
  const isPercent = row.format === "percent";
  if (left === null || right === null || Math.abs(left - right) < (isPercent ? 0.00005 : 0.5)) {
    return (
      <>
        <td>–</td>
        <td>–</td>
        <td />
      </>
    );
  }
  const change = left - right;
  const outcome = change * row.good;
  return (
    <>
      <td>
        {isPercent
          ? `${change > 0 ? "+" : "−"}${Math.abs(change * 100).toFixed(1)} pts`
          : signed(change, row.format, cell)}
      </td>
      <td>{isPercent || right === 0 ? "" : `${change > 0 ? "+" : "−"}${Math.abs((change / right) * 100).toFixed(1)}%`}</td>
      <td>{outcome !== 0 && <span className={outcome > 0 ? "better" : "worse"}>{outcome > 0 ? "Better" : "Worse"}</span>}</td>
    </>
  );
}
